<template>
  <div class="m-page wecom-minutes">
    <div class="mobile-head-row">
      <el-button
        link
        icon="ArrowLeft"
        class="mobile-back"
        @click="goHome"
      >
        返回工作台
      </el-button>
      <span
        v-if="minutes"
        class="m-tag"
      >
        v{{ minutes.version }}
      </span>
    </div>

    <div
      v-if="loading"
      class="m-card m-empty"
    >
      正在加载会议纪要...
    </div>

    <div
      v-else-if="notFound || !minutes"
      class="m-card m-empty"
    >
      <div>未找到对应的会议纪要，可能已被删除或尚未生成。</div>
      <el-button
        type="primary"
        round
        style="margin-top: 12px"
        @click="goHome"
      >
        返回工作台
      </el-button>
    </div>

    <template v-else>
      <div class="minutes-hero">
        <h1 class="m-page-title">
          {{ meetingTitle }}
        </h1>
        <div class="minutes-hero-meta">
          <span v-if="minutes.createTime">{{ formatDateTime(minutes.createTime) }}</span>
          <span
            class="m-tag"
            :class="minutes.wecomPushStatus === '1' ? 'is-success' : minutes.wecomPushStatus === '2' ? 'is-danger' : 'is-muted'"
          >
            {{ minutes.wecomPushStatus === '1' ? '企微已分发' : minutes.wecomPushStatus === '2' ? '企微分发失败' : '企微未分发' }}
          </span>
        </div>
      </div>

      <div class="m-card">
        <div class="m-card-title">
          <span>会议纪要</span>
          <span class="m-muted">AI 结构化总结</span>
        </div>
        <article
          class="minutes-markdown"
          v-html="renderedMinutes"
        />
      </div>

      <div class="m-card">
        <div class="m-card-title">
          <span>行动项待办（{{ actions.length }}）</span>
          <span class="m-muted">可直接切换状态</span>
        </div>
        <div
          v-if="actions.length === 0"
          class="m-empty"
        >
          暂无行动项待办
        </div>
        <div
          v-else
          class="mobile-action-list"
        >
          <div
            v-for="item in actions"
            :key="item.actionId"
            class="mobile-action-item"
            :class="{ 'is-done': item.status === '2' }"
          >
            <div class="mobile-action-head">
              <span class="mobile-action-title">{{ item.taskTitle }}</span>
              <span
                class="m-tag"
                :class="priorityMeta(item.priority).cls"
              >
                {{ priorityMeta(item.priority).label }}
              </span>
            </div>
            <div class="mobile-action-meta">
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
            <el-radio-group
              class="mobile-action-status"
              :model-value="item.status"
              :disabled="updatingActionId === item.actionId"
              @change="(val: unknown) => handleActionStatusChange(item, String(val))"
            >
              <el-radio-button value="0">
                待处理
              </el-radio-button>
              <el-radio-button value="1">
                进行中
              </el-radio-button>
              <el-radio-button value="2">
                已完成
              </el-radio-button>
            </el-radio-group>
          </div>
        </div>
      </div>

      <div class="m-card">
        <div class="m-card-title">
          <span>说话人绑定</span>
          <span class="m-tag is-warning">{{ speakerLabels.length }} 个说话人</span>
        </div>
        <div class="m-muted minutes-card-tip">
          把逐字稿里的「说话人 1 / 说话人 2」一键绑定为企微同事真实姓名，让纪要与待办责任人精准对齐。
        </div>
        <el-button
          type="primary"
          plain
          round
          class="m-primary-full"
          icon="User"
          @click="openSpeakerDialog"
        >
          说话人绑定企微同事
        </el-button>
      </div>

      <div class="m-card dispatch-card">
        <div class="m-card-title">
          <span>一键分发给参会人与责任人</span>
          <span class="m-tag is-success">企微私信</span>
        </div>
        <div class="m-muted minutes-card-tip">
          参会人收到会议纪要卡片，待办责任人单独收到可原地销项的交互卡片。
        </div>
        <el-button
          type="success"
          size="large"
          round
          class="m-primary-full"
          icon="Promotion"
          :loading="dispatching"
          @click="handleDispatch"
        >
          一键分发给参会人与责任人
        </el-button>
        <div
          v-if="dispatchReceipt"
          class="mobile-receipt"
        >
          <div class="receipt-row">
            <span>已推送参会人数</span>
            <b>{{ dispatchReceipt.sentMinutesCount }} / {{ dispatchReceipt.attendeeCount }} 人</b>
          </div>
          <div class="receipt-row">
            <span>责任人待办卡片数</span>
            <b>{{ dispatchReceipt.sentActionCardCount }} 张</b>
          </div>
          <div class="receipt-row">
            <span>未认领待办数</span>
            <b :class="{ 'is-warn': dispatchReceipt.unassignedActionCount > 0 }">
              {{ dispatchReceipt.unassignedActionCount }} 条
            </b>
          </div>
          <div
            v-if="dispatchReceipt.message"
            class="receipt-note"
          >
            {{ dispatchReceipt.message }}
          </div>
        </div>
        <div
          v-else-if="minutes.wecomPushMessage"
          class="mobile-receipt is-legacy"
        >
          <div class="receipt-note">
            最近回执：{{ minutes.wecomPushMessage }}
          </div>
        </div>
      </div>
    </template>

    <!-- 说话人批量绑定弹窗 -->
    <el-dialog
      v-model="speakerDialogOpen"
      title="说话人绑定企微同事"
      width="min(92vw, 440px)"
      class="speaker-dialog"
      append-to-body
      :close-on-click-modal="false"
    >
      <div
        v-if="speakerMappings.length === 0"
        class="m-empty"
      >
        逐字稿中暂无可绑定的说话人标签
      </div>
      <div
        v-else
        class="speaker-mapping-list"
      >
        <div class="m-muted speaker-mapping-tip">
          选择企微同事会自动填入真实姓名，也可以直接手填姓名；点击「一键绑定」批量重命名逐字稿。
        </div>
        <div
          v-for="row in speakerMappings"
          :key="row.speakerLabel"
          class="speaker-mapping-row"
        >
          <div class="speaker-mapping-label">
            <span class="m-tag is-muted">{{ row.speakerLabel }}</span>
          </div>
          <el-select
            v-model="row.wecomUserid"
            filterable
            clearable
            :loading="loadingUsers"
            placeholder="选择企微同事（可选）"
            style="width: 100%"
            @change="(val: unknown) => handleSpeakerUserSelect(row, String(val || ''))"
          >
            <el-option
              v-for="user in boundUsers"
              :key="user.wecomUserid"
              :label="user.wecomName || user.wecomUserid"
              :value="user.wecomUserid"
            >
              <span>{{ user.wecomName || user.wecomUserid }}</span>
              <span class="option-id">（{{ user.wecomUserid }}）</span>
            </el-option>
          </el-select>
          <el-input
            v-model="row.displayName"
            maxlength="64"
            placeholder="真实姓名（可手填）"
          />
        </div>
      </div>
      <template #footer>
        <div class="speaker-dialog-footer">
          <el-button @click="speakerDialogOpen = false">取消</el-button>
          <el-button
            type="primary"
            :loading="savingSpeakers"
            :disabled="speakerMappings.length === 0"
            @click="submitSpeakerBindings"
          >
            一键绑定
          </el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  getMeeting,
  getMeetingMinutes,
  listMeetingActions,
  listMeetingTranscripts,
  listMeetings,
  unwrapListResponse,
  updateMeetingAction,
  type ActionItem,
  type ActionPriority,
  type ActionStatus,
  type MeetingMinutesDetail,
  type MeetingMinutesItem,
  type TranscriptItem,
} from '@/api/meeting'
import {
  bindMeetingSpeaker,
  dispatchMinutesWecom,
  listWecomUsers,
  type NormalizedWecomUser,
} from '@/api/meeting/wecom'
import {
  groupTranscriptSpeakers,
  isTodoOverdue,
  normalizeDispatchReceipt,
  renderSimpleMarkdown,
  type NormalizedDispatchReceipt,
} from '@/utils/wecomMobile'

