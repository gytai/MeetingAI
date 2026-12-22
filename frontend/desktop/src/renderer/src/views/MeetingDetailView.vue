<script setup lang="ts">
/**
 * 会议详情：概览 / 纪要 / 行动项 / 实时原文四个标签。
 * 纪要编辑与发言人重命名入口留位给 M4；现场录音采集属 M3。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import RecordingCard from '../components/RecordingCard.vue'
import type { ActionItem, MeetingDetail, MinutesItem, RecordingItem, TranscriptItem } from '@shared/types'

const route = useRoute()
const router = useRouter()

const meetingId = computed(() => Number(route.params.id))
const tab = ref<'overview' | 'minutes' | 'actions' | 'transcript'>('overview')
const detail = ref<MeetingDetail | null>(null)
const transcripts = ref<TranscriptItem[]>([])
const minutes = ref<MinutesItem[]>([])
const latestMinutes = ref<MinutesItem | null>(null)
const actions = ref<ActionItem[]>([])
const recordings = ref<RecordingItem[]>([])
const loading = ref(false)
const error = ref('')

async function load(): Promise<void> {
  if (!Number.isFinite(meetingId.value)) return
  loading.value = true
  error.value = ''
  try {
    const result = await window.desktop.getMeeting(meetingId.value)
    if (!result.ok) {
      error.value = result.message
      return
    }
    detail.value = result.data?.data ?? (result.data as MeetingDetail)

    const [transcriptResult, minutesResult, actionResult, recordingResult] = await Promise.all([
      window.desktop.listTranscripts(meetingId.value),
      window.desktop.getMinutes(meetingId.value),
      window.desktop.listActions({ meetingId: meetingId.value, pageNum: 1, pageSize: 50 }),
      window.desktop.listRecordings(meetingId.value),
    ])
    if (transcriptResult.ok) transcripts.value = transcriptResult.data?.data ?? []
    if (minutesResult.ok) {
      const payload = minutesResult.data?.data
      minutes.value = payload?.list ?? []
      latestMinutes.value = payload?.latest ?? null
    }
    if (actionResult.ok) actions.value = actionResult.data.rows
    if (recordingResult.ok) recordings.value = recordingResult.data?.data ?? []
  } finally {
    loading.value = false
  }
}

async function toggleAction(action: ActionItem): Promise<void> {
  const nextStatus = action.status === '2' ? '0' : '2'
  const result = await window.desktop.updateAction({ actionId: action.actionId, status: nextStatus })
  if (result.ok) await load()
  else error.value = result.message
}

function formatMs(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000))
  const hh = String(Math.floor(total / 3600)).padStart(2, '0')
  const mm = String(Math.floor((total % 3600) / 60)).padStart(2, '0')
  const ss = String(total % 60).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}

watch(meetingId, load)
onMounted(load)
</script>

<template>
  <section class="page">
    <button class="nav-item" style="width: auto; min-height: 30px; color: var(--muted)" type="button" @click="router.push('/home')">
      ← 返回我的会议
    </button>

    <div class="page-heading">
      <div>
        <h1>{{ detail?.title || '会议详情' }}</h1>
        <p>
          <span v-if="detail?.seriesKey">系列：{{ detail.seriesKey }} · </span>
          <span v-if="detail?.hostUserName">主持：{{ detail.hostUserName }} · </span>
          <span>逐字稿 {{ detail?.transcriptCount ?? 0 }} 条 · 录音 {{ recordings.length }} 段</span>
        </p>
      </div>
    </div>

    <RecordingCard :meeting-id="meetingId" :meeting-title="detail?.title || ''" @recorded="load" />

    <p v-if="error" class="form-error">{{ error }}</p>
    <div v-if="loading" class="empty-card"><p>正在加载…</p></div>

    <template v-else>
      <div class="detail-tabs" style="display: flex; gap: 3px; padding: 4px; margin-bottom: 15px; border-radius: 10px; background: rgba(226, 232, 240, 0.62)">
        <el-button
          v-for="item in [
            { key: 'overview', label: '会议概览' },
            { key: 'minutes', label: '会议纪要' },
            { key: 'actions', label: `行动项 ${actions.length}` },
            { key: 'transcript', label: '实时原文' },
          ]"
          :key="item.key"
          size="small"
          :type="tab === item.key ? 'primary' : 'default'"
          @click="tab = item.key as typeof tab"
        >
          {{ item.label }}
        </el-button>
      </div>

      <section v-if="tab === 'overview'" class="glass-card section-card">
        <div class="section-head">
          <div>
            <h3>会议准备</h3>
            <p>开始前确认录音输入，会议内容只会保存到当前服务器。</p>
          </div>
          <span class="tag tag-ready">服务器已连接</span>
        </div>
        <div class="info-list">
          <div class="info-item">
            <div>
              <strong>按平台选择录音输入</strong>
              <span>Mac 首版仅支持麦克风，不请求系统声音权限；Windows 的麦克风与 WASAPI loopback 属 M3。</span>
            </div>
          </div>
          <div class="info-item">
            <div>
              <strong>网络中断也不会丢录音</strong>
              <span>音频会先保存在本机，连接恢复后显示「待同步」并自动上传（M3 实现分片上传）。</span>
            </div>
          </div>
          <div class="info-item">
            <div>
              <strong>结束后查看纪要</strong>
              <span>转写完成后，纪要和行动项会出现在下方标签页。</span>
            </div>
          </div>
        </div>

        <div class="platform-note">
          上方录音卡片负责采集与上传：单文件上限 500MB，同一会议可追加多段，默认不设单会议累计上限。
        </div>

        <div v-if="recordings.length" class="action-list" style="margin-top: 12px">
          <div v-for="rec in recordings" :key="rec.recordingId" class="action-item">
            <div>
              <strong>{{ rec.title || rec.fileName }}</strong>
              <div class="action-meta">
                <span>{{ rec.mimeType }}</span>
                <span>{{ Math.round(rec.fileSize / 1024 / 1024) }} MB</span>
                <span>{{ rec.transcribeStatus }}</span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section v-else-if="tab === 'minutes'">
        <div v-if="latestMinutes" class="glass-card summary-card">
          <div class="section-head">
            <div>
              <h3>
                会议纪要
                <el-button link type="primary" size="small" disabled>编辑（M4）</el-button>
              </h3>
              <p>版本 v{{ latestMinutes.version }} · 最后更新 {{ latestMinutes.createTime || '未知' }}</p>
            </div>
            <span class="tag tag-ready">已生成</span>
          </div>
          <p>{{ latestMinutes.summaryMd || '暂无纪要正文' }}</p>
        </div>
        <div v-else class="glass-card empty-card">
          <h3>还没有纪要</h3>
          <p>录音转写完成后会自动生成会议纪要。</p>
        </div>
        <div v-if="minutes.length > 1" class="settings-subnote">共 {{ minutes.length }} 个版本，最新为 v{{ latestMinutes?.version }}。</div>
      </section>

      <section v-else-if="tab === 'actions'">
        <div v-if="actions.length" class="action-list">
          <label v-for="action in actions" :key="action.actionId" class="action-item">
            <input
              type="checkbox"
              :checked="action.status === '2'"
              @change="toggleAction(action)"
            />
            <div>
              <strong :style="action.status === '2' ? 'text-decoration: line-through; color: var(--muted)' : ''">
                {{ action.taskTitle }}
              </strong>
              <div class="action-meta">
                <span v-if="action.assigneeName">负责人：{{ action.assigneeName }}</span>
                <span v-if="action.dueDate">截止：{{ action.dueDate }}</span>
                <span>状态：{{ action.status }}</span>
              </div>
            </div>
          </label>
        </div>
        <div v-else class="glass-card empty-card">
          <h3>还没有行动项</h3>
          <p>纪要生成后会自动拆解待办。</p>
        </div>
      </section>

      <section v-else>
        <div v-if="transcripts.length" class="glass-card summary-card">
          <div class="section-head">
            <div>
              <h3>实时原文</h3>
              <p>按发言人整理；发言人重命名入口留位给 M4</p>
            </div>
          </div>
          <div v-for="item in transcripts" :key="item.transcriptId" class="transcript-line">
            <span class="transcript-time">{{ formatMs(item.startMs) }}</span>
            <span class="transcript-speaker">
              {{ item.speakerLabel }}
              <el-button link type="primary" size="small" disabled>重命名（M4）</el-button>
            </span>
            <span class="transcript-copy">{{ item.content }}</span>
          </div>
        </div>
        <div v-else class="glass-card empty-card">
          <h3>还没有原文</h3>
          <p>录音开始并转写后，原文会持续更新。</p>
        </div>
      </section>
    </template>
  </section>
</template>
