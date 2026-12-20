<template>
  <div
    class="transcript-panel"
    :style="{ '--tp-font-scale': String(fontScale || 1) }"
  >
    <!-- 1. 原始录音段管理与重新转写汇总面板 -->
    <section class="recordings-card">
      <div class="section-head">
        <div class="section-head-left">
          <h3 class="section-title">原始录音存储（共 {{ recordings.length }} 段）</h3>
          <el-tag
            v-if="pendingCount > 0"
            type="warning"
            effect="dark"
            size="small"
          >
            {{ pendingCount }} 段待转写
          </el-tag>
          <el-tag
            v-else-if="recordings.length > 0"
            type="success"
            effect="plain"
            size="small"
          >
            全部已转写
          </el-tag>

          <!-- 当前语音与大模型服务状态指示 -->
          <el-tag
            v-if="serviceHealth"
            :type="serviceHealth.allOk ? 'success' : 'danger'"
            size="small"
            effect="light"
            class="health-pill"
            @click="emit('refresh-health')"
          >
            {{
              serviceHealth.allOk
                ? `服务正常 (${serviceHealth.effectiveMode === 'mock' ? '演示模式' : '云端模式'})`
                : '语音/大模型服务暂不可达（点击重测）'
            }}
          </el-tag>
        </div>

        <div class="section-head-right">
          <el-button
            size="small"
            icon="Upload"
            @click="emit('open-import')"
          >
            导入离线录音
          </el-button>

          <el-dropdown
            split-button
            size="small"
            type="primary"
            :disabled="reprocessing || (recordings.length === 0 && transcripts.length === 0)"
            @click="emit('reprocess', false)"
            @command="(cmd: string) => emit('reprocess', cmd === 'all')"
          >
            {{ reprocessing ? '转写汇总中...' : '重新转写并汇总' }}
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="pending">
                  转写待处理录音并重新汇总纪要
                </el-dropdown-item>
                <el-dropdown-item
                  v-if="recordings.length > 0"
                  command="all"
                >
                  强制重新转写全部录音并汇总纪要
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </div>

      <!-- 后台转写与汇总进度条 -->
      <el-alert
        v-if="reprocessStatus && (reprocessStatus.running || reprocessStatus.stage === 'failed')"
        :type="reprocessStatus.stage === 'failed' ? 'error' : 'info'"
        show-icon
        :closable="reprocessStatus.stage === 'failed'"
        class="reprocess-alert"
      >
        <template #title>
          <span>{{ reprocessStatus.message || '正在处理会议录音与纪要汇总...' }}</span>
          <span
            v-if="reprocessStatus.running && reprocessStatus.totalRecordings > 0"
            class="progress-counter"
          >
            （已完成 {{ reprocessStatus.completedRecordings }}/{{ reprocessStatus.totalRecordings }} 段）
          </span>
        </template>
      </el-alert>

      <!-- 服务不可达时的温和提示 -->
      <el-alert
        v-if="serviceHealth && !serviceHealth.allOk"
        type="warning"
        show-icon
        :closable="false"
        class="reprocess-alert"
      >
        <template #title>
          当前{{ !serviceHealth.asrOk ? '语音识别服务' : '' }}{{ !serviceHealth.asrOk && !serviceHealth.llmOk ? '与' : '' }}{{ !serviceHealth.llmOk ? '大模型服务' : '' }}不可达：{{ serviceHealth.asrOk ? serviceHealth.llmMessage : serviceHealth.asrMessage }}。您仍可继续导入或在会议室在线录音，待服务恢复后再手动点击「重新转写并汇总」。
        </template>
      </el-alert>

      <div
        v-if="recordings.length === 0"
        class="recordings-empty"
      >
        暂无已落盘的原始录音文件。在会议室开启麦克风会自动按段保存原声，也可以点击右上角「导入离线录音」上传本地音频。
      </div>

      <div
        v-else
        class="recordings-list"
      >
        <div
          v-for="(rec, idx) in recordings"
          :key="rec.recordingId"
          class="recording-item"
        >
          <div class="recording-top">
            <div class="recording-meta">
              <span class="rec-index">#{{ idx + 1 }}</span>
              <span class="rec-title">{{ rec.title || rec.fileName }}</span>
              <el-tag
                size="small"
                :type="rec.sourceType === 'offline_import' ? 'info' : 'primary'"
                effect="plain"
              >
                {{ rec.sourceType === 'offline_import' ? '离线导入' : '在线录音' }}
              </el-tag>
              <el-tag
                size="small"
                :type="transcribeStatusType(rec.transcribeStatus)"
                :effect="rec.transcribeStatus === 'pending' || rec.transcribeStatus === 'failed' ? 'dark' : 'light'"
              >
                {{ transcribeStatusLabel(rec.transcribeStatus) }}
              </el-tag>
              <span class="rec-stats">
                {{ formatDuration(rec.durationMs) }} · {{ formatBytes(rec.fileSize) }}
                <template v-if="rec.transcriptCount > 0">
                  · 产出 {{ rec.transcriptCount }} 句
                </template>
              </span>
            </div>

            <div class="recording-ops">
              <el-button
                size="small"
                plain
                type="primary"
                :loading="loadingAudioId === rec.recordingId"
                @click="toggleAudioPlayer(rec)"
              >
                {{ activeAudioId === rec.recordingId ? '收起播放' : '试听原声' }}
              </el-button>
              <el-button
                size="small"
                link
                type="primary"
                @click="downloadAudio(rec)"
              >
                下载
              </el-button>
              <el-button
                size="small"
                link
                type="danger"
                @click="handleDeleteRecording(rec)"
              >
                删除
              </el-button>
            </div>
          </div>

          <div
            v-if="rec.transcribeError"
            class="rec-error"
          >
            转写失败原因：{{ rec.transcribeError }}
          </div>

          <div
            v-if="activeAudioId === rec.recordingId && audioUrls[rec.recordingId]"
            class="rec-player-wrap"
          >
            <audio
              :src="audioUrls[rec.recordingId]"
              controls
              autoplay
              class="rec-audio-player"
            />
          </div>
        </div>
      </div>
    </section>

    <!-- 2. 原始对话转写原文区（非 AI 总结） -->
    <section class="original-transcripts-card">
      <div class="section-head">
        <div class="section-head-left">
          <h3 class="section-title">原始录音内容原文</h3>
          <span class="sub-badge">完整对话转写逐字稿 · 非 AI 总结</span>
          <span class="count-chip">共 {{ transcripts.length }} 条发言</span>
        </div>

        <div class="section-head-right">
          <el-input
            v-model="localSearch"
            size="small"
            clearable
            placeholder="在原文中搜索关键词..."
            style="width: 210px"
          />
          <el-button
            size="small"
            icon="DocumentCopy"
            :disabled="transcripts.length === 0"
            @click="handleCopyOriginalText"
          >
            复制原文
          </el-button>
          <el-button
            size="small"
            icon="Download"
            :loading="exportingTxt"
            :disabled="transcripts.length === 0"
            @click="handleExportTxt"
          >
            导出原文 (.txt)
          </el-button>
        </div>
      </div>

      <!-- 说话人筛选条 -->
      <div
        v-if="speakerStats.length > 0"
        class="speaker-bar"
      >
        <div class="speaker-chips">
          <button
            type="button"
            class="spk-chip"
            :class="{ active: activeSpeaker === 'ALL' }"
            @click="activeSpeaker = 'ALL'"
          >
            全部说话人 ({{ transcripts.length }})
          </button>
          <button
            v-for="spk in speakerStats"
            :key="spk.name"
            type="button"
            class="spk-chip"
            :class="{ active: activeSpeaker === spk.name }"
            @click="activeSpeaker = activeSpeaker === spk.name ? 'ALL' : spk.name"
          >
            <span
              class="spk-dot"
              :style="{ backgroundColor: speakerColor(spk.name).fg }"
            />
            <span>{{ spk.name }}</span>
            <span class="spk-count">{{ spk.count }}</span>
          </button>
        </div>
        <span class="spk-hint">点击下方说话人名称可重命名</span>
      </div>

      <div
        v-if="groupedTranscripts.length === 0"
        class="transcripts-empty"
      >
        <template v-if="transcripts.length === 0">
          暂无原始对话转写内容。
          <template v-if="pendingCount > 0">
            当前已有 <b>{{ pendingCount }}</b> 段待转写录音，服务恢复后点击上方「重新转写并汇总」即可生成完整原文与纪要。
          </template>
          <template v-else>
            请进入会议室开始录音，或点击上方「导入离线录音」上传音频。
          </template>
        </template>
        <template v-else>
          没有匹配当前筛选条件的发言记录。
        </template>
      </div>

      <div
        v-else
        class="transcript-groups"
      >
        <article
          v-for="grp in groupedTranscripts"
          :key="grp.key"
          class="t-group"
          :style="{
            borderLeftColor: speakerColor(grp.speakerLabel).fg,
            backgroundColor: speakerColor(grp.speakerLabel).softBg,
          }"
        >
          <header class="t-group-head">
            <span
              class="t-avatar"
              :style="{ backgroundColor: speakerColor(grp.speakerLabel).fg }"
            >
              {{ speakerInitial(grp.speakerLabel) }}
            </span>
            <button
              type="button"
              class="t-speaker-btn"
              title="点击修改该说话人名称"
              :style="{
                backgroundColor: speakerColor(grp.speakerLabel).bg,
                color: speakerColor(grp.speakerLabel).fg,
              }"
              @click="handleRenameSpeaker(grp.speakerLabel)"
            >
              {{ grp.speakerLabel }}
            </button>
            <span class="t-time">{{ formatClockMs(grp.startMs) }}</span>
            <el-tag
              v-if="grp.sourceType === 'offline'"
              size="small"
              type="info"
              effect="plain"
            >
              录音转写
            </el-tag>
          </header>

          <div class="t-lines">
            <div
              v-for="item in grp.items"
              :key="item.transcriptId ?? `${item.seqNo}-${item.startMs}`"
              class="t-line"
            >
              <span class="t-line-time">{{ formatClockMs(item.startMs) }}</span>
              <span
                class="t-line-text"
                v-html="highlightText(item.content)"
              />
            </div>
          </div>
        </article>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, reactive, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { saveAs } from 'file-saver'