interface SpeakerMapping {
  speakerLabel: string
  displayName: string
  wecomUserid: string
}

const route = useRoute()
const router = useRouter()

const loading = ref(false)
const notFound = ref(false)
const minutes = ref<MeetingMinutesItem | null>(null)
const meetingTitle = ref('会议纪要')
const resolvedMeetingId = ref<number | null>(null)
const actions = ref<ActionItem[]>([])
const transcripts = ref<TranscriptItem[]>([])
const updatingActionId = ref<number | null>(null)
const dispatching = ref(false)
const dispatchReceipt = ref<NormalizedDispatchReceipt | null>(null)
const speakerDialogOpen = ref(false)
const speakerMappings = ref<SpeakerMapping[]>([])
const savingSpeakers = ref(false)
const boundUsers = ref<NormalizedWecomUser[]>([])
const loadingUsers = ref(false)

const renderedMinutes = computed(() =>
  renderSimpleMarkdown(minutes.value?.summaryMd || '')
)

const speakerLabels = computed(() => groupTranscriptSpeakers(transcripts.value))

function formatDateTime(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const month = date.getMonth() + 1
  const day = date.getDate()
  const hour = String(date.getHours()).padStart(2, '0')
  const minute = String(date.getMinutes()).padStart(2, '0')
  return `${month}月${day}日 ${hour}:${minute}`
}

