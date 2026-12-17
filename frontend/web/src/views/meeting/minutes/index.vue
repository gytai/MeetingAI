<template>
  <div
    v-loading="loading"
    class="app-container meeting-minutes-page"
  >
    <!-- 顶部操作栏 -->
    <div class="minutes-toolbar">
      <div class="toolbar-left">
        <el-button
          icon="ArrowLeft"
          @click="goBackList"
        >
          返回列表
        </el-button>
        <div class="meeting-heading">
          <div class="heading-top">
            <h2 class="meeting-title">
              {{ meeting?.title || `会议 #${meetingId}` }}
            </h2>
            <el-tag
              v-if="currentMinutes"
              type="primary"
              effect="light"
              size="small"
            >
              v{{ currentMinutes.version }}
            </el-tag>
            <el-tag
              v-if="currentMinutes?.pushStatus === '1'"
              type="success"
              effect="dark"
              size="small"
            >
              已同步飞书
            </el-tag>
          </div>
          <span class="meeting-sub">
            结构化会议纪要编辑、行动项跟踪与飞书云文档 / 群卡片 / 待办一键闭环
          </span>
        </div>
      </div>

      <div class="toolbar-right">
        <el-select
          v-if="versions.length > 0"
          v-model="selectedMinutesId"
          placeholder="选择版本"
          style="width: 145px"
          @change="handleVersionChange"
        >
          <el-option
            v-for="ver in versions"
            :key="ver.minutesId"
            :label="`版本 v${ver.version} (${shortTime(ver.createTime)})`"
            :value="ver.minutesId"
          />
        </el-select>

        <el-button
          icon="VideoCamera"
          @click="goMeetingRoom"
        >
          进入会议室
        </el-button>

        <el-button
          v-hasPermi="['meeting:minutes:edit']"
          type="warning"
          plain
          icon="MagicStick"
          :loading="generating"
          @click="handleGenerate"
        >
          重新生成纪要
        </el-button>

        <el-dropdown
          v-if="currentMinutes"
          v-hasPermi="['meeting:minutes:edit']"
          split-button
          type="primary"
          :disabled="saving"
          @click="handleSave(false)"
          @command="(cmd: string) => handleSave(cmd === 'new_version')"
        >
          {{ saving ? '保存中...' : '保存纪要' }}
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="overwrite">覆盖当前版本 v{{ currentMinutes.version }}</el-dropdown-item>
              <el-dropdown-item command="new_version">另存为新版本 v{{ maxVersion + 1 }}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>

        <el-button
          v-if="currentMinutes"
          icon="Download"
          :loading="exporting"
          @click="handleExport"
        >
          导出 Markdown
        </el-button>

        <el-button
          v-if="currentMinutes"
          v-hasPermi="['meeting:feishu:push']"
          type="success"
          icon="Promotion"
          class="feishu-btn"
          @click="openFeishuDialog"
        >
          一键同步飞书
        </el-button>
      </div>
    </div>

    <!-- 后台生成中实时感知横幅（刷新页面不丢失进度） -->
    <el-alert
      v-if="backgroundGenerating"
      title="后台正在生成最新会议纪要与行动项待办（刷新或关闭页面不会中断，完成后将自动刷新展示）..."
      type="info"
      show-icon
      :closable="false"
      style="margin-bottom: 14px"
    />

    <!-- 检测到新聊天记录未写入纪要时的醒目提醒 -->
    <el-alert
      v-else-if="needsMinutesRegenerate"
      :title="`检测到会议有新的聊天记录尚未同步到纪要（${minutesSyncHint || '请重新生成最新纪要'}）`"
      type="warning"
      show-icon
      :closable="false"
      style="margin-bottom: 14px"
    >
      <template #default>
        <div class="stale-alert-actions">
          <span>当前纪要版本未覆盖最新聊天记录，建议基于全部发言重新生成。</span>
          <el-button
            type="warning"
            size="small"
            icon="MagicStick"
            :loading="generating"
            @click="handleGenerate"
          >
            立即重新生成纪要
          </el-button>
        </div>
      </template>
    </el-alert>

    <!-- 空状态：尚未生成纪要 -->
    <el-empty
      v-if="!loading && !currentMinutes"
      description="当前会议尚未生成结构化纪要，点击下方按钮立即基于逐字稿与慢脑观点生成"
      class="empty-panel"
    >
      <el-button
        type="primary"
        icon="MagicStick"
        :loading="generating"
        @click="handleGenerate"
      >
        立即生成会议纪要
      </el-button>
    </el-empty>

    <!-- 主体左右分栏 -->
    <div
      v-else-if="currentMinutes"
      class="minutes-body"
    >
      <!-- 左侧：Markdown 预览与编辑 -->
      <section class="editor-panel">
        <div class="panel-header">
          <div class="panel-title">
            <span>会议纪要正文</span>
            <span
              v-if="isDirty"
              class="dirty-dot"
            >
              未保存修改
            </span>
          </div>
          <el-radio-group
            :model-value="editorMode"
            size="small"
            @update:model-value="(val) => { if (val === 'preview' || val === 'split' || val === 'edit') editorMode = val }"
          >
            <el-radio-button value="preview">阅读预览</el-radio-button>
            <el-radio-button value="split">对照编辑</el-radio-button>
            <el-radio-button value="edit">源码编辑</el-radio-button>
          </el-radio-group>
        </div>

        <div
          class="editor-workspace"
          :class="`mode-${editorMode}`"
        >
          <div
            v-if="editorMode === 'edit' || editorMode === 'split'"
            class="md-source-pane"
          >
            <el-input
              v-model="editableMd"
              type="textarea"
              resize="none"
              placeholder="在此编辑 Markdown 会议纪要..."
              class="md-textarea"
            />
          </div>
          <div
            v-if="editorMode === 'preview' || editorMode === 'split'"
            class="md-preview-pane"
          >
            <article
              class="markdown-body"
              v-html="renderedMarkdownHtml"
            />
          </div>
        </div>
      </section>

      <!-- 右侧：飞书回执 + 结构化要点 + 本场待办清单 -->
      <aside class="side-column">
        <!-- 飞书同步回执卡 -->
        <div
          v-if="currentMinutes.feishuDocUrl || currentMinutes.feishuMsgId"
          class="side-card feishu-receipt-card"
        >
          <div class="side-card-head">
            <span class="card-title">飞书同步回执</span>
            <el-tag
              type="success"
              size="small"
              effect="plain"
            >
              已送达
            </el-tag>
          </div>
          <div class="receipt-rows">
            <div
              v-if="currentMinutes.feishuDocUrl"
              class="receipt-row"
            >
              <span class="receipt-label">云文档：</span>
              <a
                :href="currentMinutes.feishuDocUrl"
                target="_blank"
                rel="noopener noreferrer"
                class="receipt-link"
              >
                {{ currentMinutes.feishuDocUrl }}
              </a>
            </div>
            <div
              v-if="currentMinutes.feishuMsgId"
              class="receipt-row"
            >
              <span class="receipt-label">群卡片 ID：</span>
              <code class="receipt-code">{{ currentMinutes.feishuMsgId }}</code>
            </div>
            <div
              v-if="currentMinutes.pushTime"
              class="receipt-row"
            >
              <span class="receipt-label">同步时间：</span>
              <span>{{ formatDateTime(currentMinutes.pushTime) }}</span>
            </div>
          </div>
        </div>

        <!-- 结构化要点 -->
        <div class="side-card">
          <div class="side-card-head">
            <span class="card-title">结构化要点提炼</span>
            <el-tag
              size="small"
              type="info"
              effect="plain"
            >
              AI 结构化
            </el-tag>
          </div>

          <div
            v-if="structuredPoints.participants.length > 0"
            class="point-section"
          >
            <div class="point-label">参会人</div>
            <div class="tag-list">
              <el-tag
                v-for="p in structuredPoints.participants"
                :key="p"
                size="small"
                effect="plain"
              >
                {{ p }}
              </el-tag>
            </div>
          </div>

          <div
            v-if="structuredPoints.topics.length > 0"
            class="point-section"
          >
            <div class="point-label">核心议题</div>
            <ul class="point-list">
              <li
                v-for="(item, idx) in structuredPoints.topics"
                :key="idx"
              >
                {{ item }}
              </li>
            </ul>
          </div>

          <div
            v-if="structuredPoints.decisions.length > 0"
            class="point-section"
          >
            <div class="point-label is-success">已达结论</div>
            <ul class="point-list">
              <li
                v-for="(item, idx) in structuredPoints.decisions"
                :key="idx"
              >
                {{ item }}
              </li>
            </ul>
          </div>

          <div
            v-if="structuredPoints.openIssues.length > 0"
            class="point-section"
          >
            <div class="point-label is-warn">待定分歧与风险</div>
            <ul class="point-list">
              <li
                v-for="(item, idx) in structuredPoints.openIssues"
                :key="idx"
              >
                {{ item }}
              </li>
            </ul>
          </div>

          <div
            v-if="
              structuredPoints.topics.length === 0 &&
              structuredPoints.decisions.length === 0 &&
              structuredPoints.openIssues.length === 0
            "
            class="empty-mini"
          >
            暂无结构化 JSON 字段，请查看左侧完整 Markdown 纪要。
          </div>
        </div>

        <!-- 本场会议行动项待办清单 -->
        <div class="side-card actions-card">
          <div class="side-card-head">
            <span class="card-title">本场行动项待办 ({{ actions.length }})</span>
            <el-button
              v-hasPermi="['meeting:action:add']"
              type="primary"
              link
              icon="Plus"
              @click="openActionDialog()"
            >
              新增待办
            </el-button>
          </div>

          <!-- 快速行内新增条 -->
          <div class="quick-add-row">
            <el-input
              v-model="quickTaskTitle"
              size="small"
              placeholder="输入待办标题回车快速添加..."
              @keyup.enter="handleQuickAddAction"
            />
            <el-input
              v-model="quickAssignee"
              size="small"
              placeholder="负责人"
              style="width: 82px"
              @keyup.enter="handleQuickAddAction"
            />
            <el-button
              type="primary"
              size="small"
              :loading="quickAdding"
              @click="handleQuickAddAction"
            >
              添加
            </el-button>
          </div>

          <div
            v-if="actions.length === 0"
            class="empty-mini"
          >
            暂无行动项待办，可在上方快速添加或重新生成纪要自动拆解。
          </div>

          <div
            v-else
            class="action-items-list"
          >
            <div
              v-for="item in actions"
              :key="item.actionId"
              class="action-item-row"
              :class="{ 'is-done': item.status === '2' }"
            >
              <div class="action-row-top">
                <el-checkbox
                  :model-value="item.status === '2'"
                  @change="(checked: unknown) => toggleActionDone(item, Boolean(checked))"
                >
                  <span class="action-title">{{ item.taskTitle }}</span>
                </el-checkbox>
                <el-tag
                  :type="priorityTagType(item.priority)"
                  size="small"
                  effect="light"
                >
                  {{ priorityLabel(item.priority) }}
                </el-tag>
              </div>

              <div class="action-row-meta">
                <span>负责人：{{ item.assigneeName || '待指派' }}</span>
                <span v-if="item.dueDate">截止：{{ item.dueDate }}</span>
                <el-tag
                  v-if="item.feishuTaskGuid"
                  type="success"
                  size="small"
                  effect="plain"
                >
                  飞书 {{ item.feishuTaskGuid }}
                </el-tag>
              </div>

              <div class="action-row-ops">
                <el-button
                  v-hasPermi="['meeting:feishu:push']"
                  link
                  type="success"
                  size="small"
                  :loading="syncingActionId === item.actionId"
                  @click="handleSyncSingleAction(item)"
                >
                  {{ item.feishuTaskGuid ? '重新同步飞书' : '同步飞书任务' }}
                </el-button>
                <el-button
                  v-hasPermi="['meeting:action:edit']"
                  link
                  type="primary"
                  size="small"
                  @click="openActionDialog(item)"
                >
                  编辑
                </el-button>
                <el-button
                  v-hasPermi="['meeting:action:remove']"
                  link
                  type="danger"
                  size="small"
                  @click="handleDeleteAction(item)"
                >
                  删除
                </el-button>
              </div>
            </div>
          </div>
        </div>
      </aside>
    </div>

    <!-- 一键同步飞书弹窗 -->
    <el-dialog
      v-model="feishuDialogOpen"
      title="一键同步到飞书"
      width="560px"
      append-to-body
    >
      <el-form
        :model="feishuForm"
        label-width="110px"
      >
        <el-form-item label="目标飞书群">
          <el-select
            v-model="feishuForm.feishuChatId"
            placeholder="选择接收群消息卡片的飞书群"
            filterable
            allow-create
            style="width: 100%"
          >
            <el-option
              v-for="chat in feishuChats"
              :key="chat.chatId"
              :label="`${chat.name} (${chat.chatId})`"
              :value="chat.chatId"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="同步内容">
          <div class="sync-checkboxes">
            <el-checkbox
              :model-value="feishuForm.syncDoc"
              @update:model-value="(val) => { feishuForm.syncDoc = Boolean(val) }"
            >
              创建/更新飞书云文档（Markdown 全文落盘）
            </el-checkbox>
            <el-checkbox
              :model-value="feishuForm.sendCard"
              @update:model-value="(val) => { feishuForm.sendCard = Boolean(val) }"
            >
              发送飞书群纪要交互卡片（附云文档直达链接）
            </el-checkbox>
            <el-checkbox
              :model-value="feishuForm.syncActions"
              @update:model-value="(val) => { feishuForm.syncActions = Boolean(val) }"
            >
              同步本场全部待办为飞书任务（共 {{ actions.length }} 条）
            </el-checkbox>
          </div>
        </el-form-item>
      </el-form>

      <!-- 同步完成后的丰富回执展示 -->
      <div
        v-if="lastPushResult"
        class="push-result-box"
      >
        <div class="push-result-head">
          <span>同步飞书成功</span>
        </div>
        <div class="push-result-item">
          <span class="k">飞书云文档链接：</span>
          <a
            v-if="lastPushResult.feishuDocUrl"
            :href="lastPushResult.feishuDocUrl"
            target="_blank"
            rel="noopener noreferrer"
          >
            {{ lastPushResult.feishuDocUrl }}
          </a>
          <span v-else>-</span>
        </div>
        <div class="push-result-item">
          <span class="k">群消息卡片 ID：</span>
          <code>{{ lastPushResult.feishuMsgId || '-' }}</code>
        </div>
        <div class="push-result-item">
          <span class="k">成功同步待办数：</span>
          <b>{{ lastPushResult.syncedActionCount }} 条</b>
        </div>
      </div>

      <template #footer>
        <el-button @click="feishuDialogOpen = false">关闭</el-button>
        <el-button
          type="success"
          icon="Promotion"
          :loading="pushingFeishu"
          @click="handlePushFeishu"
        >
          立即同步飞书
        </el-button>
      </template>
    </el-dialog>

    <!-- 新增/编辑待办弹窗 -->
    <el-dialog
      v-model="actionDialogOpen"
      :title="actionForm.actionId ? '编辑待办' : '新增待办'"
      width="500px"
      append-to-body
    >
      <el-form
        ref="actionFormRef"
        :model="actionForm"
        :rules="actionRules"
        label-width="88px"
      >
        <el-form-item
          label="待办标题"
          prop="taskTitle"
        >
          <el-input
            v-model="actionForm.taskTitle"
            placeholder="请输入待办内容"
          />
        </el-form-item>
        <el-form-item label="补充说明">
          <el-input
            v-model="actionForm.taskDetail"
            type="textarea"
            :rows="2"
            placeholder="验收标准或备注"
          />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="负责人">
              <el-input
                v-model="actionForm.assigneeName"
                placeholder="负责人姓名"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="截止日期">
              <el-date-picker
                v-model="actionForm.dueDate"
                type="date"
                value-format="YYYY-MM-DD"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="优先级">
              <el-select
                v-model="actionForm.priority"
                style="width: 100%"
              >
                <el-option
                  label="高"
                  value="1"
                />
                <el-option
                  label="中"
                  value="2"
                />
                <el-option
                  label="低"
                  value="3"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="状态">
              <el-select
                v-model="actionForm.status"
                style="width: 100%"
              >
                <el-option
                  label="待处理"
                  value="0"
                />
                <el-option
                  label="进行中"
                  value="1"
                />
                <el-option
                  label="已完成"
                  value="2"
                />
                <el-option
                  label="已取消"
                  value="3"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="actionDialogOpen = false">取消</el-button>
        <el-button
          type="primary"
          :loading="savingAction"
          @click="submitActionForm"
        >
          保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts" name="MeetingMinutes">