import modal from '@/plugins/modal'
import {
  deleteMeetingRecording,
  exportMeetingTranscripts,
  fetchMeetingRecordingBlob,
  renameMeetingTranscriptSpeaker,
  type MeetingRecordingItem,
  type MeetingServiceHealth,
  type ReprocessRecordingsStatus,
  type TranscriptItem,
} from '@/api/meeting'

const props = defineProps<{
  meetingId: number
  meetingTitle?: string
  transcripts: TranscriptItem[]
  recordings: MeetingRecordingItem[]
  serviceHealth?: MeetingServiceHealth | null
  reprocessing?: boolean
  reprocessStatus?: ReprocessRecordingsStatus | null
  fontScale?: number
  externalSearch?: string
}>()

const emit = defineEmits<{
  (e: 'open-import'): void
  (e: 'reprocess', retranscribeAll: boolean): void
  (e: 'refresh-all'): void
  (e: 'refresh-health'): void
}>()

const localSearch = ref('')
const activeSpeaker = ref('ALL')
const activeAudioId = ref<number | null>(null)
const loadingAudioId = ref<number | null>(null)
const exportingTxt = ref(false)
const audioUrls = reactive<Record<number, string>>({})

const effectiveKeyword = computed(() => (localSearch.value || props.externalSearch || '').trim())

