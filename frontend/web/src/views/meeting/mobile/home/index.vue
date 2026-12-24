<template>
  <div class="m-page wecom-home">
    <div class="home-hero">
      <div>
        <div class="home-greeting">你好，{{ displayName }}</div>
        <div class="home-sub">小美会议助手 · 会前预定 / 会中面聊 / 会后精准分发</div>
      </div>
      <el-button
        circle
        :icon="Refresh"
        :loading="loading"
        aria-label="刷新"
        @click="loadHome"
      />
    </div>

    <div class="m-card quick-chat-card">
      <div class="quick-chat-head">
        <div>
          <div class="quick-chat-title">临时面聊，直接开说</div>
          <div class="m-muted">自动创建会议并进入极简录音室，实时字幕 + 声纹认人 + 会后纪要</div>
        </div>
      </div>
      <el-button
        type="primary"
        size="large"
        round
        icon="Microphone"
        class="m-primary-full quick-chat-btn"
        :loading="startingQuick"
        @click="handleQuickStart"
      >
        一键发起面聊
      </el-button>
      <div class="home-quick-grid">
        <button
          type="button"
          class="home-quick-btn"
          @click="goBook"
        >
          <el-icon :size="20">
            <Calendar />
          </el-icon>
          <span class="quick-btn-title">预定会议</span>
          <span class="quick-btn-sub">选人 · 同步企微日程</span>
        </button>
        <button
          type="button"
          class="home-quick-btn"
          @click="goTodos"
        >
          <el-icon :size="20">
            <List />
          </el-icon>
          <span class="quick-btn-title">
            我的待办
            <span
              v-if="unfinishedCount > 0"
              class="quick-badge"
            >
              {{ unfinishedCount }}
            </span>
          </span>
          <span class="quick-btn-sub">{{ unfinishedCount > 0 ? '还有未完成待办' : '当前没有待办' }}</span>
        </button>
      </div>
    </div>

    <div class="m-card">
      <div class="m-card-title">
        <span>近期会议</span>
        <span class="m-muted">共 {{ meetings.length }} 场</span>
      </div>
      <div
        v-if="loading && meetings.length === 0"
        class="m-empty"
      >
        正在加载会议...
      </div>
      <div
        v-else-if="meetings.length === 0"
        class="m-empty"
      >
        还没有会议，点上方「一键发起面聊」或去预定会议吧
      </div>
      <div
        v-else
        class="meeting-list"
      >
        <div
          v-for="item in meetings"
          :key="item.meetingId"
          class="meeting-item"
          role="button"
          tabindex="0"
          @click="handleMeetingClick(item)"
          @keyup.enter="handleMeetingClick(item)"
        >
          <div class="meeting-item-top">
            <div class="meeting-item-title">
              {{ item.title }}
            </div>
            <span
              class="m-tag"
              :class="statusMeta(item.status).cls"
            >
              {{ statusMeta(item.status).label }}
            </span>
          </div>
          <div class="meeting-item-meta">
            <span>
              <el-icon><Clock /></el-icon>
              {{ formatMeetingTime(item.plannedStartTime || item.startTime || item.createTime) }}
            </span>
            <span v-if="item.location">
              <el-icon><Location /></el-icon>
              {{ item.location }}
            </span>
          </div>
          <!-- 创建人：姓名与账号同时可见，姓名缺失回退 — -->
          <div class="meeting-item-creator">
            <span class="creator-label">创建人</span>
            <span class="creator-name">{{ item.creatorName || '—' }}</span>
            <span
              v-if="item.createBy"
              class="creator-account"
            >{{ item.createBy }}</span>
          </div>
          <div class="meeting-item-foot">
            <span
              v-if="item.wecomScheduleId"
              class="m-tag is-success"
            >
              已同步企微日程
            </span>
            <span
              v-else-if="item.plannedStartTime"
              class="m-tag is-muted"
            >
              计划会议
            </span>
            <span
              v-else
              class="m-tag is-muted"
            >
              即时会议
            </span>
            <span class="meeting-enter">{{ enterLabel(item) }} →</span>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Calendar, Clock, List, Location, Refresh } from '@element-plus/icons-vue'
import {
  addMeeting,
  getMeetingMinutes,
  listMeetingActions,
  listMeetings,
  startMeeting,
  type MeetingItem,
  type MeetingMinutesDetail,
  type MeetingMinutesItem,
  type MeetingStatus,
} from '@/api/meeting'
import useUserStore from '@/store/modules/user'

