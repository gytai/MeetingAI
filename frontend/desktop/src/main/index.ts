/**
 * 主进程入口：窗口、托盘、关闭到托盘、录音中关窗提示与开机启动。
 */

import { BrowserWindow, app, session, shell } from 'electron'
import { join } from 'node:path'

import { getSettings } from './config'
import { applyAutoLaunch, isRecordingActive, registerIpc, setMainWindow } from './ipc'
import { createTray, destroyTray } from './tray'
import { restoreSession } from './session'
import { syncQueue } from './sync'
import { startSyncScheduler } from './syncScheduler'
import { recoverUploadQueue } from './upload/queue'
import { runCleanup, startCleanupScheduler } from './cleanupJob'
import { startReminderScheduler } from './reminders'

/** 生产环境严格 CSP：渲染进程只允许加载本地资源。 */
const CSP_PRODUCTION =
  "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; " +
  "font-src 'self' data:; connect-src 'self' http: https:; object-src 'none'; base-uri 'self'; " +
  "frame-ancestors 'none'; form-action 'none'"

/** 开发环境放宽脚本与 WebSocket，保证 vite HMR 可用。 */
const CSP_DEVELOPMENT =
  "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; " +
  "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' http: https: ws: wss:; " +
  "object-src 'none'; base-uri 'self'; frame-ancestors 'none'"

/**
 * 权限请求处理器：只允许麦克风，其余一律拒绝。
 *
 * Mac 首版不请求系统声音权限，因此不放开屏幕录制/系统声音类权限。
 */
function applyPermissionHandlers(): void {
  session.defaultSession.setPermissionRequestHandler((_webContents, permission, callback, details) => {
    if (permission === 'media') {
      const mediaTypes = (details as { mediaTypes?: string[] }).mediaTypes ?? []
      callback(mediaTypes.length === 0 || mediaTypes.every((type) => type === 'audio'))
      return
    }
    callback(false)
  })
  session.defaultSession.setPermissionCheckHandler((_webContents, permission) => permission === 'media')
}

/**
 * 统一注入 CSP 响应头。
 *
 * 用主进程注入而不是 index.html meta，避免开发态 vite HMR 被严格策略拦截。
 */
function applyContentSecurityPolicy(): void {
  const policy = process.env.ELECTRON_RENDERER_URL ? CSP_DEVELOPMENT : CSP_PRODUCTION
  session.defaultSession.webRequest.onHeadersReceived((details, callback) => {
    callback({
      responseHeaders: {
        ...details.responseHeaders,
        'Content-Security-Policy': [policy],
      },
    })
  })
}

/** 只允许用系统浏览器打开 http/https 外链。 */
function isSafeExternalUrl(url: string): boolean {
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch {
    return false
  }
}

let mainWindow: BrowserWindow | null = null
let quitting = false

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 900,
    minWidth: 1100,
    minHeight: 720,
    show: false,
    autoHideMenuBar: true,
    title: 'MeetingAI 桌面客户端',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
      // preload 只用 contextBridge + ipcRenderer，可安全开启沙箱
      sandbox: true,
    },
  })

  mainWindow.on('ready-to-show', () => mainWindow?.show())

  // 外链一律用系统浏览器打开，且只允许 http/https
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isSafeExternalUrl(url)) void shell.openExternal(url)
    return { action: 'deny' }
  })

  // 禁止渲染进程自行导航到外部地址（含 file:// 等协议）
  mainWindow.webContents.on('will-navigate', (event, url) => {
    const devServer = process.env.ELECTRON_RENDERER_URL
    const allowed = devServer ? url.startsWith(devServer) : url.startsWith('file://')
    if (!allowed) event.preventDefault()
  })

  mainWindow.on('close', (event) => {
    if (quitting) return
    const settings = getSettings()
    if (isRecordingActive()) {
      // 录音中关窗：先让渲染进程弹提示，由用户选择返回会议或关闭到托盘
      event.preventDefault()
      mainWindow?.webContents.send('window:close-requested', { recording: true })
      return
    }
    if (settings.closeToTray) {
      event.preventDefault()
      mainWindow?.hide()
      return
    }
    quitting = true
  })

  mainWindow.on('closed', () => {
    mainWindow = null
    setMainWindow(null)
  })

  setMainWindow(mainWindow)

  const devServer = process.env.ELECTRON_RENDERER_URL
  if (devServer) {
    void mainWindow.loadURL(devServer)
  } else {
    void mainWindow.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

app.whenReady().then(async () => {
  applyContentSecurityPolicy()
  applyPermissionHandlers()
  registerIpc()
  applyAutoLaunch(getSettings().autoLaunch)
  createWindow()
  createTray(
    () => mainWindow,
    () => {
      quitting = true
      app.quit()
    },
  )

  // 启动时用系统凭据库恢复会话，并尝试同步离线队列
  await restoreSession()
  void syncQueue()
  // 复核本地录音文件、恢复未同步上传队列，并清理已过保留期的本地副本
  recoverUploadQueue()
  runCleanup()
  // 待办逾期与会前 10 分钟提醒（服务端数据为准，断网用本地缓存兜底）
  startReminderScheduler()
  // 定时检查到期条目并在网络恢复时自动同步（遵守 401 暂停与指数退避）
  startSyncScheduler()
  // 每日清理已过保留期的本地副本（未同步文件不清理）
  startCleanupScheduler()

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow()
    else mainWindow?.show()
  })
})

app.on('before-quit', () => {
  quitting = true
  destroyTray()
})

app.on('window-all-closed', () => {
  // 关闭到托盘时窗口只是隐藏；真正退出走托盘菜单或 window:quit
  if (process.platform !== 'darwin' && !getSettings().closeToTray) app.quit()
})
