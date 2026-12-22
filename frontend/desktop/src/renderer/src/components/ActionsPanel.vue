<script setup lang="ts">
/**
 * 行动项面板：勾选与状态修改回写站内 mt_action_item.status。
 *
 * 重复提交同一状态是幂等的；状态口径与待办提醒页一致（0 待处理 / 1 进行中 / 2 已完成 / 3 已取消）。
 */
import { onMounted, ref, watch } from 'vue'

import type { ActionItem } from '@shared/types'

const props = defineProps<{ meetingId: number }>()

const actions = ref<ActionItem[]>([])
const loading = ref(false)
const error = ref('')
const savingId = ref<number | null>(null)

const STATUS_OPTIONS = [
  { value: '0', label: '待处理' },
  { value: '1', label: '进行中' },
  { value: '2', label: '已完成' },
  { value: '3', label: '已取消' },
]

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const rows: ActionItem[] = []
    for (let page = 1; page <= 10; page += 1) {
      const res = await window.desktop.listActions({ meetingId: props.meetingId, pageNum: page, pageSize: 50 })
      if (!res.ok) {
        error.value = res.message
        actions.value = []
        return
      }
      rows.push(...res.data.rows)
      if (rows.length >= res.data.total || res.data.rows.length < 50) break
    }
    actions.value = rows
  } finally {
    loading.value = false
  }
}

async function changeStatus(action: ActionItem, status: string): Promise<void> {
  if (action.status === status) return // 幂等：状态未变不重复提交
  savingId.value = action.actionId
  error.value = ''
  try {
    const res = await window.desktop.updateAction({ actionId: action.actionId, status })
    if (!res.ok) {
      error.value = res.kind === 'forbidden' ? '权限不足：当前账号没有待办编辑权限' : res.message
    }
    // 成功或失败都重新拉取，失败即回滚到服务端状态
    await load()
  } finally {
    savingId.value = null
  }
}

watch(() => props.meetingId, load)
onMounted(load)
</script>

<template>
  <section>
    <div v-if="loading" class="empty-card"><p>正在加载行动项…</p></div>
    <div v-else-if="!actions.length" class="glass-card empty-card">
      <h3>还没有行动项</h3>
      <p>纪要生成后会自动拆解待办。</p>
    </div>

    <div v-else class="action-list">
      <div v-for="action in actions" :key="action.actionId" class="action-item">
        <input
          type="checkbox"
          :checked="action.status === '2'"
          :disabled="savingId === action.actionId"
          @change="changeStatus(action, action.status === '2' ? '0' : '2')"
        />
        <div style="flex: 1">
          <strong :style="action.status === '2' ? 'text-decoration: line-through; color: var(--muted)' : ''">
            {{ action.taskTitle }}
          </strong>
          <div class="action-meta">
            <span v-if="action.assigneeName">负责人：{{ action.assigneeName }}</span>
            <span v-if="action.dueDate">截止：{{ action.dueDate }}</span>
          </div>
        </div>
        <select
          class="el-input__inner"
          style="width: 110px; height: 28px"
          :value="action.status ?? '0'"
          :disabled="savingId === action.actionId"
          @change="changeStatus(action, ($event.target as HTMLSelectElement).value)"
        >
          <option v-for="option in STATUS_OPTIONS" :key="option.value" :value="option.value">
            {{ option.label }}
          </option>
        </select>
      </div>
      <p v-if="error" class="form-error">{{ error }}</p>
      <div class="settings-subnote">状态回写站内 mt_action_item，与待办提醒页同一口径；飞书任务状态由服务端对账。</div>
    </div>
  </section>
</template>
