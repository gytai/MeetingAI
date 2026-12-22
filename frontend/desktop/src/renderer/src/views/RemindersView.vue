<script setup lang="ts">
/**
 * 待办提醒：汇总会议行动项，逾期项发送系统通知（服务端数据为准，本地调度兜底）。
 */
import { computed, onMounted, ref } from 'vue'

import type { ActionItem } from '@shared/types'

const actions = ref<ActionItem[]>([])
const loading = ref(false)
const error = ref('')
const notified = new Set<number>()

const today = new Date().toISOString().slice(0, 10)

const overdue = computed(() =>
  actions.value.filter((item) => item.status !== '2' && item.status !== '3' && item.dueDate && item.dueDate < today),
)

const soon = computed(() =>
  actions.value.filter((item) => item.status !== '2' && item.status !== '3' && item.dueDate && item.dueDate >= today),
)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const result = await window.desktop.listActions({ pageNum: 1, pageSize: 100 })
    if (!result.ok) {
      error.value = result.message
      return
    }
    actions.value = result.data.rows
    // 逾期提醒：每个待办只通知一次
    for (const item of overdue.value) {
      if (notified.has(item.actionId)) continue
      notified.add(item.actionId)
      await window.desktop.notify('todo-overdue', `${item.taskTitle}${item.dueDate ? `（截止 ${item.dueDate}）` : ''}`)
    }
  } finally {
    loading.value = false
  }
}

async function toggle(action: ActionItem): Promise<void> {
  const nextStatus = action.status === '2' ? '0' : '2'
  const result = await window.desktop.updateAction({ actionId: action.actionId, status: nextStatus })
  if (result.ok) await load()
  else error.value = result.message
}

onMounted(load)
</script>

<template>
  <section class="page">
    <div class="page-heading">
      <div>
        <h1>待办提醒</h1>
        <p>会议纪要里的行动项都会汇总在这里，按截止日期提醒。服务端数据为准，本地调度兜底。</p>
      </div>
      <div class="heading-actions">
        <el-button @click="load">刷新</el-button>
      </div>
    </div>

    <p v-if="error" class="form-error">{{ error }}</p>
    <div v-if="loading" class="empty-card"><p>正在加载…</p></div>

    <template v-else>
      <section class="glass-card section-card" style="margin-bottom: 18px">
        <div class="section-head">
          <div>
            <h3>已逾期</h3>
            <p>共 {{ overdue.length }} 项 · 首次进入本页时发送系统通知</p>
          </div>
          <span v-if="overdue.length" class="tag tag-warn">需要关注</span>
        </div>
        <div v-if="overdue.length" class="action-list">
          <label v-for="item in overdue" :key="item.actionId" class="action-item">
            <input type="checkbox" :checked="item.status === '2'" @change="toggle(item)" />
            <div>
              <strong>{{ item.taskTitle }}</strong>
              <div class="action-meta">
                <span v-if="item.meetingTitle">{{ item.meetingTitle }}</span>
                <span v-if="item.assigneeName">负责人：{{ item.assigneeName }}</span>
                <span style="color: #b91c1c; font-weight: 700">截止：{{ item.dueDate }}</span>
              </div>
            </div>
          </label>
        </div>
        <div v-else class="empty-card"><h3>没有逾期事项</h3></div>
      </section>

      <section class="glass-card section-card">
        <div class="section-head">
          <div>
            <h3>待跟进</h3>
            <p>共 {{ soon.length }} 项</p>
          </div>
        </div>
        <div v-if="soon.length" class="action-list">
          <label v-for="item in soon" :key="item.actionId" class="action-item">
            <input type="checkbox" :checked="item.status === '2'" @change="toggle(item)" />
            <div>
              <strong>{{ item.taskTitle }}</strong>
              <div class="action-meta">
                <span v-if="item.meetingTitle">{{ item.meetingTitle }}</span>
                <span v-if="item.assigneeName">负责人：{{ item.assigneeName }}</span>
                <span v-if="item.dueDate">截止：{{ item.dueDate }}</span>
              </div>
            </div>
          </label>
        </div>
        <div v-else class="empty-card">
          <h3>已完成的事项会在这里</h3>
          <p>完成行动项后，它会自动归档，方便你回顾每场会议的执行情况。</p>
        </div>
      </section>
    </template>
  </section>
</template>