const router = useRouter()
const userStore = useUserStore()

const loading = ref(false)
const startingQuick = ref(false)
const meetings = ref<MeetingItem[]>([])
const unfinishedCount = ref(0)

const displayName = computed(() => userStore.nickName || userStore.name || '同事')
const isAdmin = computed(
  () => userStore.roles.includes('admin') || userStore.permissions.includes('*:*:*')
)

function canManageMeetingItem(item: MeetingItem): boolean {
  if (isAdmin.value) return true
  const currentName = (userStore.name || '').trim()
  if (currentName && (item.createBy || '').trim() === currentName) return true
  if (userStore.id !== '' && item.hostUserId != null && Number(item.hostUserId) === Number(userStore.id)) {
    return true
  }
  return false
}

function extractRows<T>(res: { rows?: T[] } | null | undefined): T[] {
  return Array.isArray(res?.rows) ? res.rows : []
}

function formatMeetingTime(value?: string | null): string {
  if (!value) return '时间待定'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const month = date.getMonth() + 1
  const day = date.getDate()
  const hour = String(date.getHours()).padStart(2, '0')
  const minute = String(date.getMinutes()).padStart(2, '0')
  return `${month}月${day}日 ${hour}:${minute}`
}

function statusMeta(status: MeetingStatus | string): { label: string; cls: string } {
  if (status === '1') return { label: '进行中', cls: 'is-success' }
  if (status === '2') return { label: '已结束', cls: 'is-warning' }
  if (status === '3') return { label: '纪要已生成', cls: 'is-success' }
  return { label: '未开始', cls: 'is-muted' }
}

function enterLabel(item: MeetingItem): string {
  if (item.status === '1') return '进入录音室'
  if (item.status === '0') return canManageMeetingItem(item) ? '开始会议' : '进入会议室'
  return '查看纪要'
}

async function loadHome() {
  loading.value = true
  try {
    const [meetingRes, actionRes] = await Promise.all([
      listMeetings({ pageNum: 1, pageSize: 30, scope: 'mine' }).catch(() => null),
      listMeetingActions({ pageNum: 1, pageSize: 100, scope: 'mine' }).catch(() => null),
    ])
    meetings.value = extractRows(meetingRes)
    const actions = extractRows(actionRes)
    unfinishedCount.value = actions.filter(
      (item) => item.status === '0' || item.status === '1'
    ).length
  } finally {
    loading.value = false
  }
}

async function handleQuickStart() {
  if (startingQuick.value) return
  startingQuick.value = true
  try {
    const now = new Date()
    const hh = String(now.getHours()).padStart(2, '0')
    const mm = String(now.getMinutes()).padStart(2, '0')
    const res = await addMeeting({
      title: `临时面聊 ${now.getMonth() + 1}/${now.getDate()} ${hh}:${mm}`,
      wakeWord: '小美同学',
      interjectMode: '1',
      severityThreshold: 8,
      cooldownSeconds: 180,
    })
    const meetingId = res.data?.meetingId
    if (!meetingId) {
      ElMessage.error('创建会议失败，请稍后重试')
      return
    }
    await startMeeting(meetingId).catch(() => null)
    await router.push(`/m/room/${meetingId}`)
  } finally {
    startingQuick.value = false
  }
}

async function findLatestMinutesId(meetingId: number): Promise<number | undefined> {
  const res = await getMeetingMinutes(meetingId).catch(() => null)
  const raw = res?.data
  if (!raw) return undefined
  if (Array.isArray(raw)) {
    return (raw as MeetingMinutesItem[])[0]?.minutesId
  }
  const detail = raw as MeetingMinutesDetail
  if (detail.latest?.minutesId) return detail.latest.minutesId
  return detail.versions?.[0]?.minutesId
}

async function handleMeetingClick(item: MeetingItem) {
  const meetingId = item.meetingId
  if (item.status === '0') {
    if (canManageMeetingItem(item)) {
      await startMeeting(meetingId).catch(() => null)
    }
    await router.push(`/m/room/${meetingId}`)
    return
  }
  if (item.status === '1') {
    await router.push(`/m/room/${meetingId}`)
    return
  }
  const minutesId = await findLatestMinutesId(meetingId)
  if (!minutesId) {
    ElMessage.warning('该会议暂未生成纪要，请重新生成或进入录音室查看')
    return
  }
  await router.push({
    path: `/m/minutes/${minutesId}`,
    query: { meetingId: String(meetingId) },
  })
}