import { computed, onBeforeUnmount, onMounted, reactive, ref, useTemplateRef, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import DOMPurify from 'dompurify'
import { saveAs } from 'file-saver'
import modal from '@/plugins/modal'
import { parseTime } from '@/utils/ruoyi'
import {
  addMeetingAction,
  delMeetingAction,
  exportMeetingMinutes,
  generateMeetingMinutes,
  getMeeting,
  getMeetingMinutes,
  listFeishuChats,
  listMeetingActions,
  pushMinutesToFeishu,
  syncActionToFeishu,
  unwrapListResponse,
  updateMeetingAction,
  updateMeetingMinutes,
  type ActionForm,
  type ActionItem,
  type ActionPriority,
  type FeishuChatItem,
  type MeetingItem,
  type MeetingMinutesDetail,
  type MeetingMinutesItem,
  type MinutesStructuredJson,
  type PushFeishuRequest,
  type PushFeishuResult,
} from '@/api/meeting'

const route = useRoute()
const router = useRouter()
const actionFormRef = useTemplateRef<FormInstance>('actionFormRef')

const meetingId = computed(() => Number(route.params.meetingId || 0))
const loading = ref(false)
const generating = ref(false)
const backgroundGenerating = ref(false)
let pollTimer: number | null = null
const saving = ref(false)
const exporting = ref(false)
const pushingFeishu = ref(false)
const quickAdding = ref(false)
const savingAction = ref(false)
const syncingActionId = ref<number | null>(null)

const meeting = ref<MeetingItem | null>(null)
const needsMinutesRegenerate = ref(false)
const minutesSyncHint = ref('')
const versions = ref<MeetingMinutesItem[]>([])
const selectedMinutesId = ref<number | undefined>(undefined)
const editableMd = ref('')
const editorMode = ref<'preview' | 'split' | 'edit'>('preview')
const actions = ref<ActionItem[]>([])
const feishuChats = ref<FeishuChatItem[]>([])

const quickTaskTitle = ref('')
const quickAssignee = ref('')

const feishuDialogOpen = ref(false)
const lastPushResult = ref<PushFeishuResult | null>(null)
const feishuForm = reactive<PushFeishuRequest>({
  feishuChatId: '',
  syncDoc: true,
  sendCard: true,
  syncActions: true,
})

const actionDialogOpen = ref(false)
const actionForm = reactive<ActionForm>({
  actionId: undefined,
  meetingId: 0,
  minutesId: null,
  taskTitle: '',
  taskDetail: '',
  assigneeName: '',
  priority: '2',
  dueDate: null,
  status: '0',
})

const actionRules: FormRules<ActionForm> = {
  taskTitle: [{ required: true, message: '请输入待办标题', trigger: 'blur' }],
}

const currentMinutes = computed<MeetingMinutesItem | null>(() => {
  if (versions.value.length === 0) return null
  return (
    versions.value.find((v) => v.minutesId === selectedMinutesId.value) ?? versions.value[0] ?? null
  )
})

const maxVersion = computed(() =>
  versions.value.reduce((acc, item) => Math.max(acc, item.version || 0), 0)
)

const isDirty = computed(() => {
  if (!currentMinutes.value) return false
  return editableMd.value !== (currentMinutes.value.summaryMd || '')
})

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function renderInlineMarkdown(line: string): string {
  let s = escapeHtml(line)
  s = s.replace(/`([^`]+)`/g, '<code>$1</code>')
  s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
  s = s.replace(/\*([^*]+)\*/g, '<em>$1</em>')
  s = s.replace(
    /\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
    '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>'
  )
  return s
}

function renderMarkdownToHtml(md: string): string {
  const lines = (md || '').replace(/\r\n/g, '\n').split('\n')
  const htmlParts: string[] = []
  let inUl = false
  let inOl = false
  let inCode = false
  let codeLines: string[] = []

  const closeLists = () => {
    if (inUl) {
      htmlParts.push('</ul>')
      inUl = false
    }
    if (inOl) {
      htmlParts.push('</ol>')
      inOl = false
    }
  }

  for (let i = 0; i < lines.length; i++) {
    const rawLine = lines[i]
    const trimmed = rawLine.trim()

    if (trimmed.startsWith('```')) {
      closeLists()
      if (!inCode) {
        inCode = true
        codeLines = []
      } else {
        htmlParts.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
        inCode = false
      }
      continue
    }

    if (inCode) {
      codeLines.push(rawLine)
      continue
    }

    if (!trimmed) {
      closeLists()
      continue
    }

    // Markdown 表格简单渲染
    if (
      trimmed.startsWith('|') &&
      i + 1 < lines.length &&
      /^\|\s*[-:]+/.test(lines[i + 1].trim())
    ) {
      closeLists()
      const headers = trimmed
        .split('|')
        .slice(1, -1)
        .map((c) => `<th>${renderInlineMarkdown(c.trim())}</th>`)
        .join('')
      i++ // skip separator line
      const bodyRows: string[] = []
      while (i + 1 < lines.length && lines[i + 1].trim().startsWith('|')) {
        i++
        const cells = lines[i]
          .trim()
          .split('|')
          .slice(1, -1)
          .map((c) => `<td>${renderInlineMarkdown(c.trim())}</td>`)
          .join('')
        bodyRows.push(`<tr>${cells}</tr>`)
      }
      htmlParts.push(
        `<div class="md-table-wrap"><table><thead><tr>${headers}</tr></thead><tbody>${bodyRows.join('')}</tbody></table></div>`
      )
      continue
    }

    if (/^---+$/.test(trimmed)) {
      closeLists()
      htmlParts.push('<hr />')
      continue
    }

    const headingMatch = trimmed.match(/^(#{1,4})\s+(.+)$/)
    if (headingMatch) {
      closeLists()
      const level = headingMatch[1].length
      htmlParts.push(`<h${level}>${renderInlineMarkdown(headingMatch[2])}</h${level}>`)
      continue
    }

    if (trimmed.startsWith('> ')) {
      closeLists()
      htmlParts.push(`<blockquote>${renderInlineMarkdown(trimmed.slice(2))}</blockquote>`)
      continue
    }

    const ulMatch = trimmed.match(/^[-*+]\s+(.+)$/)
    if (ulMatch) {
      if (inOl) {
        htmlParts.push('</ol>')
        inOl = false
      }
      if (!inUl) {
        htmlParts.push('<ul>')
        inUl = true
      }
      htmlParts.push(`<li>${renderInlineMarkdown(ulMatch[1])}</li>`)
      continue
    }

    const olMatch = trimmed.match(/^\d+\.\s+(.+)$/)
    if (olMatch) {
      if (inUl) {
        htmlParts.push('</ul>')
        inUl = false
      }
      if (!inOl) {
        htmlParts.push('<ol>')
        inOl = true
      }
      htmlParts.push(`<li>${renderInlineMarkdown(olMatch[1])}</li>`)
      continue
    }

    closeLists()
    htmlParts.push(`<p>${renderInlineMarkdown(trimmed)}</p>`)
  }

  closeLists()
  if (inCode) {
    htmlParts.push(`<pre><code>${escapeHtml(codeLines.join('\n'))}</code></pre>`)
  }
  return DOMPurify.sanitize(htmlParts.join('\n'))
}