function priorityMeta(priority: ActionPriority | string): { label: string; cls: string } {
  if (priority === '1') return { label: '高优先级', cls: 'is-danger' }
  if (priority === '3') return { label: '低优先级', cls: 'is-muted' }
  return { label: '中优先级', cls: 'is-warning' }
}

function extractVersions(data: MeetingMinutesDetail | MeetingMinutesItem[]): MeetingMinutesItem[] {
  if (Array.isArray(data)) return data
  const list = Array.isArray(data.versions) ? [...data.versions] : []
  if (data.latest && !list.some((item) => item.minutesId === data.latest?.minutesId)) {
    list.unshift(data.latest)
  }
  return list
}

async function searchMinutesAcrossMeetings(minutesId: number): Promise<{
  meetingId: number
  minutes: MeetingMinutesItem
} | null> {
  const meetingsRes = await listMeetings({ pageNum: 1, pageSize: 60 }).catch(() => null)
  const candidates = (meetingsRes?.rows ?? []).filter(
    (item) => item.meetingId && (item.latestMinutesVersion ?? 0) > 0
  )
  const batchSize = 6
  for (let start = 0; start < candidates.length; start += batchSize) {
    const batch = candidates.slice(start, start + batchSize)
    const results = await Promise.all(
      batch.map(async (meeting) => {
        const res = await getMeetingMinutes(meeting.meetingId).catch(() => null)
        if (!res?.data) return null
        const versions = extractVersions(res.data)
        const found = versions.find((item) => item.minutesId === minutesId)
        return found ? { meetingId: meeting.meetingId, minutes: found } : null
      })
    )
    const hit = results.find((item) => item !== null)
    if (hit) return hit
  }
  return null
}

async function resolveMinutesContext(): Promise<{
  meetingId: number | null
  minutes: MeetingMinutesItem | null
}> {
  const routeMinutesId = Number(route.params.minutesId || 0)
  const queryMeetingId = Number(route.query.meetingId || 0)
  if (!routeMinutesId) return { meetingId: null, minutes: null }

  if (queryMeetingId) {
    const res = await getMeetingMinutes(queryMeetingId).catch(() => null)
    const data = res?.data
    if (data) {
      const versions = extractVersions(data)
      const found =
        versions.find((item) => item.minutesId === routeMinutesId) ??
        (data as MeetingMinutesDetail).latest ??
        versions[0] ??
        null
      if (found) return { meetingId: queryMeetingId, minutes: found }
    }
  }

  const directRes = await getMeetingMinutes(routeMinutesId).catch(() => null)
  const directData = directRes?.data
  if (directData) {
    const versions = extractVersions(directData)
    const matched = versions.find((item) => item.minutesId === routeMinutesId)
    if (matched) return { meetingId: routeMinutesId, minutes: matched }
  }

  const scanned = await searchMinutesAcrossMeetings(routeMinutesId)
  if (scanned) return scanned
  return { meetingId: null, minutes: null }
}

async function loadAll() {
  loading.value = true
  notFound.value = false
  try {
    const context = await resolveMinutesContext()
    if (!context.minutes || !context.meetingId) {
      notFound.value = true
      minutes.value = null
      return
    }
    resolvedMeetingId.value = context.meetingId
    minutes.value = context.minutes
    const meetingId = context.meetingId
    const [meetingRes, actionsRes, transcriptsRes] = await Promise.all([
      getMeeting(meetingId).catch(() => null),
      listMeetingActions({ pageNum: 1, pageSize: 100, meetingId }).catch(() => null),
      listMeetingTranscripts(meetingId).catch(() => null),
    ])
    meetingTitle.value = meetingRes?.data?.title || `会议 #${meetingId}`
    actions.value = actionsRes?.rows ?? []
    transcripts.value = unwrapListResponse(transcriptsRes)
  } finally {
    loading.value = false
  }
}

function handleActionStatusChange(item: ActionItem, nextValue: string) {
  if (nextValue !== '0' && nextValue !== '1' && nextValue !== '2') return
  void updateActionStatus(item, nextValue)
}

