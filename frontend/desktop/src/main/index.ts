/**
 * 主进程入口：窗口、托盘、关闭到托盘、录音中关窗提示与开机启动。
 */

import { BrowserWindow, app, shell } from 'electron'
import { join } from 'node:path'

import { getSettings } from './config'
import { applyAutoLaunch, isRecordingActive, registerIpc, setMainWindow } from './ipc'
import { createTray, destroyTray } from './tray'
import { restoreSession } from './session'
import { syncQueue } from './sync'
import { recoverUploadQueue } from './upload/queue'
import { runCleanup } from './cleanupJob'
import { startReminderScheduler } from './reminders'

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
      sandbox: false,
    },
  })

  mainWindow.on('ready-to-show', () => mainWindow?.show())

  // 外链一律用系统浏览器打开，不在客户端内导航
  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    void shell.openExternal(url)
    return { action: 'deny' }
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