const renderedMarkdownHtml = computed(() => renderMarkdownToHtml(editableMd.value))

function normalizePointList(items: unknown): string[] {
  if (!Array.isArray(items)) return []
  return items
    .map((item) => {
      if (typeof item === 'string') return item
      if (item && typeof item === 'object') {
        const obj = item as Record<string, unknown>
        const title = String(obj.title ?? obj.topic ?? '').trim()
        const detail = String(obj.summary ?? obj.conclusion ?? obj.detail ?? '').trim()
        if (title && detail) return `${title}：${detail}`
        return title || detail || JSON.stringify(obj)
      }
      return String(item)
    })
    .filter(Boolean)
}

const structuredPoints = computed(() => {
  const raw = currentMinutes.value?.structuredJson
  let parsed: MinutesStructuredJson = {}
  if (typeof raw === 'string') {
    try {
      parsed = JSON.parse(raw) as MinutesStructuredJson
    } catch {
      parsed = {}
    }
  } else if (raw && typeof raw === 'object') {
    parsed = raw
  }

  const participants = Array.isArray(parsed.participants)
    ? parsed.participants.map((p) => String(p))
    : []
  const topics = normalizePointList(parsed.topics)
  const decisions = normalizePointList(parsed.decisions)
  const openIssues = [
    ...normalizePointList(parsed.openIssues),
    ...normalizePointList(parsed.divergences),
    ...normalizePointList(parsed.risks),
  ]

  return { participants, topics, decisions, openIssues }
})

