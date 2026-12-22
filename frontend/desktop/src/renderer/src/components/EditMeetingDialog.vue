<script setup lang="ts">
/**
 * 会议编辑入口：修改主题、系列与计划开始时间（复用后端 PUT /meeting）。
 */
import { ref } from 'vue'

const props = defineProps<{ meetingId: number; title: string; seriesKey: string; plannedStartTime: string | null }>()
const emit = defineEmits<{ (event: 'close'): void; (event: 'saved'): void }>()

const title = ref(props.title)
const seriesKey = ref(props.seriesKey)
const plannedStartTime = ref(toLocalInput(props.plannedStartTime))
const saving = ref(false)
const error = ref('')

function toLocalInput(value: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  const pad = (item: number) => String(item).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`
}

async function save(): Promise<void> {
  error.value = ''
  if (!title.value.trim()) {
    error.value = '会议主题不能为空'
    return
  }
  saving.value = true
  try {
    const result = await window.desktop.updateMeeting({
      meetingId: props.meetingId,
      title: title.value.trim(),
      seriesKey: seriesKey.value.trim(),
      plannedStartTime: plannedStartTime.value ? new Date(plannedStartTime.value).toISOString() : null,
    })
    if (!result.ok) {
      error.value = result.kind === 'forbidden' ? '权限不足：当前账号没有会议编辑权限' : result.message
      return
    }
    emit('saved')
    emit('close')
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="emit('close')">
    <div class="modal">
      <div class="modal-head">
        <div>
          <h3>编辑会议</h3>
          <p>计划开始时间用于会前 10 分钟提醒。</p>
        </div>
      </div>

      <div class="field">
        <label for="edit-title">会议主题</label>
        <el-input id="edit-title" v-model="title" />
      </div>
      <div class="field">
        <label for="edit-series">会议系列</label>
        <el-input id="edit-series" v-model="seriesKey" />
      </div>
      <div class="field">
        <label for="edit-planned">计划开始时间</label>
        <div style="display: flex; gap: 8px; align-items: center">
          <input
            id="edit-planned"
            v-model="plannedStartTime"
            class="el-input__inner"
            type="datetime-local"
            style="flex: 1; height: 32px"
          />
          <el-button size="small" :disabled="!plannedStartTime" @click="plannedStartTime = ''">清空</el-button>
        </div>
      </div>

      <p v-if="error" class="form-error">{{ error }}</p>

      <div class="modal-footer">
        <el-button @click="emit('close')">取消</el-button>
        <el-button type="primary" :loading="saving" @click="save">保存</el-button>
      </div>
    </div>
  </div>
</template>