const pendingCount = computed(
  () =>
    props.recordings.filter((r) =>
      ['pending', 'failed', 'transcribing'].includes(String(r.transcribeStatus || 'pending'))
    ).length
)

const SPEAKER_PALETTE = [
  { bg: '#E0F2FE', fg: '#0369A1', softBg: '#F8FBFF' },
  { bg: '#DCFCE7', fg: '#15803D', softBg: '#F7FDF9' },
  { bg: '#FEF3C7', fg: '#B45309', softBg: '#FFFDF5' },
  { bg: '#FCE7F3', fg: '#BE185D', softBg: '#FFF7FB' },
  { bg: '#E0E7FF', fg: '#3730A3', softBg: '#F8F9FF' },
  { bg: '#CCFBF1', fg: '#0F766E', softBg: '#F5FDFC' },
  { bg: '#FFEDD5', fg: '#C2410C', softBg: '#FFF9F5' },
  { bg: '#F3E8FF', fg: '#7E22CE', softBg: '#FBF8FF' },
]

function speakerColor(name: string) {
  const numMatch = (name || '').match(/(\d+)$/)
  if (numMatch) {
    const idx = Math.max(0, parseInt(numMatch[1], 10) - 1)
    return SPEAKER_PALETTE[idx % SPEAKER_PALETTE.length]
  }
  let hash = 0
  for (let i = 0; i < name.length; i++) {
    hash = (hash * 31 + name.charCodeAt(i)) | 0
  }
  return SPEAKER_PALETTE[Math.abs(hash) % SPEAKER_PALETTE.length]
}