function priorityLabel(priority: ActionPriority): string {
  return priority === '1' ? '高' : priority === '3' ? '低' : '中'
}

function priorityTagType(priority: ActionPriority): 'danger' | 'warning' | 'info' {
  return priority === '1' ? 'danger' : priority === '3' ? 'info' : 'warning'
}

function formatDateTime(val?: string | null): string {
  if (!val) return '-'
  return parseTime(val, '{y}-{m}-{d} {h}:{i}') || val
}

function shortTime(val?: string | null): string {
  if (!val) return ''
  return parseTime(val, '{m}-{d} {h}:{i}') || val
}

async function loadAll() {
  if (!meetingId.value) return
  loading.value = true
  try {
    const [meetingRes, minutesRes, actionsRes] = await Promise.all([
      getMeeting(meetingId.value).catch(() => null),
      getMeetingMinutes(meetingId.value).catch(() => null),
      listMeetingActions({ meetingId: meetingId.value, pageNum: 1, pageSize: 100 }).catch(
        () => null
      ),
    ])

    if (meetingRes?.data) {
      meeting.value = meetingRes.data
    }

    const rawData = minutesRes?.data
    let versionList: MeetingMinutesItem[] = []
    let isBgGenerating = false
    if (Array.isArray(rawData)) {
      versionList = rawData
      needsMinutesRegenerate.value = false
      minutesSyncHint.value = ''
    } else if (rawData && typeof rawData === 'object') {
      const detail = rawData as MeetingMinutesDetail
      isBgGenerating = Boolean(detail.generating)
      needsMinutesRegenerate.value = Boolean(detail.needsMinutesRegenerate)
      minutesSyncHint.value = detail.minutesSyncHint || ''
      if (detail.meeting) meeting.value = detail.meeting
      if (Array.isArray(detail.versions) && detail.versions.length > 0) {
        versionList = detail.versions
      } else if (detail.latest) {
        versionList = [detail.latest]
      }
      if (Array.isArray(detail.actions) && !actionsRes?.rows) {
        actions.value = detail.actions
      }
    }
    backgroundGenerating.value = isBgGenerating
    if (isBgGenerating && pollTimer === null) {
      pollTimer = window.setInterval(() => {
        void loadAll()
      }, 2500)
    } else if (!isBgGenerating && pollTimer !== null) {
      window.clearInterval(pollTimer)
      pollTimer = null
    }

    versionList.sort((a, b) => (b.version || 0) - (a.version || 0))
    versions.value = versionList

    if (versionList.length > 0) {
      const keepExisting = versionList.find((v) => v.minutesId === selectedMinutesId.value)
      const active = keepExisting ?? versionList[0]
      selectedMinutesId.value = active.minutesId
      editableMd.value = active.summaryMd || ''
    } else {
      selectedMinutesId.value = undefined
      editableMd.value = ''
    }

    if (actionsRes?.rows) {
      actions.value = actionsRes.rows
    }
  } finally {
    loading.value = false
  }
}

