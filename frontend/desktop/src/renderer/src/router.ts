/**
 * 路由实例：hash 模式（file:// 打包产物可直接加载）。
 */

import { createRouter, createWebHashHistory } from 'vue-router'

import { routes } from './routes'

export const router = createRouter({
  history: createWebHashHistory(),
  routes,
})