function speakerInitial(name: string): string {
  const clean = (name || '').trim()
  if (!clean) return '?'
  const m = clean.match(/^说话人\s*(\d+)$/)
  if (m) return m[1]
  return clean.slice(0, 1)
}

const speakerStats = computed(() => {
  const counts = new Map<string, number>()
  for (const item of props.transcripts) {
    const label = item.speakerLabel || '说话人 1'
    counts.set(label, (counts.get(label) || 0) + 1)
  }
  return Array.from(counts.entries()).map(([name, count]) => ({ name, count }))
})

interface TranscriptGroup {
  key: string
  speakerLabel: string
  startMs: number
  sourceType?: string
  items: TranscriptItem[]
}

const groupedTranscripts = computed<TranscriptGroup[]>(() => {
  const kw = effectiveKeyword.value.toLowerCase()
  const filtered = props.transcripts.filter((item) => {
    const label = item.speakerLabel || '说话人 1'
    if (activeSpeaker.value !== 'ALL' && label !== activeSpeaker.value) return false
    if (kw && !item.content.toLowerCase().includes(kw) && !label.toLowerCase().includes(kw)) {
      return false
    }
    return true
  })

  const groups: TranscriptGroup[] = []
  for (const item of filtered) {
    const label = item.speakerLabel || '说话人 1'
    const last = groups[groups.length - 1]
    if (last && last.speakerLabel === label) {
      last.items.push(item)
    } else {
      groups.push({
        key: `${item.transcriptId ?? item.seqNo}-${item.startMs}-${label}`,
        speakerLabel: label,
        startMs: item.startMs ?? 0,
        sourceType: item.sourceType,
        items: [item],
      })
    }
  }
  return groups
})

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function highlightText(content: string): string {
  const safe = escapeHtml(content || '')
  const kw = effectiveKeyword.value
  if (!kw) return safe
  const escapedKw = kw.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  return safe.replace(new RegExp(escapedKw, 'gi'), (m) => `<mark class="tp-mark">${m}</mark>`)
}

function formatClockMs(ms: number): string {
  const totalSec = Math.max(0, Math.floor((ms || 0) / 1000))
  const h = Math.floor(totalSec / 3600)
  const m = String(Math.floor((totalSec % 3600) / 60)).padStart(2, '0')
  const s = String(totalSec % 60).padStart(2, '0')
  return h > 0 ? `${String(h).padStart(2, '0')}:${m}:${s}` : `${m}:${s}`
}