async function loadChats() {
  try {
    const res = await listFeishuChats()
    feishuChats.value = unwrapListResponse(res)
  } catch {
    feishuChats.value = []
  }
}

function handleVersionChange(minutesId: number) {
  const target = versions.value.find((v) => v.minutesId === minutesId)
  if (target) {
    editableMd.value = target.summaryMd || ''
  }
}

async function handleGenerate() {
  generating.value = true
  try {
    const res = await generateMeetingMinutes(meetingId.value)
    if (res.data?.minutesId) {
      selectedMinutesId.value = res.data.minutesId
    }
    modal.msgSuccess('已基于最新逐字稿与观点生成新版会议纪要')
    await loadAll()
  } finally {
    generating.value = false
  }
}

async function handleSave(createNewVersion: boolean) {
  if (!currentMinutes.value) return
  saving.value = true
  try {
    const res = await updateMeetingMinutes(currentMinutes.value.minutesId, {
      summaryMd: editableMd.value,
      createNewVersion,
    })
    if (res.data?.minutesId) {
      selectedMinutesId.value = res.data.minutesId
    }
    modal.msgSuccess(createNewVersion ? '已另存为新版本' : '纪要已保存')
    await loadAll()
  } finally {
    saving.value = false
  }
}

async function handleExport() {
  if (!currentMinutes.value) return
  exporting.value = true
  const filename = `${meeting.value?.title || '会议纪要'}_v${currentMinutes.value.version}.md`
  try {
    const blob = await exportMeetingMinutes(currentMinutes.value.minutesId)
    if (blob && blob.size > 0) {
      saveAs(blob, filename)
    } else {
      saveAs(new Blob([editableMd.value], { type: 'text/markdown;charset=utf-8' }), filename)
    }
    modal.msgSuccess('Markdown 纪要已开始下载')
  } catch {
    saveAs(new Blob([editableMd.value], { type: 'text/markdown;charset=utf-8' }), filename)
  } finally {
    exporting.value = false
  }
}

