<script setup lang="ts">
/**
 * 本机（离线）会议详情：离线建会后即可开始录音，联网后按同一幂等键建会并上传。
 */
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import RecordingCard from '../components/RecordingCard.vue'
import type { LocalMeeting, LocalRecording } from '@shared/types'
import { recordingStateLabel } from '@shared/recordingState'

const route = useRoute()
const router = useRouter()

const localMeetingId = computed(() => String(route.params.localMeetingId || ''))
const meeting = ref<LocalMeeting | null>(null)
const recordings = ref<LocalRecording[]>([])
const error = ref('')
const syncing = ref(false)

async function load(): Promise<void> {
  const meetings = await window.desktop.listLocalMeetings()
  meeting.value = meetings.find((item) => item.localMeetingId === localMeetingId.value) ?? null
  const all = await window.desktop.listLocalRecordings()
  recordings.value = all.filter((item) => item.localMeetingId === localMeetingId.value)
  if (!meeting.value) error.value = '未找到该本机会议'
}

async function syncNow(): Promise<void> {
  syncing.value = true
  try {
    await window.desktop.syncQueue()
    await window.desktop.syncUploads()
    await load()
  } finally {
    syncing.value = false
  }
}

async function retry(localRecordingId: string): Promise<void> {
  await window.desktop.retryUpload(localRecordingId)
  await load()
}

onMounted(load)
</script>

<template>
  <section class="page">
    <button
      class="nav-item"
      style="width: auto; min-height: 30px; color: var(--muted)"
      type="button"
      @click="router.push('/home')"
    >
      ← 返回我的会议
    </button>

    <div class="page-heading">
      <div>
        <h1>{{ meeting?.title || '本机会议' }}</h1>
        <p>
          幂等键 {{ localMeetingId }} ·
          {{ meeting?.serverMeetingId ? `已映射到会议 ${meeting.serverMeetingId}` : '尚未同步到服务端' }}
        </p>
      </div>
      <div class="heading-actions">
        <el-button :loading="syncing" @click="syncNow">立即同步</el-button>
      </div>
    </div>

    <p v-if="error" class="form-error">{{ error }}</p>

    <RecordingCard
      :meeting-id="meeting?.serverMeetingId ?? null"
      :local-meeting-id="localMeetingId"
      :meeting-title="meeting?.title || '本机会议'"
      @recorded="load"
    />

    <section class="glass-card section-card">
      <div class="section-head">
        <div>
          <h3>本机录音</h3>
          <p>上传成功后本地副本保留 7 天自动清理；未同步文件不会被清理</p>
        </div>
      </div>

      <div v-if="!recordings.length" class="empty-card">
        <h3>还没有录音</h3>
        <p>点击上方「开始录音」，音频会加密保存在本机。</p>
      </div>
      <div v-else class="action-list">
        <div v-for="item in recordings" :key="item.localRecordingId" class="action-item">
          <div style="flex: 1">
            <strong>{{ item.fileName }}</strong>
            <div class="action-meta">
              <span>{{ recordingStateLabel(item.state) }}</span>
              <span>{{ Math.round(item.fileSize / 1024 / 1024) }} MB</span>
              <span v-if="item.lastError">{{ item.lastError }}</span>
            </div>
          </div>
          <el-button
            v-if="item.state === 'failed' || item.state === 'protected' || item.state === 'auth_paused'"
            size="small"
            @click="retry(item.localRecordingId)"
          >
            重试
          </el-button>
        </div>
      </div>
    </section>
  </section>
</template>
