<template>
  <el-dialog
    :model-value="modelValue"
    :title="dialogTitle"
    width="580px"
    append-to-body
    destroy-on-close
    @update:model-value="(val: boolean) => emit('update:modelValue', val)"
  >
    <div class="import-body">
      <el-alert
        type="info"
        show-icon
        :closable="false"
        class="import-tip"
      >
        <template #title>
          支持一次选择多个音频文件（WAV / MP3 / M4A / WEBM / OGG / FLAC / AAC），导入后自动留存原声；待语音与大模型服务正常后，可手动点击「重新转写并汇总」生成对话原文与会议纪要。
        </template>
      </el-alert>

      <el-form
        v-if="isCreateMode"
        label-width="88px"
        class="import-form"
      >
        <el-form-item label="会议主题">
          <el-input
            v-model="meetingTitle"
            placeholder="留空则默认使用第一个录音文件名"
            maxlength="128"
            show-word-limit
            clearable
          />
        </el-form-item>
        <el-form-item label="会议说明">
          <el-input
            v-model="meetingDescription"
            type="textarea"
            :rows="2"
            placeholder="可选：补充会议背景或录音说明"
            maxlength="500"
          />
        </el-form-item>
      </el-form>

      <div
        class="drop-zone"
        :class="{ 'is-dragover': isDragOver }"
        @click="triggerFilePicker"
        @dragover.prevent="isDragOver = true"
        @dragleave.prevent="isDragOver = false"
        @drop.prevent="handleDrop"
      >
        <input
          ref="fileInputRef"
          type="file"
          multiple
          :accept="ACCEPT_ATTR"
          class="hidden-file-input"
          @change="handleFileInputChange"
        />
        <div class="drop-icon">🎙️</div>
        <div class="drop-title">点击选择或将录音文件拖到此处</div>
        <div class="drop-sub">支持多段音频连续导入，单个文件最大 500MB</div>
      </div>

      <div
        v-if="selectedFiles.length > 0"
        class="file-list"
      >
        <div class="file-list-head">
          <span>已选择 {{ selectedFiles.length }} 个录音文件（共 {{ formatBytes(totalBytes) }}）</span>
          <el-button
            link
            type="danger"
            size="small"
            @click="selectedFiles = []"
          >
            清空列表
          </el-button>
        </div>

        <div
          v-for="(file, idx) in selectedFiles"
          :key="`${file.name}-${file.size}-${idx}`"
          class="file-row"
        >
          <div class="file-meta">
            <span class="file-index">#{{ idx + 1 }}</span>
            <span
              class="file-name"
              :title="file.name"
            >
              {{ file.name }}
            </span>
            <span class="file-size">{{ formatBytes(file.size) }}</span>
          </div>
          <el-button
            link
            type="danger"
            size="small"
            @click="removeFile(idx)"
          >
            移除
          </el-button>
        </div>
      </div>
    </div>

    <template #footer>
      <el-button
        :disabled="uploading"
        @click="closeDialog"
      >
        取消
      </el-button>
      <el-button
        type="primary"
        :loading="uploading"
        :disabled="selectedFiles.length === 0"
        @click="handleSubmit"
      >
        {{ uploading ? '正在上传保存...' : isCreateMode ? '导入并创建会议' : '确认追加导入' }}
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, ref, useTemplateRef, watch } from 'vue'
import modal from '@/plugins/modal'
import {
  importRecordingsAsMeeting,
  uploadMeetingRecordings,
  type ImportRecordingsResult,
  type MeetingRecordingItem,
} from '@/api/meeting'

const ACCEPT_ATTR = '.wav,.mp3,.m4a,.webm,.ogg,.flac,.aac,.mp4,.amr,.opus,.wma,audio/*'
const ALLOWED_EXTS = new Set([
  '.wav',
  '.mp3',
  '.m4a',
  '.webm',
  '.ogg',
  '.flac',
  '.aac',
  '.mp4',
  '.amr',
  '.opus',
  '.wma',
])

const props = defineProps<{
  modelValue: boolean
  meetingId?: number | null
  meetingName?: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void
  (e: 'imported', payload: { meetingId: number; recordings: MeetingRecordingItem[]; created?: ImportRecordingsResult }): void
}>()

const fileInputRef = useTemplateRef<HTMLInputElement>('fileInputRef')
const meetingTitle = ref('')
const meetingDescription = ref('')
const selectedFiles = ref<File[]>([])
const isDragOver = ref(false)
const uploading = ref(false)

