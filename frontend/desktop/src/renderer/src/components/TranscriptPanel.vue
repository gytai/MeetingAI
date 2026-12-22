<script setup lang="ts">
/**
 * 实时原文面板：按发言人展示逐字稿，支持重命名发言人并持久化。
 *
 * 复用后端 PATCH /meeting/{meetingId}/transcripts/speaker；重命名后前端同步刷新。
 */
import { computed, onMounted, ref, watch } from 'vue'

import type { TranscriptItem } from '@shared/types'

const props = defineProps<{ meetingId: number }>()

const transcripts = ref<TranscriptItem[]>([])
const loading = ref(false)
const error = ref('')
const renaming = ref<string | null>(null)
const newName = ref('')
const saving = ref(false)

const speakers = computed(() => Array.from(new Set(transcripts.value.map((item) => item.speakerLabel))))

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const res = await window.desktop.listTranscripts(props.meetingId)
    if (!res.ok) {
      error.value = res.message
      transcripts.value = []
      return
    }
    transcripts.value = res.data?.data ?? []
  } finally {
    loading.value = false
  }
}

function startRename(speaker: string): void {
  renaming.value = speaker
  newName.value = speaker
  error.value = ''
}

async function confirmRename(): Promise<void> {
  if (!renaming.value || !newName.value.trim()) return
  saving.value = true
  try {
    const res = await window.desktop.renameSpeaker(props.meetingId, {
      oldSpeaker: renaming.value,
      newSpeaker: newName.value.trim(),
    })
    if (!res.ok) {
      error.value = res.message
      return
    }
    renaming.value = null
    newName.value = ''
    await load()
  } finally {
    saving.value = false
  }
}

function formatMs(ms: number): string {
  const total = Math.max(0, Math.floor(ms / 1000))
  const hh = String(Math.floor(total / 3600)).padStart(2, '0')
  const mm = String(Math.floor((total % 3600) / 60)).padStart(2, '0')
  const ss = String(total % 60).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}

watch(() => props.meetingId, load)
onMounted(load)
</script>

<template>
  <section>
    <div v-if="loading" class="empty-card"><p>正在加载原文…</p></div>
    <div v-else-if="!transcripts.length" class="glass-card empty-card">
      <h3>还没有原文</h3>
      <p>录音开始并转写后，原文会持续更新。</p>
    </div>

    <template v-else>
      <div class="glass-card summary-card">
        <div class="section-head">
          <div>
            <h3>实时原文</h3>
            <p>按发言人整理；重命名会持久化到服务端并同步刷新</p>
          </div>
          <span class="tag tag-ready">{{ speakers.length }} 位发言人</span>
        </div>

        <div v-if="renaming" class="field">
          <label>重命名「{{ renaming }}」</label>
          <div style="display: flex; gap: 8px">
            <el-input v-model="newName" placeholder="新的发言人名称" />
            <el-button type="primary" :loading="saving" @click="confirmRename">保存</el-button>
            <el-button :disabled="saving" @click="renaming = null">取消</el-button>
          </div>
        </div>

        <p v-if="error" class="form-error">{{ error }}</p>

        <div v-for="item in transcripts" :key="item.transcriptId" class="transcript-line">
          <span class="transcript-time">{{ formatMs(item.startMs) }}</span>
          <span class="transcript-speaker">
            {{ item.speakerLabel }}
            <el-button link type="primary" size="small" @click="startRename(item.speakerLabel)">重命名</el-button>
          </span>
          <span class="transcript-copy">{{ item.content }}</span>
        </div>
      </div>
    </template>
  </section>
</template>
