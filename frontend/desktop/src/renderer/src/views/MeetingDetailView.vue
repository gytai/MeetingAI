<script setup lang="ts">
/**
 * 会议详情：录音卡片 + 系列复盘 + 概览 / 纪要 / 行动项 / 实时原文四个标签。
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'

import ActionsPanel from '../components/ActionsPanel.vue'
import EditMeetingDialog from '../components/EditMeetingDialog.vue'
import MinutesPanel from '../components/MinutesPanel.vue'
import RecordingCard from '../components/RecordingCard.vue'
import SeriesPanel from '../components/SeriesPanel.vue'
import TranscriptPanel from '../components/TranscriptPanel.vue'
import type { MeetingDetail, RecordingItem } from '@shared/types'

const route = useRoute()
const router = useRouter()

const meetingId = computed(() => Number(route.params.id))
const tab = ref<'overview' | 'minutes' | 'actions' | 'transcript'>('overview')
const detail = ref<MeetingDetail | null>(null)
const recordings = ref<RecordingItem[]>([])
const loading = ref(false)
const error = ref('')
const showEdit = ref(false)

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

    const recordingResult = await window.desktop.listRecordings(meetingId.value)
    if (recordingResult.ok) recordings.value = recordingResult.data?.data ?? []
  } finally {
    loading.value = false
  }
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
          <span v-if="detail?.plannedStartTime"> · 计划开始 {{ detail.plannedStartTime }}</span>
        </p>
      </div>
      <div class="heading-actions">
        <el-button size="small" @click="showEdit = true">编辑会议</el-button>
      </div>
    </div>

    <EditMeetingDialog
      v-if="showEdit && detail"
      :meeting-id="meetingId"
      :title="detail.title || ''"
      :series-key="detail.seriesKey || ''"
      :planned-start-time="detail.plannedStartTime ?? null"
      @close="showEdit = false"
      @saved="load"
    />

    <RecordingCard
      :meeting-id="meetingId"
      :local-meeting-id="`srv_${meetingId}`"
      :meeting-title="detail?.title || ''"
      @recorded="load"
    />
    <SeriesPanel :series-key="detail?.seriesKey || ''" :meeting-id="meetingId" />

    <p v-if="error" class="form-error">{{ error }}</p>
    <div v-if="loading" class="empty-card"><p>正在加载…</p></div>

    <template v-else>
      <div class="detail-tabs" style="display: flex; gap: 3px; padding: 4px; margin-bottom: 15px; border-radius: 10px; background: rgba(226, 232, 240, 0.62)">
        <el-button
          v-for="item in [
            { key: 'overview', label: '会议概览' },
            { key: 'minutes', label: '会议纪要' },
            { key: 'actions', label: '行动项' },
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
              <span>Mac 首版仅支持麦克风，不请求系统声音权限；Windows 支持麦克风与 WASAPI loopback。</span>
            </div>
          </div>
          <div class="info-item">
            <div>
              <strong>网络中断也不会丢录音</strong>
              <span>音频会先加密保存在本机，连接恢复后显示「待同步」并按 4MB 分片断点续传。</span>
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

      <MinutesPanel v-else-if="tab === 'minutes'" :meeting-id="meetingId" />
      <ActionsPanel v-else-if="tab === 'actions'" :meeting-id="meetingId" />
      <TranscriptPanel v-else :meeting-id="meetingId" />
    </template>
  </section>
</template>
