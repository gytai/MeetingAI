<script setup lang="ts">
/**
 * 会议系列复盘：展示同系列上期未完成待办（GET /meeting/series/pending）。
 */
import { onMounted, ref, watch } from 'vue'

import type { ActionItem } from '@shared/types'

const props = defineProps<{ seriesKey: string; meetingId?: number | null }>()

const pending = ref<ActionItem[]>([])
const loading = ref(false)
const error = ref('')

async function load(): Promise<void> {
  const key = props.seriesKey?.trim()
  if (!key) {
    pending.value = []
    return
  }
  loading.value = true
  error.value = ''
  try {
    // 排除当前会议，避免把本场待办当成「上期」
    const res = await window.desktop.seriesPending(key, props.meetingId ?? null)
    if (!res.ok) {
      error.value = res.message
      pending.value = []
      return
    }
    pending.value = res.data?.data ?? []
  } finally {
    loading.value = false
  }
}

watch(() => props.seriesKey, load)
onMounted(load)
</script>

<template>
  <section v-if="seriesKey?.trim()" class="glass-card section-card" style="margin-bottom: 18px">
    <div class="section-head">
      <div>
        <h3>上期未完成待办</h3>
        <p>系列：{{ seriesKey }} · 下次新建同系列会议时会自动带出</p>
      </div>
      <span class="tag" :class="pending.length ? 'tag-warn' : 'tag-ready'">{{ pending.length }} 项</span>
    </div>

    <div v-if="loading" class="empty-card"><p>正在查询同系列待办…</p></div>
    <p v-else-if="error" class="form-error">{{ error }}</p>
    <div v-else-if="!pending.length" class="settings-subnote">该系列暂无未完成待办。</div>
    <div v-else class="action-list">
      <div v-for="item in pending" :key="item.actionId" class="action-item">
        <div>
          <strong>{{ item.taskTitle }}</strong>
          <div class="action-meta">
            <span v-if="item.assigneeName">负责人：{{ item.assigneeName }}</span>
            <span v-if="item.dueDate">截止：{{ item.dueDate }}</span>
            <span v-if="item.status">状态：{{ item.status }}</span>
          </div>
        </div>
      </div>
    </div>
  </section>
</template>
