<template>
  <div class="m-page wecom-auth-page">
    <div class="auth-hero">
      <div class="auth-logo">
        <el-icon :size="30">
          <ChatDotRound />
        </el-icon>
      </div>
      <h1>小美会议助手</h1>
      <p>企业微信工作台免登入口 · 自动识别参会同事与待办责任人</p>
    </div>

    <div
      v-if="processing"
      class="m-card auth-status-card"
    >
      <el-icon class="is-loading" :size="22">
        <Loading />
      </el-icon>
      <span>正在验证企业微信身份并登录...</span>
    </div>

    <el-alert
      v-else-if="errorMsg"
      :title="errorMsg"
      type="error"
      show-icon
      :closable="false"
    />

    <div class="m-card auth-card">
      <div class="m-card-title">
        <span>演示模式一键免登</span>
        <span class="m-tag is-success">本地无企微环境可用</span>
      </div>
      <div class="m-muted auth-tip">
        后端为 mock 模式时可直接模拟一名企微员工进入工作台；real 模式请使用下方企微授权登录。
      </div>
      <el-form label-position="top" class="auth-form">
        <el-form-item label="模拟企微 userid">
          <el-input
            v-model="demoUserid"
            placeholder="demo_user"
            clearable
          />
        </el-form-item>
        <el-form-item label="模拟员工姓名">
          <el-input
            v-model="demoName"
            placeholder="演示员工"
            clearable
          />
        </el-form-item>
      </el-form>
      <el-button
        type="primary"
        size="large"
        round
        class="m-primary-full"
        :loading="processing"
        @click="handleDemoLogin"
      >
        演示模式一键企微免登
      </el-button>
    </div>

    <div class="m-card auth-card">
      <div class="m-card-title">
        <span>企业微信授权登录</span>
      </div>
      <div class="m-muted auth-tip">
        在企微客户端内打开时自动静默授权；若未自动跳转，可点击下方按钮重新发起。
      </div>
      <el-button
        type="success"
        size="large"
        round
        class="m-primary-full"
        :loading="oauthLoading"
        @click="handleOauthRedirect"
      >
        企业微信授权登录
      </el-button>
      <el-button
        text
        type="primary"
        class="m-primary-full auth-login-link"
        @click="goPasswordLogin"
      >
        使用账号密码登录常规后台
      </el-button>
    </div>

    <div class="auth-footnote">
      登录后默认跳转：{{ redirectPath }}
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ChatDotRound, Loading } from '@element-plus/icons-vue'
import { getToken, setToken } from '@/utils/auth'
import { extractWecomToken, resolveWecomRedirect } from '@/utils/wecomMobile'
import { getWecomOauthUrl, loginByWecomCode } from '@/api/meeting/wecom'
import useUserStore from '@/store/modules/user'

const route = useRoute()
const router = useRouter()

const processing = ref(false)
const oauthLoading = ref(false)
const errorMsg = ref('')
const demoUserid = ref('demo_user')
const demoName = ref('演示员工')

const redirectPath = computed(() => resolveWecomRedirect(route.query.redirect))

function isWecomBrowser(): boolean {
  return /wxwork/i.test(navigator.userAgent || '')
}

function formatError(err: unknown, fallback: string): string {
  return err instanceof Error && err.message ? err.message : fallback
}

async function completeLogin(code: string, demo?: { userid: string; name: string }) {
  processing.value = true
  errorMsg.value = ''
  try {
    const res = await loginByWecomCode({
      code,
      mockUserid: demo?.userid,
      mockName: demo?.name,
    })
    const token = res.data?.token || extractWecomToken(res.data)
    if (!token) throw new Error('企微免登未返回有效登录凭证')
    setToken(token)
    const userStore = useUserStore()
    userStore.token = token
    try {
      await userStore.getInfo()
    } catch {
      // 用户信息加载失败由后续路由守卫重试，不阻断免登
    }
    await router.replace(redirectPath.value)
  } catch (err) {
    errorMsg.value = formatError(err, '企微免登失败，请稍后重试')
  } finally {
    processing.value = false
  }
}

function handleDemoLogin() {
  void completeLogin('', {
    userid: demoUserid.value.trim() || 'demo_user',
    name: demoName.value.trim() || '演示员工',
  })
}

async function performOauthRedirect(showError: boolean) {
  oauthLoading.value = true
  try {
    const res = await getWecomOauthUrl(window.location.href, 'wecom_login')
    const url = res.data?.url
    if (!url) throw new Error('未获取到企业微信授权地址')
    window.location.href = url
  } catch (err) {
    if (showError) {
      errorMsg.value = formatError(err, '获取企业微信授权地址失败')
    }
    oauthLoading.value = false
  }
}

function handleOauthRedirect() {
  void performOauthRedirect(true)
}

function goPasswordLogin() {
  void router.push({ path: '/login', query: { redirect: redirectPath.value } })
}

onMounted(() => {
  const code = typeof route.query.code === 'string' ? route.query.code.trim() : ''
  if (code) {
    void completeLogin(code)
    return
  }
  if (getToken()) {
    void router.replace(redirectPath.value)
    return
  }
  if (isWecomBrowser()) {
    void performOauthRedirect(true)
  }
})
</script>

<style scoped>
.wecom-auth-page {
  padding-top: 28px;
}

.auth-hero {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 8px;
  padding: 10px 12px 4px;
  text-align: center;

  h1 {
    margin: 6px 0 0;
    font-size: 22px;
    font-weight: 700;
    color: #0f172a;
  }

  p {
    margin: 0;
    font-size: 12px;
    line-height: 1.6;
    color: #64748b;
  }
}

.auth-logo {
  width: 64px;
  height: 64px;
  border-radius: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #ffffff;
  background: linear-gradient(135deg, #2563eb 0%, #0ea5e9 100%);
  box-shadow: 0 16px 30px -16px rgba(37, 99, 235, 0.8);
}

.auth-status-card {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  font-size: 13px;
  color: #2563eb;
}

.auth-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.auth-tip {
  margin-top: -4px;
}

.auth-form :deep(.el-form-item) {
  margin-bottom: 12px;
}

.auth-login-link {
  margin: 0 !important;
}

.auth-footnote {
  text-align: center;
  font-size: 11px;
  color: #94a3b8;
  word-break: break-all;
}
</style>
