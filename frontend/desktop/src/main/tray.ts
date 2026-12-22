/**
 * 系统托盘：打开主窗口 / 退出客户端。
 *
 * 图标用内存位图生成，不引入二进制资源文件。
 */

import { Menu, Tray, app, nativeImage, type BrowserWindow } from 'electron'

let tray: Tray | null = null

/**
 * 生成一个 16x16 的纯色圆角图标。
 *
 * @returns NativeImage
 */
function buildIcon(): Electron.NativeImage {
  const size = 16
  const buffer = Buffer.alloc(size * size * 4)
  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      const offset = (y * size + x) * 4
      const edge = x === 0 || y === 0 || x === size - 1 || y === size - 1
      // 蓝底白心，边缘透明，形状简单到不需要抗锯齿
      const inner = x >= 5 && x <= 10 && y >= 5 && y <= 10
      buffer[offset] = inner ? 255 : 37
      buffer[offset + 1] = inner ? 255 : 99
      buffer[offset + 2] = inner ? 255 : 235
      buffer[offset + 3] = edge ? 0 : 255
    }
  }
  return nativeImage.createFromBitmap(buffer, { width: size, height: size })
}

/**
 * 创建托盘图标与菜单。
 *
 * @param getWindow 取主窗口的函数
 * @param onQuit 退出回调
 */
export function createTray(getWindow: () => BrowserWindow | null, onQuit: () => void): void {
  if (tray) return
  tray = new Tray(buildIcon())
  tray.setToolTip('MeetingAI 桌面客户端')
  tray.setContextMenu(
    Menu.buildFromTemplate([
      {
        label: '打开 MeetingAI',
        click: () => {
          const win = getWindow()
          if (!win) return
          if (win.isMinimized()) win.restore()
          win.show()
          win.focus()
        },
      },
      { type: 'separator' },
      { label: '退出客户端', click: onQuit },
    ]),
  )
  tray.on('click', () => {
    const win = getWindow()
    if (win) {
      win.show()
      win.focus()
    }
  })
}

/** 销毁托盘。 */
export function destroyTray(): void {
  tray?.destroy()
  tray = null
}
