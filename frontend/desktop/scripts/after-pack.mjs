/**
 * electron-builder afterPack 钩子：macOS ad-hoc 签名。
 *
 * 内部安装不买签名证书，macOS 用 `codesign --force --deep --sign -` 做 ad-hoc 签名，
 * 用户首次启动需在「系统设置 → 隐私与安全性」放行（文档已说明）。
 * 其他平台不做任何签名处理。
 */

import { execFileSync } from 'node:child_process'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

export default async function afterPack(context) {
  if (context.electronPlatformName !== 'darwin') return
  const appPath = join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`)
  if (!existsSync(appPath)) return
  try {
    execFileSync('codesign', ['--force', '--deep', '--sign', '-', appPath], { stdio: 'inherit' })
    console.log(`已对 ${appPath} 完成 ad-hoc 签名`)
  } catch (error) {
    // 签名失败不阻断打包，文档要求真机用系统设置放行
    console.warn('ad-hoc 签名失败，安装后需在系统设置中手动放行：', error)
  }
}