function openFeishuDialog() {
  lastPushResult.value = null
  feishuForm.feishuChatId =
    meeting.value?.feishuChatId || feishuChats.value[0]?.chatId || 'oc_demo_product_group'
  feishuForm.syncDoc = true
  feishuForm.sendCard = true
  feishuForm.syncActions = true
  feishuDialogOpen.value = true
}

async function handlePushFeishu() {
  if (!currentMinutes.value) return
  if (!feishuForm.feishuChatId) {
    modal.msgWarning('请先选择或输入目标飞书群 ID')
    return
  }
  pushingFeishu.value = true
  try {
    const res = await pushMinutesToFeishu(currentMinutes.value.minutesId, { ...feishuForm })
    lastPushResult.value = res.data
    modal.msgSuccess('同步飞书成功！')
    await loadAll()
  } finally {
    pushingFeishu.value = false
  }
}

async function handleQuickAddAction() {
  const title = quickTaskTitle.value.trim()
  if (!title) return
  quickAdding.value = true
  try {
    await addMeetingAction({
      meetingId: meetingId.value,
      minutesId: currentMinutes.value?.minutesId ?? null,
      taskTitle: title,
      taskDetail: '',
      assigneeName: quickAssignee.value.trim(),
      priority: '2',
      dueDate: null,
      status: '0',
    })
    quickTaskTitle.value = ''
    quickAssignee.value = ''
    modal.msgSuccess('已添加待办')
    await loadAll()
  } finally {
    quickAdding.value = false
  }
}

