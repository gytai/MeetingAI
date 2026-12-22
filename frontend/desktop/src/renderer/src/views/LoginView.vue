<script setup lang="ts">
/**
 * 登录页：复用现有 Web 后台账号，服务器地址可配置。
 * 登录凭据由主进程写入系统凭据库，渲染进程不接触 token。
 */
import { computed, onMounted, ref } from 'vue'

import { appState, setSession } from '../state'

const serverAddress = ref('')
const apiPrefix = ref('')
const account = ref('')
const password = ref('')
const code = ref('')
const uuid = ref('')
const captchaEnabled = ref(false)
const captchaImg = ref('')
const error = ref('')
const connection = ref<{ ok: boolean; message: string } | null>(null)
const testing = ref(false)
const submitting = ref(false)

const canSubmit = computed(
  () =>
    Boolean(serverAddress.value.trim() && account.value.trim() && password.value) &&
    (!captchaEnabled.value || Boolean(code.value.trim())),
)

onMounted(async () => {
  const settings = appState.settings
  if (settings) {
    serverAddress.value = settings.server.baseUrl
    apiPrefix.value = settings.server.apiPrefix
    account.value = settings.lastAccount
  }
  // 进入登录页即加载验证码（服务端默认开启）
  await loadCaptcha()
})

async function loadCaptcha(): Promise<void> {
  if (!serverAddress.value.trim()) return
  // 未登录也要能取验证码：把服务器地址传给主进程
  const result = await window.desktop.getCaptcha(serverAddress.value, apiPrefix.value)
  captchaEnabled.value = Boolean(result?.captchaEnabled)
  captchaImg.value = result?.img ? `data:image/gif;base64,${result.img}` : ''
  uuid.value = result?.uuid ?? ''
  code.value = ''
}

async function testConnection(): Promise<void> {
  error.value = ''
  testing.value = true
  try {
    const result = await window.desktop.testConnection(serverAddress.value, apiPrefix.value)
    connection.value = { ok: result.ok, message: result.message }
    await loadCaptcha()
  } finally {
    testing.value = false
  }
}

async function submit(): Promise<void> {
  error.value = ''
  submitting.value = true
  try {
    const result = await window.desktop.login({
      serverAddress: serverAddress.value,
      apiPrefix: apiPrefix.value,
      account: account.value.trim(),
      password: password.value,
      code: code.value || undefined,
      uuid: uuid.value || undefined,
    })
    if (!result.ok) {
      error.value = result.message
      // 验证码错误或过期后重新拉取
      await loadCaptcha()
      return
    }
    setSession(result.data)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <section class="login-screen">
    <div class="login-layout">
      <div class="login-intro">
        <div>
          <div class="brand-lockup">
            <div class="brand-mark">M</div>
            <div>
              <div class="brand-name">MeetingAI</div>
              <div class="brand-sub">OpenMeeting 前台工作台</div>
            </div>
          </div>
          <div class="intro-copy">
            <div class="eyebrow">Desktop workspace</div>
            <h1>把每场会议，<br />留在你的工作流里。</h1>
            <p>连接站内会议、原生录音与智能纪要。无论网络是否稳定，重要的讨论都能安全保存并在恢复后自动同步。</p>
            <div class="intro-points">
              <div class="intro-point">
                <strong>01</strong>
                <span>Mac 仅支持麦克风<br />Windows 支持系统声音</span>
              </div>
              <div class="intro-point">
                <strong>02</strong>
                <span>断网本地留存<br />恢复后自动同步</span>
              </div>
              <div class="intro-point">
                <strong>03</strong>
                <span>纪要行动项<br />会后及时跟进</span>
              </div>
            </div>
          </div>
        </div>
        <div class="intro-foot">与现有 MeetingAI Web 后台使用同一套账号与服务器</div>
      </div>

      <div class="login-panel">
        <h2>登录桌面客户端</h2>
        <p class="helper">使用现有 Web 后台账号登录。首次使用请先确认服务器地址；登录凭据只写入系统凭据库，不落明文 cookie。</p>

        <div class="field">
          <label for="server-url">服务器地址 <span class="optional">可在设置中修改</span></label>
          <el-input id="server-url" v-model="serverAddress" placeholder="http://192.168.1.20:8000" />
          <div class="server-hint">
            <i class="dot"></i>
            <span>内网示例：http://IP:端口；也支持 https:// 域名</span>
          </div>
        </div>

        <div class="field">
          <label for="api-prefix">接口前缀 <span class="optional">可选</span></label>
          <el-input id="api-prefix" v-model="apiPrefix" placeholder="反向代理挂在子路径时填写，例如 /prod-api" />
        </div>

        <div class="field">
          <label for="login-username">账号</label>
          <el-input id="login-username" v-model="account" placeholder="输入 Web 后台账号" />
        </div>

        <div class="field">
          <label for="login-password">密码</label>
          <el-input id="login-password" v-model="password" type="password" show-password placeholder="输入密码" />
        </div>

        <div v-if="captchaEnabled" class="field">
          <label for="login-code">验证码</label>
          <div style="display: flex; gap: 8px">
            <el-input id="login-code" v-model="code" placeholder="输入验证码" />
            <img v-if="captchaImg" :src="captchaImg" alt="验证码" style="height: 32px; cursor: pointer" @click="loadCaptcha" />
          </div>
        </div>

        <p class="security-note">
          桌面端只保存系统凭据引用，不落明文 cookie。登录态失效会暂停上传队列，重新核对同一服务器和账号后恢复。
        </p>

        <div v-if="connection" class="server-state" :class="{ 'is-error': !connection.ok }">
          <span class="status-dot"></span>
          <span>{{ connection.message }}</span>
        </div>
        <p v-if="error" class="form-error">{{ error }}</p>

        <div style="display: flex; gap: 9px">
          <el-button :loading="testing" @click="testConnection">测试连接</el-button>
          <el-button type="primary" :loading="submitting" :disabled="!canSubmit" style="flex: 1" @click="submit">
            登录并进入会议工作台
          </el-button>
        </div>

        <div class="login-links">
          <span>桌面客户端 · v{{ appState.appVersion }}</span>
          <span>不创建独立账号，不提供刷新接口</span>
        </div>
      </div>
    </div>
  </section>
</template>