function formatDuration(ms: number): string {
  if (!ms || ms <= 0) return '时长未知'
  const sec = Math.max(1, Math.round(ms / 1000))
  const m = Math.floor(sec / 60)
  const s = sec % 60
  return m > 0 ? `${m}分${s}秒` : `${s}秒`
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function transcribeStatusLabel(status: string): string {
  switch (status) {
    case 'completed':
      return '已转写'
    case 'transcribing':
      return '转写中...'
    case 'failed':
      return '转写失败'
    default:
      return '待转写'
  }
}

function transcribeStatusType(status: string): 'success' | 'primary' | 'danger' | 'warning' {
  switch (status) {
    case 'completed':
      return 'success'
    case 'transcribing':
      return 'primary'
    case 'failed':
      return 'danger'
    default:
      return 'warning'
  }
}

async function ensureAudioObjectUrl(rec: MeetingRecordingItem): Promise<string | null> {
  if (audioUrls[rec.recordingId]) {
    return audioUrls[rec.recordingId]
  }
  loadingAudioId.value = rec.recordingId
  try {
    const blob = await fetchMeetingRecordingBlob(rec.recordingId)
    const url = URL.createObjectURL(blob)
    audioUrls[rec.recordingId] = url
    return url
  } catch {
    modal.msgError('加载录音音频失败，请稍后重试')
    return null
  } finally {
    loadingAudioId.value = null
  }
}

async function toggleAudioPlayer(rec: MeetingRecordingItem) {
  if (activeAudioId.value === rec.recordingId) {
    activeAudioId.value = null
    return
  }
  const url = await ensureAudioObjectUrl(rec)
  if (url) {
    activeAudioId.value = rec.recordingId
  }
}

async function downloadAudio(rec: MeetingRecordingItem) {
  try {
    const blob = await fetchMeetingRecordingBlob(rec.recordingId)
    saveAs(blob, rec.fileName || `${rec.title || '录音'}.wav`)
  } catch {
    modal.msgError('下载录音失败')
  }
}

async function handleDeleteRecording(rec: MeetingRecordingItem) {
  try {
    await modal.confirm(`确定删除录音段「${rec.title || rec.fileName}」吗？（已生成的对话原文不会被删除）`)
  } catch {
    return
  }
  await deleteMeetingRecording(rec.recordingId)
  if (audioUrls[rec.recordingId]) {
    URL.revokeObjectURL(audioUrls[rec.recordingId])
    delete audioUrls[rec.recordingId]
  }
  if (activeAudioId.value === rec.recordingId) {
    activeAudioId.value = null
  }
  modal.msgSuccess('录音已删除')
  emit('refresh-all')
}

async function handleRenameSpeaker(oldName: string) {
  try {
    const { value } = await ElMessageBox.prompt(
      '修改后将同步更新本场会议原文中该说话人的所有发言记录：',
      `重命名「${oldName}」`,
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        inputValue: oldName,
        inputValidator: (val) => {
          const t = (val || '').trim()
          if (!t) return '说话人名称不能为空'
          if (t.length > 32) return '名称不能超过 32 字'
          return true
        },
      }
    )
    const nextName = value.trim()
    if (!nextName || nextName === oldName) return
    await renameMeetingTranscriptSpeaker(props.meetingId, {
      oldSpeaker: oldName,
      newSpeaker: nextName,
    })
    if (activeSpeaker.value === oldName) {
      activeSpeaker.value = nextName
    }
    modal.msgSuccess(`已将「${oldName}」重命名为「${nextName}」`)
    emit('refresh-all')
  } catch {
    // cancelled
  }
}

function buildOriginalPlainText(): string {
  return props.transcripts
    .map((item) => `[${formatClockMs(item.startMs)}] ${item.speakerLabel || '说话人 1'}：${item.content}`)
    .join('\n')
}

async function handleCopyOriginalText() {
  const text = buildOriginalPlainText()
  if (!text.trim()) return
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text)
    } else {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    }
    modal.msgSuccess('已复制全部原始对话原文到剪贴板')
  } catch {
    modal.msgError('复制失败，请检查浏览器剪贴板权限')
  }
}