function openActionDialog(item?: ActionItem) {
  if (item) {
    Object.assign(actionForm, {
      actionId: item.actionId,
      meetingId: item.meetingId,
      minutesId: item.minutesId ?? currentMinutes.value?.minutesId ?? null,
      taskTitle: item.taskTitle,
      taskDetail: item.taskDetail ?? '',
      assigneeName: item.assigneeName ?? '',
      priority: item.priority || '2',
      dueDate: item.dueDate ?? null,
      status: item.status || '0',
    })
  } else {
    Object.assign(actionForm, {
      actionId: undefined,
      meetingId: meetingId.value,
      minutesId: currentMinutes.value?.minutesId ?? null,
      taskTitle: '',
      taskDetail: '',
      assigneeName: '',
      priority: '2',
      dueDate: null,
      status: '0',
    })
  }
  actionDialogOpen.value = true
}

async function submitActionForm() {
  if (!actionFormRef.value) return
  const valid = await actionFormRef.value.validate().catch(() => false)
  if (!valid) return

  savingAction.value = true
  try {
    if (actionForm.actionId) {
      await updateMeetingAction({ ...actionForm })
      modal.msgSuccess('待办已更新')
    } else {
      await addMeetingAction({ ...actionForm })
      modal.msgSuccess('待办已新增')
    }
    actionDialogOpen.value = false
    await loadAll()
  } finally {
    savingAction.value = false
  }
}

async function toggleActionDone(item: ActionItem, done: boolean) {
  const nextStatus = done ? '2' : '0'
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
}

async function handleSyncSingleAction(item: ActionItem) {
  syncingActionId.value = item.actionId
  try {
    const res = await syncActionToFeishu(item.actionId)
    item.feishuTaskGuid = res.data?.feishuTaskGuid || item.feishuTaskGuid
    modal.msgSuccess(`飞书任务同步成功：${item.feishuTaskGuid}`)
  } finally {
    syncingActionId.value = null
  }
}

function handleDeleteAction(item: ActionItem) {
  modal
    .confirm(`确定删除待办“${item.taskTitle}”吗？`)
    .then(() => delMeetingAction(item.actionId))
    .then(() => {
      modal.msgSuccess('已删除')
      loadAll()
    })
    .catch(() => {})
}

function goBackList() {
  router.push('/meeting/list')
}

onBeforeUnmount(() => {
  if (pollTimer !== null) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
})

function goMeetingRoom() {
  router.push(`/meeting/room/${meetingId.value}`)
}

watch(meetingId, () => {
  loadAll()
})

onMounted(() => {
  loadAll()
  loadChats()
})
</script>

<style scoped lang="scss">
.meeting-minutes-page {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.minutes-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding: 14px 18px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
}

.toolbar-left {
  display: flex;
  align-items: center;
  gap: 14px;
}

.meeting-heading {
  display: flex;
  flex-direction: column;
  gap: 3px;

  .heading-top {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .meeting-title {
    margin: 0;
    font-size: 18px;
    font-weight: 700;
    color: #0f172a;
  }

  .meeting-sub {
    font-size: 12px;
    color: #64748b;
  }
}

.toolbar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.feishu-btn {
  font-weight: 600;
}

.empty-panel {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 48px 0;
}

.minutes-body {
  display: grid;
  grid-template-columns: minmax(0, 1.45fr) minmax(340px, 0.95fr);
  gap: 14px;
  align-items: start;
}

.editor-panel {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}

.panel-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 16px;
  border-bottom: 1px solid #e2e8f0;
  background: #f8fafc;

  .panel-title {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }

  .dirty-dot {
    font-size: 11px;
    padding: 2px 8px;
    border-radius: 999px;
    background: #fef3c7;
    color: #b45309;
    font-weight: 600;
  }
}

.editor-workspace {
  min-height: 620px;

  &.mode-split {
    display: grid;
    grid-template-columns: 1fr 1fr;
  }
}

.md-source-pane {
  border-right: 1px solid #e2e8f0;

  :deep(.el-textarea__inner) {
    min-height: 620px !important;
    border: none;
    box-shadow: none;
    border-radius: 0;
    padding: 16px;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
    font-size: 13px;
    line-height: 1.7;
    color: #1e293b;
  }
}

