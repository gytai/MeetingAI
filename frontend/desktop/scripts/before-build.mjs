/**
 * electron-builder beforeBuild 钩子：打包前确保 out/ 是最新构建产物。
 *
 * 不注入任何服务器地址、账号或用户数据；仅校验产物存在。
 */

import { existsSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')

export default async function beforeBuild() {
  const required = ['out/main/index.js', 'out/preload/index.js', 'out/renderer/index.html']
  const missing = required.filter((relative) => !existsSync(join(root, relative)))
  if (missing.length) {
    throw new Error(`打包前缺少构建产物：${missing.join('、')}，请先执行 npm run build`)
  }
}
