<script setup lang="ts">
/**
 * 关于客户端：版本、权限引导与能力边界。
 */
import { appState } from '../state'

const isMac = appState.platform === 'darwin'
</script>

<template>
  <section class="page">
    <div class="page-heading">
      <div>
        <h1>关于客户端</h1>
        <p>安装、权限和版本信息，便于内部分发与排障。</p>
      </div>
      <span class="tag tag-ready">v{{ appState.appVersion }}</span>
    </div>

    <div class="about-grid">
      <section class="glass-card about-block">
        <h3>MeetingAI 桌面客户端</h3>
        <p>当前版本 <strong>v{{ appState.appVersion }}</strong> · Electron {{ appState.platform }}</p>
        <ul>
          <li>沿用现有 MeetingAI Web 后台账号与服务器，不创建独立账号</li>
          <li>Mac 首版仅采集麦克风，不请求系统声音权限；Windows 麦克风与 WASAPI loopback 属 M3</li>
          <li>上传上限为单文件 500MB，同一会议可追加多段，默认不设累计上限</li>
          <li>客户端只有会议管理，不暴露 Web 后台的组织/系统管理菜单</li>
        </ul>
      </section>

      <section class="glass-card about-block">
        <h3>权限引导</h3>
        <p v-if="isMac">系统设置 → 隐私与安全性 → 麦克风 → 允许 MeetingAI。Mac 首版不请求系统声音权限。</p>
        <p v-else>设置 → 隐私和安全性 → 麦克风；系统声音捕捉（WASAPI loopback）属 M3。</p>
        <p>首次录音前按系统提示授权即可。</p>
      </section>

      <section class="glass-card about-block">
        <h3>内部安装说明</h3>
        <ol>
          <li>从内部制品库下载对应系统安装包</li>
          <li>首次启动输入内网地址，例如 http://IP:端口</li>
          <li>使用现有 Web 后台账号登录</li>
        </ol>
        <p><strong>不对外发布。</strong>安装包、日志和缓存只通过内部渠道传递。</p>
      </section>

      <section class="glass-card about-block">
        <h3>支持与协议</h3>
        <p>协议位于 <code>docs/desktop-client-upload-protocol.md</code>。遇到连接问题先检查服务器地址、证书和登录态，离线队列会保留。</p>
        <p>登录凭据由 Electron safeStorage 加密存储：macOS 密钥材料在 Keychain、Windows 走 DPAPI，密文落 userData，不落明文 cookie 或 localStorage。</p>
      </section>
    </div>
  </section>
</template>