.md-preview-pane {
  padding: 18px 22px;
  max-height: 760px;
  overflow-y: auto;
}

.markdown-body {
  font-size: 14px;
  line-height: 1.75;
  color: #1e293b;

  :deep(h1) {
    font-size: 22px;
    margin: 0 0 12px;
    padding-bottom: 8px;
    border-bottom: 1px solid #e2e8f0;
    color: #0f172a;
  }

  :deep(h2) {
    font-size: 17px;
    margin: 18px 0 8px;
    color: #0f172a;
  }

  :deep(h3) {
    font-size: 15px;
    margin: 14px 0 6px;
    color: #1e293b;
  }

  :deep(p) {
    margin: 8px 0;
  }

  :deep(ul),
  :deep(ol) {
    padding-left: 20px;
    margin: 8px 0;
  }

  :deep(li) {
    margin: 4px 0;
  }

  :deep(blockquote) {
    margin: 10px 0;
    padding: 8px 14px;
    border-left: 3px solid #0ea5e9;
    background: #f8fafc;
    color: #475569;
    border-radius: 0 6px 6px 0;
  }

  :deep(code) {
    padding: 1px 5px;
    border-radius: 4px;
    background: #f1f5f9;
    font-size: 12px;
    color: #0f172a;
  }

  :deep(pre) {
    padding: 12px;
    border-radius: 8px;
    background: #0f172a;
    color: #e2e8f0;
    overflow-x: auto;
    code {
      background: transparent;
      color: inherit;
    }
  }

  :deep(.md-table-wrap) {
    overflow-x: auto;
    margin: 10px 0;
  }

  :deep(table) {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
    th,
    td {
      border: 1px solid #e2e8f0;
      padding: 6px 10px;
      text-align: left;
    }
    th {
      background: #f8fafc;
      font-weight: 600;
    }
  }
}

.side-column {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.side-card {
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 12px;
  padding: 14px 16px;
}

.side-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10px;

  .card-title {
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }
}

.feishu-receipt-card {
  background: linear-gradient(135deg, #ecfdf5 0%, #f0f9ff 100%);
  border-color: #86efac;
}

.receipt-rows {
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 12px;
  color: #334155;

  .receipt-row {
    display: flex;
    align-items: baseline;
    gap: 4px;
    word-break: break-all;
  }

  .receipt-label {
    flex-shrink: 0;
    color: #64748b;
  }

  .receipt-link {
    color: #0284c7;
    text-decoration: underline;
  }

  .receipt-code {
    background: rgba(255, 255, 255, 0.8);
    padding: 1px 6px;
    border-radius: 4px;
    font-size: 11px;
  }
}

.point-section {
  margin-bottom: 10px;
  &:last-child {
    margin-bottom: 0;
  }

  .point-label {
    font-size: 12px;
    font-weight: 700;
    color: #334155;
    margin-bottom: 5px;
    &.is-success {
      color: #047857;
    }
    &.is-warn {
      color: #c2410c;
    }
  }

  .tag-list {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .point-list {
    margin: 0;
    padding-left: 18px;
    font-size: 13px;
    color: #334155;
    line-height: 1.6;
    li {
      margin-bottom: 3px;
    }
  }
}

.quick-add-row {
  display: flex;
  gap: 6px;
  margin-bottom: 12px;
}

.action-items-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
  max-height: 440px;
  overflow-y: auto;
}

.action-item-row {
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  display: flex;
  flex-direction: column;
  gap: 6px;

  &.is-done {
    opacity: 0.72;
    .action-title {
      text-decoration: line-through;
      color: #94a3b8;
    }
  }

  .action-row-top {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 8px;
  }

  .action-title {
    font-size: 13px;
    font-weight: 600;
    color: #0f172a;
    white-space: normal;
  }

  .action-row-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 10px;
    font-size: 12px;
    color: #64748b;
  }

  .action-row-ops {
    display: flex;
    align-items: center;
    justify-content: flex-end;
    gap: 8px;
    border-top: 1px dashed #e2e8f0;
    padding-top: 5px;
  }
}

.empty-mini {
  font-size: 12px;
  color: #94a3b8;
  text-align: center;
  padding: 16px 8px;
}

.sync-checkboxes {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.push-result-box {
  margin-top: 12px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #ecfdf5;
  border: 1px solid #6ee7b7;
  display: flex;
  flex-direction: column;
  gap: 6px;
  font-size: 13px;
  color: #065f46;

  .push-result-head {
    font-weight: 700;
    margin-bottom: 2px;
  }

  .push-result-item {
    display: flex;
    gap: 6px;
    word-break: break-all;
    .k {
      flex-shrink: 0;
      color: #047857;
    }
    a {
      color: #0284c7;
      text-decoration: underline;
    }
    code {
      background: rgba(255, 255, 255, 0.85);
      padding: 1px 6px;
      border-radius: 4px;
    }
  }
}

.stale-alert-actions {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
  margin-top: 4px;
}

@media (max-width: 1100px) {
  .minutes-body {
    grid-template-columns: 1fr;
  }
}
</style>
