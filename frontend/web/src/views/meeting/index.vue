<template>
  <div class="app-container meeting-list-page">
    <!-- 顶部统计概览条 -->
    <div class="stats-grid">
      <div class="stat-card stat-total">
        <div class="stat-meta">
          <span class="stat-label">总会议数</span>
          <span class="stat-value">{{ stats.total }}</span>
        </div>
        <div class="stat-badge">全部场次</div>
      </div>
      <div class="stat-card stat-live">
        <div class="stat-meta">
          <span class="stat-label">进行中</span>
          <span class="stat-value">{{ stats.inProgress }}</span>
        </div>
        <div class="stat-badge">实时监听</div>
      </div>
      <div class="stat-card stat-minutes">
        <div class="stat-meta">
          <span class="stat-label">已生成纪要</span>
          <span class="stat-value">{{ stats.minutesReady }}</span>
        </div>
        <div class="stat-badge">可同步飞书</div>
      </div>
      <div class="stat-card stat-pending">
        <div class="stat-meta">
          <span class="stat-label">待生成/更新纪要</span>
          <span class="stat-value">{{ stats.needRegenerate }}</span>
        </div>
        <div class="stat-badge">有新聊天记录</div>
      </div>
    </div>

    <!-- 搜索筛选表单 -->
    <el-form
      v-show="showSearch"
      ref="queryRef"
      :model="queryParams"
      :inline="true"
      class="search-bar"
    >
      <el-form-item
        label="会议主题"
        prop="title"
      >
        <el-input
          v-model="queryParams.title"
          placeholder="输入会议主题关键词"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item
        label="会议状态"
        prop="status"
      >
        <el-select
          v-model="queryParams.status"
          placeholder="全部状态"
          clearable
          style="width: 160px"
        >
          <el-option
            label="未开始"
            value="0"
          />
          <el-option
            label="进行中"
            value="1"
          />
          <el-option
            label="已结束"
            value="2"
          />
          <el-option
            label="纪要已生成"
            value="3"
          />
        </el-select>
      </el-form-item>
      <el-form-item
        v-if="isAdmin"
        label="查看范围"
        prop="scope"
      >
        <el-select
          v-model="queryParams.scope"
          style="width: 140px"
          @change="handleQuery"
        >
          <el-option
            label="全部会议"
            value="all"
          />
          <el-option
            label="仅与我相关"
            value="mine"
          />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button
          type="primary"
          icon="Search"
          @click="handleQuery"
        >
          搜索
        </el-button>
        <el-button
          icon="Refresh"
          @click="resetQuery"
        >
          重置
        </el-button>
      </el-form-item>
    </el-form>

    <!-- 工具操作栏 -->
    <el-row
      :gutter="10"
      class="mb8"
    >
      <el-col :span="1.5">
        <el-button
          v-hasPermi="['meeting:meeting:add']"
          type="primary"
          icon="Plus"
          @click="handleAdd"
        >
          新建会议
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
          v-hasPermi="['meeting:meeting:add']"
          type="success"
          plain
          icon="Upload"
          @click="openImportNewMeeting"
        >
          离线导入录音
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
          v-hasPermi="['meeting:meeting:remove']"
          type="danger"
          plain
          icon="Delete"
          :disabled="multiple"
          @click="handleDelete()"
        >
          批量删除
        </el-button>
      </el-col>
      <right-toolbar
        v-model:showSearch="showSearch"
        @queryTable="getList"
      />
    </el-row>

    <!-- 会议表格 -->
    <el-table
      v-loading="loading"
      :data="meetingList"
      border
      stripe
      @selection-change="handleSelectionChange"
    >
      <el-table-column
        type="selection"
        width="48"
        align="center"
      />
      <el-table-column
        label="ID"
        prop="meetingId"
        width="80"
        align="center"
      />
      <el-table-column
        label="会议主题"
        min-width="240"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          <div class="title-cell">
            <span class="title-text">{{ row.title }}</span>
            <span
              v-if="row.description"
              class="title-desc"
            >
              {{ row.description }}
            </span>
          </div>
        </template>
      </el-table-column>
      <el-table-column
        label="创建人"
        min-width="130"
      >
        <template #default="{ row }">
          <div class="creator-cell">
            <span
              class="creator-name"
              :title="row.creatorName || '—'"
            >
              {{ row.creatorName || '—' }}
            </span>
            <span
              v-if="row.createBy"
              class="creator-account"
              :title="row.createBy"
            >
              {{ row.createBy }}
            </span>
          </div>
        </template>
      </el-table-column>
      <el-table-column
        label="状态"
        prop="status"
        width="110"
        align="center"
      >
        <template #default="{ row }">
          <el-tag
            :type="statusTagType(row.status)"
            effect="light"
          >
            {{ statusLabel(row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="录音 / 原文"
        min-width="155"
        align="center"
      >
        <template #default="{ row }">
          <div class="recording-meta-cell">
            <div class="rec-tags-row">
              <el-tag
                v-if="row.pendingRecordingCount > 0"
                type="warning"
                effect="dark"
                size="small"
              >
                {{ row.pendingRecordingCount }} 段待转写
              </el-tag>
              <el-tag
                v-else-if="row.recordingCount > 0"
                type="success"
                effect="plain"
                size="small"
              >
                {{ row.recordingCount }} 段录音
              </el-tag>
              <span
                v-else
                class="meta-muted"
              >
                暂无录音
              </span>
            </div>
            <el-button
              link
              type="primary"
              size="small"
              @click="openTranscripts(row as MeetingItem)"
            >
              对话原文 ({{ row.transcriptCount || 0 }}条)
            </el-button>
          </div>
        </template>
      </el-table-column>
      <el-table-column
        label="纪要同步状态"
        min-width="175"
        align="center"
      >
        <template #default="{ row }">
          <div class="minutes-sync-cell">
            <el-tag
              :type="minutesSyncTagType(row as MeetingItem)"
              :effect="row.needsMinutesRegenerate ? 'dark' : 'light'"
              size="small"
            >
              {{ minutesSyncTagLabel(row as MeetingItem) }}
            </el-tag>
            <span
              v-if="row.minutesSyncHint"
              class="sync-hint"
              :class="{ 'is-warn': row.needsMinutesRegenerate }"
            >
              {{ row.minutesSyncHint }}
            </span>
          </div>
        </template>
      </el-table-column>
      <el-table-column
        label="唤醒词"
        prop="wakeWord"
        width="115"
        align="center"
      />
      <el-table-column
        label="插话策略"
        prop="interjectMode"
        width="135"
        align="center"
      >
        <template #default="{ row }">
          <el-tag
            :type="interjectTagType(row.interjectMode)"
            size="small"
            effect="plain"
          >
            {{ interjectLabel(row.interjectMode) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="门槛 / 冷却"
        width="125"
        align="center"
      >
        <template #default="{ row }">
          <span class="meta-mono">{{ row.severityThreshold }}/10 · {{ row.cooldownSeconds }}s</span>
        </template>
      </el-table-column>
      <el-table-column
        label="创建时间"
        prop="createTime"
        width="165"
        align="center"
      >
        <template #default="{ row }">
          <span>{{ formatDateTime(row.createTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column
        label="操作"
        width="425"
        align="center"
        fixed="right"
        class-name="meeting-action-col"
      >
        <template #default="{ row }">
          <div class="action-btns">
            <el-button
              class="action-btn action-btn--primary"
              type="primary"
              size="small"
              icon="VideoCamera"
              @click="enterRoom(row as MeetingItem)"
            >
              进入会议室
            </el-button>
            <el-button
              v-if="row.pendingRecordingCount > 0 || row.reprocessing"
              v-hasPermi="['meeting:minutes:edit']"
              class="action-btn action-btn--warn"
              type="warning"
              size="small"
              icon="RefreshRight"
              :loading="reprocessingId === row.meetingId || Boolean(row.reprocessing)"
              @click="handleReprocessRow(row as MeetingItem)"
            >
              重新转写汇总
            </el-button>
            <el-button
              v-else-if="row.needsMinutesRegenerate"
              class="action-btn action-btn--warn"
              type="warning"
              size="small"
              icon="MagicStick"
              :loading="regeneratingId === row.meetingId"
              @click="handleRegenerateMinutes(row as MeetingItem)"
            >
              {{ row.minutesSyncStatus === 'missing' ? '生成纪要' : '重新生成纪要' }}
            </el-button>
            <el-button
              v-else
              class="action-btn action-btn--secondary"
              type="success"
              size="small"
              icon="Document"
              @click="openMinutes(row as MeetingItem)"
            >
              纪要总结
            </el-button>

            <span
              class="action-divider"
              aria-hidden="true"
            />

            <el-button
              class="action-btn action-btn--ghost"
              text
              size="small"
              @click="openTranscripts(row as MeetingItem)"
            >
              原文和纪要
            </el-button>
            <el-button
              v-hasPermi="['meeting:meeting:edit']"
              class="action-btn action-btn--ghost"
              text
              size="small"
              @click="openImportForMeeting(row as MeetingItem)"
            >
              导录音
            </el-button>
            <span
              v-hasPermi="['meeting:meeting:edit']"
              class="action-icon-slot"
            >
              <el-tooltip
                content="编辑会议"
                placement="top"
                :show-after="300"
              >
                <el-button
                  class="action-btn action-btn--icon"
                  text
                  size="small"
                  icon="Edit"
                  aria-label="编辑会议"
                  @click="handleUpdate(row as MeetingItem)"
                />
              </el-tooltip>
            </span>
            <span
              v-hasPermi="['meeting:meeting:remove']"
              class="action-icon-slot"
            >
              <el-tooltip
                content="删除会议"
                placement="top"
                :show-after="300"
              >
                <el-button
                  class="action-btn action-btn--icon is-danger"
                  text
                  size="small"
                  icon="Delete"
                  aria-label="删除会议"
                  @click="handleDelete(row as MeetingItem)"
                />
              </el-tooltip>
            </span>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <pagination
      v-show="total > 0"
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      :total="total"
      @pagination="getList"
    />

    <!-- 新建 / 编辑会议对话框 -->
    <el-dialog
      v-model="dialogOpen"
      :title="dialogTitle"
      width="680px"
      append-to-body
      destroy-on-close
    >
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="115px"
      >
        <el-form-item
          label="会议主题"
          prop="title"
        >
          <el-input
            v-model="form.title"
            placeholder="例如：Q2 智能硬件新品发布与预算评审会"
            maxlength="128"
            show-word-limit
          />
        </el-form-item>

        <el-form-item
          label="会议说明"
          prop="description"
        >
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="2"
            placeholder="简要说明会议背景、议程或参会角色"
            maxlength="500"
          />
        </el-form-item>

        <el-form-item
          label="会前预设规则"
          prop="contextRules"
        >
          <div class="rules-editor">
            <div class="rules-toolbar">
              <span class="rules-hint">慢思考脑将对照此规则自动检测预算超支、排期冲突与合规遗漏</span>
              <el-button
                link
                type="primary"
                size="small"
                @click="fillExampleRules"
              >
                一键填充示例规则
              </el-button>
            </div>
            <el-input
              v-model="form.contextRules"
              type="textarea"
              :rows="4"
              placeholder="每行一条规则，例如：1. Q2总预算不超过10万元..."
            />
          </div>
        </el-form-item>

        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item
              label="语音唤醒词"
              prop="wakeWord"
            >
              <el-input
                v-model="form.wakeWord"
                placeholder="默认：小美同学"
                maxlength="32"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item
              label="插话策略"
              prop="interjectMode"
            >
              <el-select
                v-model="form.interjectMode"
                style="width: 100%"
              >
                <el-option
                  label="关闭主动提醒"
                  value="0"
                />
                <el-option
                  label="仅弹窗举手"
                  value="1"
                />
                <el-option
                  label="允许主动语音插话"
                  value="2"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row :gutter="16">
          <el-col :span="13">
            <el-form-item
              label="严重度门槛"
              prop="severityThreshold"
            >
              <div class="slider-wrap">
                <el-slider
                  :model-value="form.severityThreshold"
                  :min="1"
                  :max="10"
                  :step="1"
                  show-stops
                  @update:model-value="(val) => { form.severityThreshold = Array.isArray(val) ? val[0] : val }"
                />
                <span class="slider-val">{{ form.severityThreshold }} / 10</span>
              </div>
            </el-form-item>
          </el-col>
          <el-col :span="11">
            <el-form-item
              label="冷却时长(秒)"
              prop="cooldownSeconds"
            >
              <el-input-number
                :model-value="form.cooldownSeconds"
                :min="10"
                :max="3600"
                :step="30"
                style="width: 100%"
                @update:model-value="(val) => { if (typeof val === 'number') form.cooldownSeconds = val }"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item
          label="会议系列"
          prop="seriesKey"
        >
          <el-input
            v-model="form.seriesKey"
            placeholder="如「数据工程部周会」；同系列新建会议自动带出上期未完成待办"
            clearable
          />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitForm"
        >
          确定保存
        </el-button>
      </template>
    </el-dialog>

    <!-- 离线导入录音弹窗（新建会议 / 向已有会议追加多段录音） -->
    <ImportRecordingDialog
      v-model="importDialogOpen"
      :meeting-id="importTargetMeetingId"
      :meeting-name="importTargetMeetingName"
      @imported="handleRecordingsImported"
    />
  </div>
</template>

<script setup lang="ts" name="MeetingList">
import { computed, onMounted, reactive, ref, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import modal from '@/plugins/modal'
import { parseTime } from '@/utils/ruoyi'
import {
  addMeeting,
  delMeeting,
  generateMeetingMinutes,
  getMeeting,
  listMeetings,
  reprocessMeetingRecordings,
  updateMeeting,
  type InterjectMode,
  type MeetingForm,
  type MeetingItem,
  type MeetingQuery,
  type MeetingScope,
  type MeetingStatus,
} from '@/api/meeting'
import useUserStore from '@/store/modules/user'
import ImportRecordingDialog from './components/ImportRecordingDialog.vue'

const router = useRouter()
const userStore = useUserStore()
const isAdmin = computed(
  () => userStore.roles.includes('admin') || userStore.permissions.includes('*:*:*')
)
const queryRef = useTemplateRef<FormInstance>('queryRef')
const formRef = useTemplateRef<FormInstance>('formRef')

const loading = ref(false)
const submitting = ref(false)
const regeneratingId = ref<number | null>(null)
const reprocessingId = ref<number | null>(null)
const importDialogOpen = ref(false)
const importTargetMeetingId = ref<number | null>(null)
const importTargetMeetingName = ref('')
const showSearch = ref(true)
const dialogOpen = ref(false)
const dialogTitle = ref('新建会议')
const total = ref(0)
const meetingList = ref<MeetingItem[]>([])
const selectedIds = ref<number[]>([])
const multiple = ref(true)

const queryParams = reactive<MeetingQuery & { pageNum: number; pageSize: number; scope: MeetingScope }>({
  pageNum: 1,
  pageSize: 10,
  title: undefined,
  status: '',
  scope: 'all',
})

const createDefaultForm = (): MeetingForm => ({
  meetingId: undefined,
  title: '',
  description: '',
  contextRules: '',
  wakeWord: '小美同学',
  interjectMode: '2',
  severityThreshold: 8,
  cooldownSeconds: 180,
  feishuChatId: '',
  feishuChatName: '',
  seriesKey: '',
})

const form = reactive<MeetingForm>(createDefaultForm())

const rules: FormRules<MeetingForm> = {
  title: [{ required: true, message: '请输入会议主题', trigger: 'blur' }],
  wakeWord: [{ required: true, message: '请输入唤醒词', trigger: 'blur' }],
}

const stats = computed(() => {
  const inProgress = meetingList.value.filter((m) => m.status === '1').length
  const minutesReady = meetingList.value.filter((m) => m.minutesSyncStatus === 'synced' || m.status === '3').length
  const needRegenerate = meetingList.value.filter((m) => Boolean(m.needsMinutesRegenerate)).length
  return {
    total: total.value,
    inProgress,
    minutesReady,
    needRegenerate,
  }
})

function minutesSyncTagLabel(row: MeetingItem): string {
  switch (row.minutesSyncStatus) {
    case 'missing':
      return '需生成纪要'
    case 'stale':
      return '需重新生成纪要'
    case 'generating':
      return '纪要生成中...'
    case 'synced':
      return row.latestMinutesVersion ? `已最新 (v${row.latestMinutesVersion})` : '纪要已最新'
    default:
      return '暂无发言'
  }
}

function minutesSyncTagType(row: MeetingItem): 'danger' | 'warning' | 'primary' | 'success' | 'info' {
  switch (row.minutesSyncStatus) {
    case 'missing':
      return 'danger'
    case 'stale':
      return 'warning'
    case 'generating':
      return 'primary'
    case 'synced':
      return 'success'
    default:
      return 'info'
  }
}

async function handleRegenerateMinutes(row: MeetingItem) {
  regeneratingId.value = row.meetingId
  try {
    await generateMeetingMinutes(row.meetingId)
    modal.msgSuccess(`「${row.title}」最新会议纪要已生成`)
    await getList()
  } finally {
    regeneratingId.value = null
  }
}

function statusLabel(status: MeetingStatus): string {
  const map: Record<MeetingStatus, string> = {
    '0': '未开始',
    '1': '进行中',
    '2': '已结束',
    '3': '纪要已生成',
  }
  return map[status] ?? '未知'
}

function statusTagType(status: MeetingStatus): 'info' | 'success' | 'warning' | 'primary' {
  const map: Record<MeetingStatus, 'info' | 'success' | 'warning' | 'primary'> = {
    '0': 'info',
    '1': 'success',
    '2': 'warning',
    '3': 'primary',
  }
  return map[status] ?? 'info'
}

function interjectLabel(mode: InterjectMode): string {
  const map: Record<InterjectMode, string> = {
    '0': '关闭主动提醒',
    '1': '仅弹窗举手',
    '2': '允许主动语音插话',
  }
  return map[mode] ?? '允许主动语音插话'
}

function interjectTagType(mode: InterjectMode): 'info' | 'warning' | 'success' {
  const map: Record<InterjectMode, 'info' | 'warning' | 'success'> = {
    '0': 'info',
    '1': 'warning',
    '2': 'success',
  }
  return map[mode] ?? 'success'
}

function formatDateTime(val?: string | null): string {
  if (!val) return '-'
  return parseTime(val, '{y}-{m}-{d} {h}:{i}') || val
}

async function getList() {
  loading.value = true
  try {
    const res = await listMeetings({
      ...queryParams,
      status: queryParams.status || undefined,
      scope: isAdmin.value ? queryParams.scope : 'mine',
    })
    meetingList.value = res.rows ?? []
    total.value = res.total ?? 0
  } finally {
    loading.value = false
  }
}

function handleQuery() {
  queryParams.pageNum = 1
  getList()
}

function resetQuery() {
  queryRef.value?.resetFields()
  queryParams.title = undefined
  queryParams.status = ''
  queryParams.scope = 'all'
  handleQuery()
}

function handleSelectionChange(selection: MeetingItem[]) {
  selectedIds.value = selection.map((item) => item.meetingId)
  multiple.value = selection.length === 0
}

function resetFormState() {
  Object.assign(form, createDefaultForm())
}

function fillExampleRules() {
  form.contextRules = [
    '1. Q2 项目总预算上限严格控制在 10 万元以内，严禁超支。',
    '2. 最终公开上线日期定为 2026-05-15，上线前必须预留至少 5 天安全合规与压测验收。',
    '3. 硬件采购需经财务和法务双审批，未审批不得下单。',
  ].join('\n')
}

function handleAdd() {
  resetFormState()
  dialogTitle.value = '新建智能会议'
  dialogOpen.value = true
}

async function handleUpdate(row: MeetingItem) {
  resetFormState()
  dialogTitle.value = '编辑会议配置'
  try {
    const res = await getMeeting(row.meetingId)
    const detail = res.data
    Object.assign(form, {
      meetingId: detail.meetingId,
      title: detail.title,
      description: detail.description ?? '',
      contextRules: detail.contextRules ?? '',
      wakeWord: detail.wakeWord || '小美同学',
      interjectMode: detail.interjectMode || '2',
      severityThreshold: detail.severityThreshold ?? 8,
      cooldownSeconds: detail.cooldownSeconds ?? 180,
      feishuChatId: detail.feishuChatId ?? '',
      feishuChatName: detail.feishuChatName ?? '',
      seriesKey: detail.seriesKey ?? '',
    })
    dialogOpen.value = true
  } catch {
    // request.ts already displays error message
  }
}

async function submitForm() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    if (form.meetingId) {
      await updateMeeting(form)
      modal.msgSuccess('会议配置已更新')
    } else {
      await addMeeting(form)
      modal.msgSuccess('新会议创建成功')
    }
    dialogOpen.value = false
    await getList()
  } finally {
    submitting.value = false
  }
}

function handleDelete(row?: MeetingItem) {
  const ids = row ? [row.meetingId] : selectedIds.value
  if (ids.length === 0) return
  modal
    .confirm(`确认删除选中的 ${ids.length} 场会议吗？`)
    .then(() => delMeeting(ids))
    .then(() => {
      modal.msgSuccess('删除成功')
      getList()
    })
    .catch(() => {})
}

function enterRoom(row: MeetingItem) {
  router.push(`/meeting/room/${row.meetingId}`)
}

function openMinutes(row: MeetingItem) {
  router.push(`/meeting/minutes/${row.meetingId}`)
}

function openTranscripts(row: MeetingItem) {
  router.push({ path: `/meeting/minutes/${row.meetingId}`, query: { tab: 'transcript' } })
}

function openImportNewMeeting() {
  importTargetMeetingId.value = null
  importTargetMeetingName.value = ''
  importDialogOpen.value = true
}

function openImportForMeeting(row: MeetingItem) {
  importTargetMeetingId.value = row.meetingId
  importTargetMeetingName.value = row.title
  importDialogOpen.value = true
}

function handleRecordingsImported() {
  void getList()
}

async function handleReprocessRow(row: MeetingItem) {
  reprocessingId.value = row.meetingId
  try {
    const res = await reprocessMeetingRecordings(row.meetingId, {
      retranscribeAll: false,
      regenerateMinutes: true,
      background: true,
    })
    modal.msgSuccess(res?.data?.message || `已启动「${row.title}」的重新转写并汇总任务`)
    await getList()
  } finally {
    reprocessingId.value = null
  }
}

onMounted(() => {
  getList()
})
</script>

<style scoped lang="scss">
.meeting-list-page {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 14px;
  margin-bottom: 4px;
}

.stat-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);

  .stat-meta {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .stat-label {
    font-size: 13px;
    color: #64748b;
  }

  .stat-value {
    font-size: 28px;
    font-weight: 700;
    color: #0f172a;
    line-height: 1.1;
    font-variant-numeric: tabular-nums;
  }

  .stat-badge {
    padding: 4px 10px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 600;
  }

  &.stat-total .stat-badge {
    background: #f1f5f9;
    color: #334155;
  }

  &.stat-live {
    border-left: 4px solid #10b981;
    .stat-badge {
      background: #ecfdf5;
      color: #047857;
    }
  }

  &.stat-minutes {
    border-left: 4px solid #0ea5e9;
    .stat-badge {
      background: #f0f9ff;
      color: #0369a1;
    }
  }

  &.stat-pending {
    border-left: 4px solid #f59e0b;
    .stat-badge {
      background: #fffbeb;
      color: #b45309;
    }
  }
}

.minutes-sync-cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;

  .sync-hint {
    font-size: 11px;
    line-height: 1.35;
    color: #64748b;

    &.is-warn {
      color: #b45309;
      font-weight: 500;
    }
  }
}

.search-bar {
  padding: 14px 16px 0;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.title-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;

  .title-text {
    font-weight: 600;
    color: #0f172a;
  }

  .title-desc {
    font-size: 12px;
    color: #64748b;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

/* 创建人列：两行分别展示姓名与账号，长文本省略并通过 title 查看完整内容 */
.creator-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;

  .creator-name {
    font-weight: 600;
    color: #0f172a;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .creator-account {
    font-size: 12px;
    color: #64748b;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
}

.meta-mono {
  font-size: 12px;
  color: #475569;
  font-variant-numeric: tabular-nums;
}

.recording-meta-cell {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 3px;

  .rec-tags-row {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 4px;
  }

  .meta-muted {
    font-size: 12px;
    color: #94a3b8;
  }
}

:deep(.meeting-action-col .cell) {
  padding: 0 8px;
}

.action-btns {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  flex-wrap: nowrap;
  width: 100%;

  :deep(.el-button + .el-button) {
    margin-left: 0 !important;
  }

  .action-icon-slot {
    display: inline-flex;
    align-items: center;
  }

  .action-divider {
    width: 1px;
    height: 14px;
    margin: 0 1px;
    background: rgba(148, 163, 184, 0.32);
    flex-shrink: 0;
  }

  :deep(.action-btn) {
    height: 26px;
    font-size: 12px;
    font-weight: 500;
    line-height: 1;
    border-radius: 7px;
    transition:
      background-color 0.16s ease,
      border-color 0.16s ease,
      color 0.16s ease,
      box-shadow 0.16s ease,
      transform 0.16s ease;

    .el-icon {
      font-size: 13px;
    }

    .el-icon + span {
      margin-left: 3px;
    }
  }

  :deep(.action-btn--primary) {
    padding: 0 9px;
    border: none;
    background: linear-gradient(135deg, #3b82f6 0%, #2563eb 100%);
    color: #ffffff;
    box-shadow: 0 2px 8px -2px rgba(37, 99, 235, 0.42);

    &:hover {
      background: linear-gradient(135deg, #2563eb 0%, #1d4ed8 100%);
      box-shadow: 0 4px 12px -2px rgba(37, 99, 235, 0.5);
      transform: translateY(-0.5px);
    }
  }

  :deep(.action-btn--secondary) {
    padding: 0 8px;
    background: rgba(16, 185, 129, 0.1);
    border: 1px solid rgba(16, 185, 129, 0.24);
    color: #047857;
    box-shadow: none;

    &:hover {
      background: rgba(16, 185, 129, 0.18);
      border-color: rgba(16, 185, 129, 0.4);
      color: #065f46;
      transform: translateY(-0.5px);
    }
  }

  :deep(.action-btn--warn) {
    padding: 0 8px;
    background: rgba(245, 158, 11, 0.14);
    border: 1px solid rgba(245, 158, 11, 0.34);
    color: #b45309;
    box-shadow: none;

    &:hover {
      background: rgba(245, 158, 11, 0.22);
      border-color: rgba(245, 158, 11, 0.48);
      color: #92400e;
      transform: translateY(-0.5px);
    }
  }

  :deep(.action-btn--ghost) {
    padding: 0 6px;
    border-radius: 6px;
    color: #475569;
    background: transparent;

    &:hover {
      background: rgba(59, 130, 246, 0.1);
      color: #2563eb;
    }
  }

  :deep(.action-btn--icon) {
    width: 26px;
    padding: 0;
    border-radius: 6px;
    color: #64748b;
    background: transparent;

    &:hover {
      background: rgba(59, 130, 246, 0.1);
      color: #2563eb;
    }

    &.is-danger:hover {
      background: rgba(239, 68, 68, 0.12);
      color: #dc2626;
    }
  }
}

.rules-editor {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.rules-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;

  .rules-hint {
    font-size: 12px;
    color: #64748b;
  }
}

.slider-wrap {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 14px;

  .el-slider {
    flex: 1;
  }

  .slider-val {
    width: 48px;
    text-align: right;
    font-weight: 600;
    color: #0f172a;
    font-variant-numeric: tabular-nums;
  }
}
</style>