async function updateActionStatus(item: ActionItem, nextStatus: ActionStatus) {
  if (item.status === nextStatus) return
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
      nextStatus === '2' ? '待办已标记完成' : nextStatus === '1' ? '待办已开始处理' : '待办已切回待处理'
    )
  } finally {
    updatingActionId.value = null
  }
}

async function loadBoundUsers() {
  if (boundUsers.value.length > 0) return
  loadingUsers.value = true
  try {
    const res = await listWecomUsers()
    boundUsers.value = res.data ?? []
  } catch {
    boundUsers.value = []
  } finally {
    loadingUsers.value = false
  }
}

function openSpeakerDialog() {
  const grouped = groupTranscriptSpeakers(transcripts.value)
  speakerMappings.value = grouped.map((item) => ({
    speakerLabel: item.speakerLabel,
    displayName: '',
    wecomUserid: '',
  }))
  speakerDialogOpen.value = true
  void loadBoundUsers()
}

function handleSpeakerUserSelect(row: SpeakerMapping, wecomUserid: string) {
  row.wecomUserid = wecomUserid
  if (!wecomUserid) return
  const user = boundUsers.value.find((item) => item.wecomUserid === wecomUserid)
  if (user) row.displayName = user.wecomName || user.wecomUserid
}

async function submitSpeakerBindings() {
  const meetingId = resolvedMeetingId.value
  if (!meetingId) return
  const mappings = speakerMappings.value.filter((row) => row.displayName.trim())
  if (mappings.length === 0) {
    ElMessage.warning('请至少为一位说话人填写真实姓名或选择企微同事')
    return
  }
  savingSpeakers.value = true
  try {
    let updatedTotal = 0
    for (const row of mappings) {
      const displayName = row.displayName.trim()
      const res = await bindMeetingSpeaker(meetingId, {
        speakerLabel: row.speakerLabel,
        displayName,
        wecomUserid: row.wecomUserid.trim() || undefined,
      })
      updatedTotal += res.data?.updated ?? 0
      for (const item of transcripts.value) {
        if (item.speakerLabel === row.speakerLabel) item.speakerLabel = displayName
      }
    }
    ElMessage.success(
      `已绑定 ${mappings.length} 位说话人，更新 ${updatedTotal} 条逐字稿`
    )
    speakerDialogOpen.value = false
  } finally {
    savingSpeakers.value = false
  }
}

async function handleDispatch() {
  const current = minutes.value
  if (!current || dispatching.value) return
  dispatching.value = true
  try {
    const res = await dispatchMinutesWecom(current.minutesId)
    const data = res.data
    const receipt = data ? normalizeDispatchReceipt(data.raw ?? data) : null
    dispatchReceipt.value = receipt
    if (receipt) {
      current.wecomPushStatus = receipt.pushStatus === '1' ? '1' : '2'
      current.wecomPushTime = receipt.pushTime || new Date().toISOString()
      current.wecomPushMessage = receipt.message
    }
    if (receipt?.ok) {
      ElMessage.success('企微精准分发完成')
    } else {
      ElMessage.warning(receipt?.message || '分发未成功，请检查企微通道配置')
    }
  } finally {
    dispatching.value = false
  }
}

function goHome() {
  void router.push('/m/home')
}

onMounted(() => {
  void loadAll()
})
</script>

<style scoped>
.wecom-minutes {
  padding-top: 8px;
}

.mobile-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.mobile-back {
  padding: 0 8px;
  margin-left: -8px;
  min-height: 44px;
  font-size: 13px;
}

.minutes-hero {
  padding: 2px 2px 0;
  min-width: 0;
}

.minutes-hero-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 6px;
  font-size: 12px;
  color: #64748b;
}