function goBook() {
  void router.push('/m/book')
}

function goTodos() {
  void router.push('/m/todos')
}

onMounted(() => {
  void loadHome()
})
</script>

<style scoped>
.wecom-home {
  padding-top: 20px;
}

.home-hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding: 2px 2px 0;
}

.home-hero > div:first-child {
  flex: 1;
  min-width: 0;
}

.home-hero .el-button {
  flex-shrink: 0;
}

.home-greeting {
  font-size: 20px;
  font-weight: 700;
  line-height: 1.35;
  color: #0f172a;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.home-sub {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.55;
  color: #64748b;
  overflow-wrap: anywhere;
}

.quick-chat-card {
  display: flex;
  flex-direction: column;
  gap: 14px;
  background: linear-gradient(145deg, #ffffff 0%, #f5f9ff 100%);
}

.quick-chat-head {
  display: flex;
  justify-content: space-between;
  gap: 10px;
}

.quick-chat-head > div {
  min-width: 0;
}

.quick-chat-title {
  font-size: 15px;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 4px;
  line-height: 1.4;
}

.quick-chat-btn {
  height: 48px;
  min-height: 48px;
  font-size: 15px;
  font-weight: 700;
  margin-left: 0;
  box-shadow: 0 14px 24px -16px rgba(37, 99, 235, 0.85);
}

.home-quick-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px;
}

.home-quick-btn {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 5px;
  min-height: 92px;
  padding: 12px;
  border-radius: 14px;
  border: 1px solid #e2eaf6;
  background: #ffffff;
  color: #2563eb;
  cursor: pointer;
  text-align: left;
  transition: transform 0.15s ease, border-color 0.15s ease;
  -webkit-tap-highlight-color: transparent;

  &:active {
    transform: scale(0.98);
    border-color: #93c5fd;
  }
}

.quick-btn-title {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}

.quick-btn-sub {
  font-size: 11px;
  line-height: 1.45;
  color: #94a3b8;
  overflow-wrap: anywhere;
}

.quick-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  border-radius: 999px;
  background: #ef4444;
  color: #ffffff;
  font-size: 10px;
  font-weight: 700;
}

.meeting-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.meeting-item {
  padding: 13px;
  border-radius: 14px;
  border: 1px solid #e8edf7;
  background: #ffffff;
  cursor: pointer;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
  -webkit-tap-highlight-color: transparent;

  &:hover,
  &:focus-visible {
    border-color: #93c5fd;
    box-shadow: 0 8px 20px -16px rgba(37, 99, 235, 0.5);
    outline: none;
  }

  &:active {
    background: #f8fbff;
  }
}

.meeting-item-top {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.meeting-item-title {
  flex: 1;
  min-width: 0;
  font-size: 14px;
  font-weight: 700;
  line-height: 1.45;
  color: #0f172a;
  word-break: break-word;
  overflow-wrap: anywhere;
}

.meeting-item-top .m-tag {
  flex-shrink: 0;
}

.meeting-item-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px 12px;
  margin-top: 8px;
  font-size: 12px;
  color: #64748b;

  span {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    min-width: 0;
    max-width: 100%;
    overflow-wrap: anywhere;
    word-break: break-word;
  }
}

.meeting-item-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 10px;
}

/* 创建人行：姓名与账号同时可见，长文本自适应换行 */
.meeting-item-creator {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 2px 6px;
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.5;
  color: #64748b;
  min-width: 0;
}

.meeting-item-creator .creator-label {
  flex-shrink: 0;
  color: #94a3b8;
}

.meeting-item-creator .creator-name {
  font-weight: 600;
  color: #0f172a;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.meeting-item-creator .creator-account {
  color: #64748b;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.meeting-enter {
  flex-shrink: 0;
  font-size: 12px;
  font-weight: 600;
  color: #2563eb;
  white-space: nowrap;
}

@media (max-width: 340px) {
  .home-quick-grid {
    grid-template-columns: 1fr;
  }

  .home-quick-btn {
    min-height: 80px;
  }
}
</style>