async function handleExportTxt() {
  exportingTxt.value = true
  const filename = `${props.meetingTitle || `会议_${props.meetingId}`}_对话原文.txt`
  try {
    const blob = await exportMeetingTranscripts(props.meetingId)
    if (blob && blob.size > 0) {
      saveAs(blob, filename)
    } else {
      saveAs(new Blob([buildOriginalPlainText()], { type: 'text/plain;charset=utf-8' }), filename)
    }
    modal.msgSuccess('原始对话原文已开始下载')
  } catch {
    saveAs(new Blob([buildOriginalPlainText()], { type: 'text/plain;charset=utf-8' }), filename)
  } finally {
    exportingTxt.value = false
  }
}

onBeforeUnmount(() => {
  for (const url of Object.values(audioUrls)) {
    URL.revokeObjectURL(url)
  }
})
</script>

<style scoped lang="scss">
.transcript-panel {
  display: flex;
  flex-direction: column;
  gap: 14px;
  font-size: calc(14px * var(--tp-font-scale, 1));
}

.recordings-card,
.original-transcripts-card {
  padding: 16px 18px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
}

.section-head-left {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.section-head-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.section-title {
  margin: 0;
  font-size: 15px;
  font-weight: 700;
  color: #0f172a;
}

.sub-badge {
  font-size: 12px;
  color: #0369a1;
  background: #e0f2fe;
  padding: 2px 8px;
  border-radius: 999px;
  font-weight: 500;
}

.count-chip {
  font-size: 12px;
  color: #64748b;
}

.health-pill {
  cursor: pointer;
}

.reprocess-alert {
  border-radius: 8px;
}

.progress-counter {
  margin-left: 6px;
  font-weight: 600;
}

.recordings-empty,
.transcripts-empty {
  padding: 26px 16px;
  text-align: center;
  color: #64748b;
  font-size: 13px;
  background: #f8fafc;
  border-radius: 10px;
  border: 1px dashed #cbd5e1;
  line-height: 1.7;
}

.recordings-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.recording-item {
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.recording-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}

.recording-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  min-width: 0;
}

.rec-index {
  font-size: 11px;
  font-weight: 700;
  color: #2563eb;
  background: #dbeafe;
  padding: 2px 7px;
  border-radius: 999px;
}

.rec-title {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
}

.rec-stats {
  font-size: 12px;
  color: #64748b;
  font-variant-numeric: tabular-nums;
}

.recording-ops {
  display: flex;
  align-items: center;
  gap: 6px;
}

.rec-error {
  font-size: 12px;
  color: #dc2626;
  background: #fef2f2;
  padding: 6px 10px;
  border-radius: 6px;
  border: 1px solid #fecaca;
}

.rec-player-wrap {
  padding-top: 2px;
}

.rec-audio-player {
  width: 100%;
  height: 36px;
}

.speaker-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.speaker-chips {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.spk-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  border-radius: 999px;
  border: 1px solid #cbd5e1;
  background: #ffffff;
  color: #334155;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;

  &.active {
    background: #1d4ed8;
    border-color: #1d4ed8;
    color: #ffffff;
  }
}

.spk-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.spk-count {
  opacity: 0.78;
}

.spk-hint {
  font-size: 12px;
  color: #94a3b8;
}

.transcript-groups {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.t-group {
  border-left: 3px solid #2563eb;
  border-radius: 10px;
  padding: 10px 14px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.t-group-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.t-avatar {
  width: 24px;
  height: 24px;
  border-radius: 50%;
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.t-speaker-btn {
  border: none;
  padding: 2px 9px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;

  &:hover {
    filter: brightness(0.95);
  }
}

.t-time {
  font-size: 12px;
  color: #64748b;
  font-variant-numeric: tabular-nums;
}

.t-lines {
  display: flex;
  flex-direction: column;
  gap: 5px;
  padding-left: 4px;
}

.t-line {
  display: flex;
  align-items: baseline;
  gap: 10px;
  line-height: 1.7;
  color: #1e293b;
}

.t-line-time {
  flex-shrink: 0;
  font-size: 11px;
  color: #94a3b8;
  font-variant-numeric: tabular-nums;
  min-width: 44px;
}

.t-line-text {
  word-break: break-word;

  :deep(.tp-mark) {
    background: #fef08a;
    color: #0f172a;
    padding: 0 2px;
    border-radius: 3px;
  }
}
</style>
