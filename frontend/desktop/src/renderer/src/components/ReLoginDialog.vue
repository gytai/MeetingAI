<script setup lang="ts">
/**
 * 401 重新登录引导：暂停队列，核对同一服务器与账号后恢复。
 * 不删除本地会议、录音、uploadId 或分片元数据，也没有虚构的刷新接口。
 */
import { ref } from 'vue'

import { appState, setAuthExpired, setSession } from '../state'

const password = ref('')
const submitting = ref(false)
const error = ref('')

async function submit(): Promise<void> {
  error.value = ''
  const session = appState.session
  if (!session) return
  submitting.value = true
  try {
    const result = await window.desktop.login({
      serverAddress: session.server.baseUrl,
      apiPrefix: session.server.apiPrefix,
      account: session.account,
      password: password.value,
    })
    if (!result.ok) {
      error.value = result.message
      return
    }
    setSession(result.data)
    setAuthExpired('')
    // 重新登录后同时恢复会议与录音队列，先 query 再续传
    await window.desktop.syncQueue()
    await window.desktop.syncUploads()
  } finally {
    submitting.value = false
  }
}

function later(): void {
  setAuthExpired('')
}
</script>

<template>
  <div class="modal-backdrop">
    <div class="modal">
      <div class="modal-head">
        <div>
          <h3>登录态已过期（401）</h3>
          <p>上传队列已暂停，原始录音、uploadId 与分片元数据都保留在本机。</p>
        </div>
      </div>

      <div class="connection-state-list">
        <div class="connection-state">
          <span>服务器地址</span>
          <em style="color: #334155">{{ appState.session?.server.baseUrl }}{{ appState.session?.server.apiPrefix }}</em>
        </div>
        <div class="connection-state">
          <span>重新登录账号</span>
          <em style="color: #334155">{{ appState.session?.account }}</em>
        </div>
        <div class="connection-state">
          <span>恢复顺序</span>
          <em style="color: #334155">先查询已收分片，再续传</em>
        </div>
      </div>

      <div class="field" style="margin-top: 14px">
        <label for="relogin-password">密码</label>
        <el-input id="relogin-password" v-model="password" type="password" show-password placeholder="重新输入同一账号密码" />
      </div>

      <p v-if="error" class="form-error">{{ error }}</p>

      <div class="modal-footer">
        <el-button @click="later">稍后登录</el-button>
        <el-button type="primary" :loading="submitting" :disabled="!password" @click="submit">重新登录并恢复</el-button>
      </div>
    </div>
  </div>
</template>