const isCreateMode = computed(() => !props.meetingId)
const dialogTitle = computed(() =>
  isCreateMode.value
    ? '离线导入录音并创建会议'
    : `追加离线录音 — ${props.meetingName || `会议 #${props.meetingId}`}`
)
const totalBytes = computed(() => selectedFiles.value.reduce((acc, f) => acc + f.size, 0))

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      meetingTitle.value = ''
      meetingDescription.value = ''
      selectedFiles.value = []
      isDragOver.value = false
    }
  }
)

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

function triggerFilePicker() {
  fileInputRef.value?.click()
}

function appendFiles(fileList: FileList | File[]) {
  const incoming = Array.from(fileList)
  const skipped: string[] = []
  for (const file of incoming) {
    const ext = file.name.includes('.') ? file.name.slice(file.name.lastIndexOf('.')).toLowerCase() : ''
    if (!ALLOWED_EXTS.has(ext) && !file.type.startsWith('audio/')) {
      skipped.push(file.name)
      continue
    }
    const exists = selectedFiles.value.some((f) => f.name === file.name && f.size === file.size)
    if (!exists) {
      selectedFiles.value.push(file)
    }
  }
  if (skipped.length > 0) {
    modal.msgWarning(`已忽略不支持格式的文件：${skipped.join('、')}`)
  }
}

function handleFileInputChange(ev: Event) {
  const input = ev.target as HTMLInputElement
  if (input.files && input.files.length > 0) {
    appendFiles(input.files)
  }
  input.value = ''
}

function handleDrop(ev: DragEvent) {
  isDragOver.value = false
  if (ev.dataTransfer?.files && ev.dataTransfer.files.length > 0) {
    appendFiles(ev.dataTransfer.files)
  }
}

function removeFile(idx: number) {
  selectedFiles.value.splice(idx, 1)
}

function closeDialog() {
  emit('update:modelValue', false)
}

async function handleSubmit() {
  if (selectedFiles.value.length === 0) {
    modal.msgWarning('请先选择至少一个录音文件')
    return
  }
  uploading.value = true
  try {
    if (isCreateMode.value) {
      const res = await importRecordingsAsMeeting({
        files: selectedFiles.value,
        title: meetingTitle.value.trim() || undefined,
        description: meetingDescription.value.trim() || undefined,
      })
      const data = res.data
      modal.msgSuccess(`已成功导入 ${data.recordings.length} 段录音并创建会议「${data.meeting.title}」`)
      emit('imported', {
        meetingId: data.meeting.meetingId,
        recordings: data.recordings,
        created: data,
      })
      closeDialog()
    } else if (props.meetingId) {
      const res = await uploadMeetingRecordings(props.meetingId, selectedFiles.value)
      const list = res.data || []
      modal.msgSuccess(`已成功追加导入 ${list.length} 段录音`)
      emit('imported', {
        meetingId: props.meetingId,
        recordings: list,
      })
      closeDialog()
    }
  } finally {
    uploading.value = false
  }
}
</script>

<style scoped lang="scss">
.import-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.import-tip {
  border-radius: 8px;
}

.import-form {
  margin-bottom: -6px;
}

.drop-zone {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 6px;
  padding: 28px 18px;
  border: 1.5px dashed #cbd5e1;
  border-radius: 12px;
  background: #f8fafc;
  cursor: pointer;
  transition: all 0.2s ease;

  &:hover,
  &.is-dragover {
    border-color: #2563eb;
    background: #eff6ff;
  }
}

.hidden-file-input {
  display: none;
}

.drop-icon {
  font-size: 30px;
  line-height: 1;
}

.drop-title {
  font-size: 14px;
  font-weight: 600;
  color: #1e293b;
}

.drop-sub {
  font-size: 12px;
  color: #64748b;
}

.file-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 220px;
  overflow-y: auto;
  padding: 10px 12px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.file-list-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  font-weight: 600;
  color: #475569;
  padding-bottom: 4px;
  border-bottom: 1px solid #e2e8f0;
}

.file-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 6px 8px;
  border-radius: 8px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
}

.file-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  min-width: 0;
  flex: 1;
}

.file-index {
  flex-shrink: 0;
  font-size: 11px;
  font-weight: 700;
  color: #2563eb;
  background: #dbeafe;
  padding: 1px 6px;
  border-radius: 999px;
}

.file-name {
  font-size: 13px;
  color: #0f172a;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.file-size {
  flex-shrink: 0;
  font-size: 12px;
  color: #64748b;
  font-variant-numeric: tabular-nums;
}
</style>
