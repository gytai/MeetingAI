/**
 * package.json 完整性守卫。
 *
 * 精简版 package.json（app.asar 内形态，无 scripts/devDependencies）一旦覆盖源码，
 * 会导致 npm install 后无法 dev/test/typecheck/打包。这里在常用脚本前校验，缺失即报错。
 */

import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

const root = join(dirname(fileURLToPath(import.meta.url)), '..')
const pkg = JSON.parse(readFileSync(join(root, 'package.json'), 'utf-8'))

const REQUIRED_SCRIPTS = ['dev', 'build', 'test', 'typecheck', 'build:dir', 'build:mac', 'build:win']
const REQUIRED_DEV_DEPS = ['electron', 'electron-vite', 'electron-builder', 'vitest', 'typescript', 'vue-tsc']

const missingScripts = REQUIRED_SCRIPTS.filter((name) => !pkg.scripts?.[name])
const missingDeps = REQUIRED_DEV_DEPS.filter((name) => !pkg.devDependencies?.[name])

if (missingScripts.length || missingDeps.length) {
  console.error(
    `package.json 不完整（缺脚本：${missingScripts.join('、') || '无'}；缺开发依赖：${missingDeps.join('、') || '无'}）。\n` +
      '疑似被精简版覆盖，请执行 git checkout -- frontend/desktop/package.json 后重试。',
  )
  process.exit(1)
}