.minutes-markdown {
  font-size: 13px;
  line-height: 1.75;
  color: #334155;
  word-break: break-word;
  overflow-wrap: anywhere;
  min-width: 0;
  max-width: 100%;
  overflow-x: hidden;

  :deep(*) {
    max-width: 100%;
    box-sizing: border-box;
  }

  :deep(h2),
  :deep(h3),
  :deep(h4),
  :deep(h5) {
    margin: 14px 0 6px;
    line-height: 1.4;
    color: #0f172a;
    overflow-wrap: anywhere;
  }

  :deep(h3) {
    font-size: 15px;
  }

  :deep(h4),
  :deep(h5) {
    font-size: 14px;
  }

  :deep(p) {
    margin: 0 0 8px;
  }

  :deep(ul),
  :deep(ol) {
    margin: 0 0 8px;
    padding-left: 18px;
  }

  :deep(li) {
    margin-bottom: 4px;
  }

  :deep(blockquote) {
    margin: 8px 0;
    padding: 8px 12px;
    border-left: 3px solid #93c5fd;
    border-radius: 0 10px 10px 0;
    background: #f8fbff;
    color: #475569;
  }

  :deep(code) {
    padding: 1px 5px;
    border-radius: 5px;
    background: #f1f5f9;
    font-size: 12px;
    white-space: pre-wrap;
    word-break: break-all;
  }

  :deep(pre) {
    margin: 8px 0;
    padding: 10px 12px;
    border-radius: 10px;
    background: #f1f5f9;
    overflow-x: auto;
    overflow-y: hidden;
    -webkit-overflow-scrolling: touch;
    max-width: 100%;
    font-size: 12px;
    line-height: 1.55;
  }

  :deep(pre code) {
    display: block;
    padding: 0;
    background: transparent;
    white-space: pre;
    word-break: normal;
    min-width: max-content;
  }

  :deep(table) {
    display: block;
    width: 100%;
    max-width: 100%;
    margin: 8px 0;
    overflow-x: auto;
    overflow-y: hidden;
    border-collapse: collapse;
    -webkit-overflow-scrolling: touch;
  }

  :deep(th),
  :deep(td) {
    padding: 6px 8px;
    border: 1px solid #e2e8f0;
    font-size: 12px;
    line-height: 1.5;
    text-align: left;
    vertical-align: top;
    word-break: break-word;
    overflow-wrap: anywhere;
    min-width: 72px;
  }

  :deep(th) {
    background: #f8fafc;
    font-weight: 600;
    color: #0f172a;
  }

  :deep(img) {
    max-width: 100%;
    height: auto;
    border-radius: 8px;
  }

  :deep(a) {
    color: #2563eb;
    overflow-wrap: anywhere;
    word-break: break-all;
  }

  :deep(hr) {
    border: none;
    border-top: 1px dashed #e2e8f0;
    margin: 12px 0;
  }
}

.minutes-card-tip {
  margin-bottom: 12px;
}

.mobile-action-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.mobile-action-item {
  padding: 12px;
  border-radius: 14px;
  border: 1px solid #e8edf7;
  background: #ffffff;
  display: flex;
  flex-direction: column;
  gap: 8px;

  &.is-done {
    background: #f8fafc;
    opacity: 0.85;
  }
}

.mobile-action-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 8px;
}

.mobile-action-title {
  font-size: 13px;
  font-weight: 700;
  line-height: 1.45;
  color: #0f172a;
  word-break: break-word;
}

.mobile-action-meta {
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

.mobile-action-status {
  display: flex;
  width: 100%;
  align-self: stretch;

  :deep(.el-radio-button) {
    flex: 1;
    min-width: 0;
  }

  :deep(.el-radio-button__inner) {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 100%;
    min-height: 44px;
    padding: 0 6px;
    font-size: 13px;
    line-height: 1.2;
    box-sizing: border-box;
  }
}

.mobile-receipt {
  margin-top: 12px;
  padding: 11px 12px;
  border-radius: 12px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  display: flex;
  flex-direction: column;
  gap: 7px;
  font-size: 12px;
  color: #1e3a8a;

  &.is-legacy {
    background: #f8fafc;
    border-color: #e2e8f0;
    color: #475569;
  }
}

.receipt-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;

  b {
    font-variant-numeric: tabular-nums;

    &.is-warn {
      color: #dc2626;
    }
  }
}

.receipt-note {
  padding-top: 5px;
  border-top: 1px dashed #bfdbfe;
  line-height: 1.55;
  color: #475569;
  word-break: break-all;
}

.speaker-mapping-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-height: 55vh;
  overflow-y: auto;
  -webkit-overflow-scrolling: touch;
  padding-right: 2px;
}

.speaker-dialog-footer {
  display: flex;
  align-items: center;
  gap: 10px;

  .el-button {
    flex: 1;
    min-height: 44px;
    margin-left: 0;
  }
}

.speaker-mapping-tip {
  line-height: 1.55;
}

.speaker-mapping-row {
  display: flex;
  flex-direction: column;
  gap: 7px;
  padding: 10px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid #e8edf7;
}

.speaker-mapping-label {
  display: flex;
  align-items: center;
  gap: 6px;
}

.option-id {
  margin-left: 4px;
  font-size: 11px;
  color: #94a3b8;
}
</style>
