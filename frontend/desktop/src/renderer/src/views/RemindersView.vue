<script setup lang="ts">
/**
 * 待办提醒：汇总会议行动项，逾期项发送系统通知（服务端数据为准，本地调度兜底）。
 */
import { computed, onMounted, ref } from 'vue'

import { dayOf } from '@shared/reminders'
import type { ActionItem } from '@shared/types'

const actions = ref<ActionItem[]>([])
const loading = ref(false)
const error = ref('')
const scheduler = ref<{
  running: boolean
  lastCheckAt: string | null
  lastError: string
  syncedAt: string
  cachedActions: number
  cachedMeetings: number
} | null>(null)
const checking = ref(false)

// 与主进程调度同一口径：按本地时区取日期
const today = dayOf(Date.now())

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
    // 分页拉全量（上限 10 页），避免只取第一页漏掉逾期项
    const rows: ActionItem[] = []
    for (let page = 1; page <= 10; page += 1) {
      const result = await window.desktop.listActions({ pageNum: page, pageSize: 100 })
      if (!result.ok) {
        error.value = result.message
        return
      }
      rows.push(...result.data.rows)
      if (rows.length >= result.data.total || result.data.rows.length < 100) break
    }
    actions.value = rows
    scheduler.value = await window.desktop.reminderStatus()
  } finally {
    loading.value = false
  }
}

async function runCheck(): Promise<void> {
  checking.value = true
  try {
    await window.desktop.runReminders()
    scheduler.value = await window.desktop.reminderStatus()
    await load()
  } finally {
    checking.value = false
  }
}

async function toggle(action: ActionItem): Promise<void> {
  const nextStatus = action.status === '2' ? '0' : '2'
  const result = await window.desktop.updateAction({ actionId: action.actionId, status: nextStatus })
  if (!result.ok) {
    error.value = result.kind === 'forbidden' ? '权限不足：当前账号没有待办编辑权限' : result.message
  }
  // 成功或失败都重新拉取，保证勾选状态与服务端一致（失败即回滚）
  await load()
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
        <el-button :loading="checking" @click="runCheck">立即检查提醒</el-button>
      </div>
    </div>

    <div class="settings-subnote" style="margin-bottom: 14px">
      提醒由主进程调度：会前 10 分钟与待办逾期以服务端数据为准，断网时用最近一次同步的本地缓存兜底；
      本页只展示服务端口径的行动项，不另建手动提醒清单。
      <span v-if="scheduler">
        最近同步 {{ scheduler.syncedAt || '未同步' }}，最近检查 {{ scheduler.lastCheckAt || '未执行' }}，
        缓存待办 {{ scheduler.cachedActions }} 条、会议 {{ scheduler.cachedMeetings }} 场。
      </span>
      <span v-if="scheduler?.lastError">最近错误：{{ scheduler.lastError }}</span>
    </div>

    <p v-if="error" class="form-error">{{ error }}</p>
    <div v-if="loading" class="empty-card"><p>正在加载…</p></div>

    <template v-else>
      <section class="glass-card section-card" style="margin-bottom: 18px">
        <div class="section-head">
          <div>
            <h3>已逾期</h3>
            <p>共 {{ overdue.length }} 项 · 由主进程调度器每 60 秒检查并发送系统通知（同一条同一天只提醒一次）</p>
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
