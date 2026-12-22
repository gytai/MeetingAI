/**
 * electron-builder beforeBuild 钩子：打包前确保 out/ 是最新构建产物。
 *
 * 不注入任何服务器地址、账号或用户数据；仅校验产物存在。
 */

import { existsSync, readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')

/** 源码 package.json 必须具备的脚本与依赖，防止精简版（app.asar 内形态）覆盖源码。 */
const REQUIRED_SCRIPTS = ['dev', 'build', 'test', 'typecheck', 'build:dir', 'build:mac', 'build:win']
const REQUIRED_DEV_DEPS = ['electron', 'electron-vite', 'electron-builder', 'vitest', 'typescript']

export default async function beforeBuild() {
  const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf-8'))
  const missingScripts = REQUIRED_SCRIPTS.filter((name) => !pkg.scripts?.[name])
  const missingDeps = REQUIRED_DEV_DEPS.filter((name) => !pkg.devDependencies?.[name])
  if (missingScripts.length || missingDeps.length) {
    throw new Error(
      `package.json 不完整（缺脚本：${missingScripts.join('、') || '无'}；缺开发依赖：${missingDeps.join('、') || '无'}），` +
        '疑似被精简版覆盖，请从 git 恢复后再打包',
    )
  }

  const required = ['out/main/index.js', 'out/preload/index.js', 'out/renderer/index.html']
  const missing = required.filter((relative) => !existsSync(join(root, relative)))
  if (missing.length) {
    throw new Error(`打包前缺少构建产物：${missing.join('、')}，请先执行 npm run build`)
  }
}
