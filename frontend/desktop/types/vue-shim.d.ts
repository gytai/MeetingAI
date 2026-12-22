/**
 * 主进程/测试侧的类型垫片：允许在 Node 侧类型检查中引用 .vue 单文件组件。
 * 渲染进程自身由 vue-tsc 处理，不使用本垫片。
 */
declare module '*.vue' {
  const component: unknown
  export default component
}
