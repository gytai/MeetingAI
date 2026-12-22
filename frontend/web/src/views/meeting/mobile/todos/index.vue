<template>
  <div class="m-page wecom-todos">
    <div class="todos-head">
      <div>
        <h1 class="m-page-title">我的待办</h1>
        <p class="m-page-sub">企微卡片点击与这里的状态实时同步，完成后自动销项</p>
      </div>
      <el-button
        circle
        :icon="Refresh"
        :loading="loading"
        aria-label="刷新待办"
        @click="loadTodos"
      />
    </div>

    <div class="todo-tabs">
      <button
        type="button"
        class="todo-tab"
        :class="{ 'is-active': activeTab === 'pending' }"
        @click="activeTab = 'pending'"
      >
        未完成
        <span class="todo-tab-count">{{ pendingActions.length }}</span>
      </button>
      <button
        type="button"
        class="todo-tab"
        :class="{ 'is-active': activeTab === 'done' }"
        @click="activeTab = 'done'"
      >
        已完成
        <span class="todo-tab-count">{{ doneActions.length }}</span>
      </button>
    </div>

    <div
      v-if="loading && allActions.length === 0"
      class="m-card m-empty"
    >
      正在加载待办...
    </div>
    <div
      v-else-if="visibleActions.length === 0"
      class="m-card m-empty"
    >
      {{ activeTab === 'pending' ? '太棒了，当前没有未完成待办' : '还没有已完成的待办' }}
    </div>
    <div
      v-else
      class="todo-list"
    >
      <div
        v-for="item in visibleActions"
        :key="item.actionId"
        class="todo-item m-card"
        :class="{ 'is-done': item.status === '2' }"
      >
        <div class="todo-item-top">
          <div class="todo-title">
            {{ item.taskTitle }}
          </div>
          <span
            class="m-tag"
            :class="statusMeta(item.status).cls"
          >
            {{ statusMeta(item.status).label }}
          </span>
        </div>

        <div class="todo-from">
          所属会议：{{ item.meetingTitle || `会议 #${item.meetingId}` }}
        </div>

        <div class="todo-meta">
          <span>负责人：{{ item.assigneeName || '待指派' }}</span>
          <span
            v-if="item.dueDate"
            :class="{ 'is-overdue': isTodoOverdue(item.dueDate, item.status) }"
          >
            截止：{{ item.dueDate }}
          </span>
          <span
            v-if="isTodoOverdue(item.dueDate, item.status)"
            class="m-tag is-danger"
          >
            已逾期
          </span>
        </div>

        <div class="todo-ops">
          <template v-if="item.status !== '2'">
            <el-button
              v-if="item.status === '0'"
              type="primary"
              plain
              round
              size="small"
              :loading="updatingActionId === item.actionId"
              @click="handleStatusChange(item, '1')"
            >
              开始处理
            </el-button>
            <el-button
              type="success"
              round
              size="small"
              :loading="updatingActionId === item.actionId"
              @click="handleStatusChange(item, '2')"
            >
              标记完成
            </el-button>
          </template>
          <el-button
            v-else
            plain
            round
            size="small"
            :loading="updatingActionId === item.actionId"
            @click="handleStatusChange(item, '0')"
          >
            重新打开
          </el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import {
  listMeetingActions,
  updateMeetingAction,
  type ActionItem,
  type ActionStatus,
} from '@/api/meeting'
import { isTodoOverdue } from '@/utils/wecomMobile'

const loading = ref(false)
const activeTab = ref<'pending' | 'done'>('pending')
const allActions = ref<ActionItem[]>([])
const updatingActionId = ref<number | null>(null)

const pendingActions = computed(() =>
  allActions.value.filter((item) => item.status === '0' || item.status === '1')
)
const doneActions = computed(() =>
  allActions.value.filter((item) => item.status === '2')
)
const visibleActions = computed(() =>
  activeTab.value === 'pending' ? pendingActions.value : doneActions.value
)

function statusMeta(status: ActionStatus | string): { label: string; cls: string } {
  if (status === '1') return { label: '进行中', cls: 'is-warning' }
  if (status === '2') return { label: '已完成', cls: 'is-success' }
  if (status === '3') return { label: '已取消', cls: 'is-muted' }
  return { label: '待处理', cls: 'is-muted' }
}

async function loadTodos() {
  loading.value = true
  try {
    const res = await listMeetingActions({ pageNum: 1, pageSize: 100, scope: 'mine' })
    const rows = Array.isArray(res.rows) ? res.rows : []
    allActions.value = rows
    if (
      activeTab.value === 'pending' &&
      pendingActions.value.length === 0 &&
      doneActions.value.length > 0
    ) {
      activeTab.value = 'done'
    }
  } finally {
    loading.value = false
  }
}

async function handleStatusChange(item: ActionItem, nextStatus: ActionStatus) {
  if (updatingActionId.value !== null) return
  updatingActionId.value = item.actionId
  try {
    await updateMeetingAction({
      actionId: item.actionId,
      meetingId: item.meetingId,
      minutesId: item.minutesId ?? null,
      taskTitle: item.taskTitle,
      taskDetail: item.taskDetail ?? '',
      assigneeName: item.assigneeName ?? '',
      priority: item.priority,
      dueDate: item.dueDate ?? null,
      status: nextStatus,
    })
    item.status = nextStatus
    ElMessage.success(
      nextStatus === '2'
        ? '已完成并销项'
        : nextStatus === '1'
          ? '已开始处理'
          : '已重新打开待办'
    )
  } finally {
    updatingActionId.value = null
  }
}

onMounted(() => {
  void loadTodos()
})
</script>

<style scoped>
.wecom-todos {
  padding-top: 20px;
}

.todos-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 0 2px;
}

.todos-head > div:first-child {
  flex: 1;
  min-width: 0;
}

.todos-head .el-button {
  flex-shrink: 0;
}

.todo-tabs {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px;
  padding: 4px;
  border-radius: 14px;
  background: #e8eef9;
}

.todo-tab {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  height: 44px;
  min-height: 44px;
  border: none;
  border-radius: 11px;
  background: transparent;
  font-size: 13px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
  transition: background-color 0.16s ease, color 0.16s ease;
  -webkit-tap-highlight-color: transparent;

  &.is-active {
    background: #ffffff;
    color: #2563eb;
    box-shadow: 0 6px 14px -10px rgba(15, 23, 42, 0.5);
  }

  &:active {
    opacity: 0.8;
  }
}

.todo-tab-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: rgba(148, 163, 184, 0.2);
  font-size: 10px;
  font-weight: 700;
}

.todo-tab.is-active .todo-tab-count {
  background: #dbeafe;
  color: #1d4ed8;
}

.todo-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.todo-item {
  display: flex;
  flex-direction: column;
  gap: 8px;

  &.is-done {
    background: #fbfcfe;
  }
}

.todo-item-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.todo-title {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  font-weight: 700;
  line-height: 1.45;
  color: #0f172a;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.todo-item-top .m-tag {
  flex-shrink: 0;
}

.todo-from {
  font-size: 12px;
  color: #475569;
  line-height: 1.5;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.todo-meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 12px;
  font-size: 11px;
  color: #64748b;

  .is-overdue {
    color: #dc2626;
    font-weight: 600;
  }
}

.todo-ops {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  padding-top: 2px;

  :deep(.el-button) {
    min-height: 44px;
    margin-left: 0;
    padding: 0 18px;
  }
}
</style>
