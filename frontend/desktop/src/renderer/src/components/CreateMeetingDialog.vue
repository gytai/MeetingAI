<script setup lang="ts">
/**
 * 新建会议：支持会议系列 seriesKey，并带出上期未完成待办。
 * 断网或未登录时只写本地草稿，恢复后按同一幂等键同步。
 */
import { ref, watch } from 'vue'
import { useRouter } from 'vue-router'

import { createMeetingRoute } from '@shared/createMeeting'
import type { ActionItem } from '@shared/types'

const emit = defineEmits<{ (event: 'close'): void; (event: 'created'): void }>()
const router = useRouter()

const title = ref('')
const description = ref('')
const seriesKey = ref('')
const plannedStartTime = ref('')
const pending = ref<ActionItem[]>([])
const pendingError = ref('')
const loadingPending = ref(false)
const submitting = ref(false)
const error = ref('')

async function loadPending(): Promise<void> {
  pending.value = []
  pendingError.value = ''
  const key = seriesKey.value.trim()
  if (!key) return
  loadingPending.value = true
  try {
    const result = await window.desktop.seriesPending(key)
    if (result.ok) pending.value = result.data?.data ?? []
    else pendingError.value = result.message
  } finally {
    loadingPending.value = false
  }
}

watch(seriesKey, () => {
  void loadPending()
})

async function submit(): Promise<void> {
  error.value = ''
  if (!title.value.trim()) {
    error.value = '会议主题不能为空'
    return
  }
  submitting.value = true
  try {
    const result = await window.desktop.createMeeting({
      title: title.value.trim(),
      description: description.value.trim(),
      seriesKey: seriesKey.value.trim(),
      // 计划开始时间用于会前 10 分钟提醒；留空表示不提醒
      plannedStartTime: plannedStartTime.value ? new Date(plannedStartTime.value).toISOString() : null,
    })
    if (!result.ok) {
      error.value = result.message
      return
    }
    emit('created')
    emit('close')
    // 创建后进入可达入口：在线会议进详情页，离线草稿进本机会议页（可直接录音）
    await router.push(createMeetingRoute(result.data))
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal">
      <div class="modal-head">
        <div>
          <h3>新建会议</h3>
          <p>创建后可以立即开始现场录音，也可以稍后上传本地文件。</p>
        </div>
        <button class="nav-item" style="width: auto; min-height: 28px" type="button" @click="emit('close')">关闭</button>
      </div>

      <div class="field">
        <label for="meeting-title">会议主题</label>
        <el-input id="meeting-title" v-model="title" placeholder="例如 数据工程部周会" />
      </div>

      <div class="field">
        <label for="meeting-series">会议系列 <span class="optional">用于带出上期未完成待办</span></label>
        <el-input id="meeting-series" v-model="seriesKey" placeholder="例如 数据工程部周会" />
      </div>

      <div class="field">
        <label for="meeting-planned">计划开始时间 <span class="optional">用于会前 10 分钟提醒</span></label>
        <div style="display: flex; gap: 8px; align-items: center">
          <input
            id="meeting-planned"
            v-model="plannedStartTime"
            class="el-input__inner"
            type="datetime-local"
            style="flex: 1; height: 32px"
          />
          <el-button size="small" :disabled="!plannedStartTime" @click="plannedStartTime = ''">清空</el-button>
        </div>
      </div>

      <div class="field">
        <label for="meeting-description">会议说明 <span class="optional">可选</span></label>
        <el-input id="meeting-description" v-model="description" type="textarea" :rows="3" />
      </div>

      <div v-if="loadingPending" class="settings-subnote">正在查询同系列上期未完成待办…</div>
      <div v-else-if="pending.length" class="settings-subnote">
        <strong>自动带出上期未完成待办</strong>
        <div v-for="item in pending" :key="item.actionId || item.taskTitle" style="margin-top: 4px">
          {{ item.taskTitle }}
          <span v-if="item.assigneeName">· 负责人：{{ item.assigneeName }}</span>
          <span v-if="item.dueDate">· 截止：{{ item.dueDate }}</span>
        </div>
      </div>
      <div v-else-if="pendingError" class="settings-subnote">{{ pendingError }}</div>
      <div v-else-if="seriesKey.trim()" class="settings-subnote">该系列暂无未完成待办。</div>

      <div class="platform-note">
        断网或未登录时，会议会先写入本机草稿；恢复后按同一幂等键创建，不会产生重复会议。
      </div>

      <p v-if="error" class="form-error">{{ error }}</p>

      <div class="modal-footer">
        <el-button @click="emit('close')">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="submit">创建会议</el-button>
      </div>
    </div>
  </div>
</template>
