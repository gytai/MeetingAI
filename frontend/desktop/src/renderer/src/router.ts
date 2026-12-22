/**
 * 路由：客户端只有会议管理，不暴露 Web 后台的组织/系统管理菜单。
 */

import { createRouter, createWebHashHistory, type RouteRecordRaw } from 'vue-router'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/home' },
  { path: '/home', name: 'home', component: () => import('./views/HomeView.vue'), meta: { title: '我的会议' } },
  {
    path: '/meeting/:id',
    name: 'meeting-detail',
    component: () => import('./views/MeetingDetailView.vue'),
    meta: { title: '会议详情' },
  },
  {
    path: '/reminders',
    name: 'reminders',
    component: () => import('./views/RemindersView.vue'),
    meta: { title: '待办提醒' },
  },
  { path: '/settings', name: 'settings', component: () => import('./views/SettingsView.vue'), meta: { title: '设置' } },
  { path: '/about', name: 'about', component: () => import('./views/AboutView.vue'), meta: { title: '关于客户端' } },
]

export const router = createRouter({
  history: createWebHashHistory(),
  routes,
})
