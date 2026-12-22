/**
 * 渲染进程入口：Vue 3 + Element Plus + 液态玻璃样式。
 */

import { createApp } from 'vue'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'

import App from './App.vue'
import { router } from './router'
import './styles/glass.css'

createApp(App).use(router).use(ElementPlus).mount('#app')
