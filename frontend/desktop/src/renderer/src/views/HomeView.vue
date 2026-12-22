<script setup lang="ts">
/**
 * 我的会议：统计、最近会议与断网待同步提示。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'

import CreateMeetingDialog from '../components/CreateMeetingDialog.vue'
import { formatBytes } from '@shared/cleanup'
import { recordingStateLabel } from '@shared/recordingState'
import type { LocalMeeting, LocalRecording, MeetingItem } from '@shared/types'
import { appState, setOnline } from '../state'

const router = useRouter()
const meetings = ref<MeetingItem[]>([])
const total = ref(0)
const localMeetings = ref<LocalMeeting[]>([])
const queuePaused = ref(false)
const queueReason = ref('')
const loading = ref(false)
const error = ref('')
const showCreate = ref(false)
const syncing = ref(false)

const localRecordings = ref<LocalRecording[]>([])
const pendingLocal = computed(() => localMeetings.value.filter((item) => item.serverMeetingId === null))
const pendingRecordings = computed(() => localRecordings.value.filter((item) => item.state !== 'completed'))
const pendingBytes = computed(() => pendingRecordings.value.reduce((sum, item) => sum + item.fileSize, 0))
const liveCount = computed(() => meetings.value.filter((item) => item.status === '1').length)
const minutesCount = computed(() => meetings.value.filter((item) => (item.latestMinutesVersion ?? 0) > 0).length)
const pendingRecordingCount = computed(() =>
  meetings.value.reduce((sum, item) => sum + (item.pendingRecordingCount ?? 0), 0),
)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await window.desktop.listMeetings({ pageNum: 1, pageSize: 20 })
    if (result.ok) {
      meetings.value = result.data.rows
      total.value = result.data.total
      setOnline(true)
    } else {
      error.value = result.message
      if (result.kind === 'network' || result.kind === 'timeout') setOnline(false)
    }
    localMeetings.value = await window.desktop.listLocalMeetings()
    localRecordings.value = await window.desktop.listLocalRecordings()
    const queue = await window.desktop.queueSnapshot()
    queuePaused.value = queue.paused
    queueReason.value = queue.pauseReason
  } finally {
    loading.value = false
  }
}

async function syncNow(): Promise<void> {
  syncing.value = true
  try {
    await window.desktop.syncQueue()
    await load()
  } finally {
    syncing.value = false
  }
}

async function syncUploads(): Promise<void> {
  syncing.value = true
  try {
    await window.desktop.syncUploads()
    await load()
  } finally {
    syncing.value = false
  }
}

async function retryUpload(localRecordingId: string): Promise<void> {
  await window.desktop.retryUpload(localRecordingId)
  await load()
}

function openLocal(localMeetingId: string): void {
  void router.push(`/local/${localMeetingId}`)
}

function openDetail(meetingId: number): void {
  void router.push(`/meeting/${meetingId}`)
}

function formatDate(value?: string | null): { day: string; month: string } {
  if (!value) return { day: '--', month: '' }
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return { day: '--', month: '' }
  return { day: String(date.getDate()).padStart(2, '0'), month: `${date.getMonth() + 1}月` }
}

onMounted(load)
</script>

<template>
  <section class="page">
    <div class="page-heading">
      <div>
        <h1>我的会议</h1>
        <p>服务端数据为准；断网时新建的会议会先保存在本机，恢复后按同一幂等键自动同步。</p>
      </div>
      <div class="heading-actions">
        <el-button @click="load">刷新</el-button>
        <el-button type="primary" @click="showCreate = true">新建会议</el-button>
      </div>
    </div>

    <div v-if="queuePaused" class="sync-banner">
      <div>
        <strong>同步队列已暂停</strong>
        <span>{{ queueReason || '登录已过期，请核对服务器地址后重新登录' }}</span>
      </div>
      <el-button size="small" :loading="syncing" @click="syncNow">重新登录后重试</el-button>
    </div>

    <div v-if="pendingRecordings.length" class="sync-banner">
      <div>
        <strong>有 {{ pendingRecordings.length }} 段录音等待上传（{{ formatBytes(pendingBytes) }}）</strong>
        <span>已加密保存在本机，联网后按 4MB 分片断点续传；未同步数据不会被清理。</span>
      </div>
      <el-button size="small" :loading="syncing" @click="syncUploads">立即重试</el-button>
    </div>

    <div v-else-if="pendingLocal.length" class="sync-banner">
      <div>
        <strong>有 {{ pendingLocal.length }} 场会议等待同步</strong>
        <span>已保存在本机，网络恢复后将按同一幂等键创建，不会产生重复会议。</span>
      </div>
      <el-button size="small" :loading="syncing" @click="syncNow">立即重试</el-button>
    </div>

    <p v-if="error" class="form-error">{{ error }}</p>

    <div class="stat-grid">
      <div class="stat-card">
        <span class="stat-label">会议总数</span>
        <strong class="stat-number">{{ total }}</strong>
        <div class="stat-foot">服务端列表</div>
      </div>
      <div class="stat-card">
        <span class="stat-label">进行中的会议</span>
        <strong class="stat-number">{{ liveCount }}</strong>
        <div class="stat-foot">当前页</div>
      </div>
      <div class="stat-card">
        <span class="stat-label">已生成纪要</span>
        <strong class="stat-number">{{ minutesCount }}</strong>
        <div class="stat-foot">当前页</div>
      </div>
      <div class="stat-card">
        <span class="stat-label">待同步本地会议</span>
        <strong class="stat-number">{{ pendingLocal.length }}</strong>
        <div class="stat-foot">断网兜底</div>
      </div>
    </div>

    <section class="glass-card section-card">
      <div class="section-head">
        <div>
          <h3>最近会议</h3>
          <p>点击会议进入详情，查看纪要、行动项与实时原文</p>
        </div>
        <span v-if="pendingRecordingCount" class="tag tag-warn">{{ pendingRecordingCount }} 段录音待转写</span>
      </div>

      <div v-if="loading" class="empty-card"><p>正在加载…</p></div>
      <div v-else-if="!meetings.length" class="empty-card">
        <h3>还没有会议</h3>
        <p>新建一场会议，或等待服务端同步历史会议。</p>
      </div>
      <div v-else>
        <div v-for="item in meetings" :key="item.meetingId" class="meeting-row">
          <div class="date-tile">
            <strong>{{ formatDate(item.createTime).day }}</strong>
            <span>{{ formatDate(item.createTime).month }}</span>
          </div>
          <div class="meeting-main">
            <strong>{{ item.title }}</strong>
            <div class="meeting-meta">
              <span v-if="item.seriesKey">系列：{{ item.seriesKey }}</span>
              <span v-if="item.hostUserName">主持：{{ item.hostUserName }}</span>
              <span>逐字稿 {{ item.transcriptCount ?? 0 }} 条</span>
            </div>
          </div>
          <el-button link type="primary" @click="openDetail(item.meetingId)">查看详情</el-button>
        </div>
      </div>
    </section>

    <section v-if="pendingLocal.length" class="glass-card section-card" style="margin-top: 18px">
      <div class="section-head">
        <div>
          <h3>本机待同步会议</h3>
          <p>失败或未完成的数据继续受保护，不会自动清理</p>
        </div>
      </div>
      <div v-for="item in pendingLocal" :key="item.localMeetingId" class="meeting-row">
        <div class="date-tile"><strong>本</strong><span>地</span></div>
        <div class="meeting-main">
          <strong>{{ item.title }}</strong>
          <div class="meeting-meta">
            <span>{{ item.localMeetingId }}</span>
            <span>{{ item.syncState }}</span>
            <span v-if="item.lastError">{{ item.lastError }}</span>
          </div>
        </div>
        <div style="display: flex; gap: 8px; align-items: center">
          <span class="tag tag-warn">待同步</span>
          <el-button size="small" type="primary" @click="openLocal(item.localMeetingId)">进入并录音</el-button>
        </div>
      </div>
    </section>

    <section v-if="pendingRecordings.length" class="glass-card section-card" style="margin-top: 18px">
      <div class="section-head">
        <div>
          <h3>本机录音上传队列</h3>
          <p>失败或受保护的数据继续保留，可手动重试</p>
        </div>
      </div>
      <div v-for="item in pendingRecordings" :key="item.localRecordingId" class="meeting-row">
        <div class="date-tile"><strong>录</strong><span>音</span></div>
        <div class="meeting-main">
          <strong>{{ item.fileName }}</strong>
          <div class="meeting-meta">
            <span>{{ recordingStateLabel(item.state) }}</span>
            <span>{{ formatBytes(item.fileSize) }}</span>
            <span v-if="item.lastError">{{ item.lastError }}</span>
          </div>
        </div>
        <el-button size="small" @click="retryUpload(item.localRecordingId)">重试</el-button>
      </div>
    </section>

    <CreateMeetingDialog v-if="showCreate" @close="showCreate = false" @created="load" />
  </section>
</template>
