<template>
  <div class="app-container meeting-action-page">
    <!-- 搜索筛选 -->
    <el-form
      v-show="showSearch"
      ref="queryRef"
      :model="queryParams"
      :inline="true"
      class="search-bar"
    >
      <el-form-item
        label="待办标题"
        prop="taskTitle"
      >
        <el-input
          v-model="queryParams.taskTitle"
          placeholder="搜索任务内容"
          clearable
          style="width: 190px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item
        label="负责人"
        prop="assigneeName"
      >
        <el-input
          v-model="queryParams.assigneeName"
          placeholder="输入负责人姓名"
          clearable
          style="width: 150px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item
        label="优先级"
        prop="priority"
      >
        <el-select
          v-model="queryParams.priority"
          placeholder="全部优先级"
          clearable
          style="width: 130px"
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
      <el-form-item
        label="状态"
        prop="status"
      >
        <el-select
          v-model="queryParams.status"
          placeholder="全部状态"
          clearable
          style="width: 130px"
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
      <el-form-item
        label="查看范围"
        prop="scope"
      >
        <el-select
          v-model="queryParams.scope"
          style="width: 140px"
          @change="handleQuery"
        >
          <el-option
            label="全部可见"
            value="all"
          />
          <el-option
            label="仅指派给我"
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

    <!-- 操作栏 -->
    <el-row
      :gutter="10"
      class="mb8"
    >
      <el-col :span="1.5">
        <el-button
          v-hasPermi="['meeting:action:add']"
          type="primary"
          icon="Plus"
          @click="handleAdd"
        >
          新增待办
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
          v-hasPermi="['meeting:action:remove']"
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

    <!-- 待办列表 -->
    <el-table
      v-loading="loading"
      :data="tableRows"
      border
      stripe
      :span-method="spanMethod"
      :row-class-name="rowClassName"
      @selection-change="handleSelectionChange"
    >
      <el-table-column
        type="selection"
        width="46"
        align="center"
      />
      <el-table-column
        label="ID"
        prop="actionId"
        width="75"
        align="center"
      >
        <template #default="{ row }">
          <div
            v-if="row.isGroupHeader"
            class="group-header"
          >
            <el-button
              link
              type="primary"
              @click="goMeetingMinutes(row.meetingId)"
            >
              {{ row.groupTitle }}
            </el-button>
            <el-tag
              size="small"
              type="info"
              effect="plain"
            >
              共 {{ row.groupCount }} 项
            </el-tag>
            <el-tag
              size="small"
              type="success"
              effect="plain"
            >
              已完成 {{ row.groupDone }}
            </el-tag>
          </div>
          <span v-else>{{ row.actionId }}</span>
        </template>
      </el-table-column>
      <el-table-column
        label="待办事项"
        min-width="230"
        show-overflow-tooltip
      >
        <template #default="{ row }">
          <div class="task-cell">
            <span
              class="task-title"
              :class="{ 'is-done': row.status === '2' }"
            >
              {{ row.taskTitle }}
            </span>
            <span
              v-if="row.taskDetail"
              class="task-detail"
            >
              {{ row.taskDetail }}
            </span>
          </div>
        </template>
      </el-table-column>
      <el-table-column
        label="负责人"
        prop="assigneeName"
        width="110"
        align="center"
      >
        <template #default="{ row }">
          <span>{{ row.assigneeName || '待指派' }}</span>
        </template>
      </el-table-column>
      <el-table-column
        label="优先级"
        prop="priority"
        width="90"
        align="center"
      >
        <template #default="{ row }">
          <el-tag
            :type="priorityTagType(row.priority)"
            size="small"
          >
            {{ priorityLabel(row.priority) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="截止日期"
        prop="dueDate"
        width="120"
        align="center"
      >
        <template #default="{ row }">
          <span>{{ row.dueDate || '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column
        label="状态"
        prop="status"
        width="105"
        align="center"
      >
        <template #default="{ row }">
          <el-tag
            :type="statusTagType(row.status)"
            effect="light"
            size="small"
          >
            {{ statusLabel(row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column
        label="操作"
        width="240"
        align="center"
      >
        <template #default="{ row }">
          <div class="op-cell">
            <el-button
              v-if="row.status !== '2'"
              v-hasPermi="['meeting:action:edit']"
              link
              type="success"
              icon="Check"
              @click="markDone(row as ActionItem)"
            >
              完成
            </el-button>
            <el-button
              v-hasPermi="['meeting:action:edit']"
              link
              type="primary"
              icon="Edit"
              @click="handleUpdate(row as ActionItem)"
            >
              编辑
            </el-button>
            <el-button
              v-hasPermi="['meeting:action:remove']"
              link
              type="danger"
              icon="Delete"
              @click="handleDelete(row as ActionItem)"
            >
              删除
            </el-button>
          </div>
        </template>
      </el-table-column>
    </el-table>

    <div
      v-show="meetingGroups.length > 0"
      class="group-pagination"
    >
      <span class="group-pagination__summary">
        共 {{ meetingGroups.length }} 个会议 · {{ total }} 条待办
      </span>
      <el-pagination
        v-model:current-page="groupPage"
        :page-size="GROUPS_PER_PAGE"
        :total="meetingGroups.length"
        layout="prev, pager, next"
        background
      />
    </div>

    <!-- 新增 / 编辑待办弹窗 -->
    <el-dialog
      v-model="dialogOpen"
      :title="dialogTitle"
      width="560px"
      append-to-body
      destroy-on-close
    >
      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="96px"
      >
        <el-form-item
          label="所属会议"
          prop="meetingId"
        >
          <el-select
            v-model="form.meetingId"
            placeholder="请选择关联会议"
            filterable
            style="width: 100%"
          >
            <el-option
              v-for="m in meetingOptions"
              :key="m.meetingId"
              :label="`#${m.meetingId} ${m.title}`"
              :value="m.meetingId"
            />
          </el-select>
        </el-form-item>
        <el-form-item
          label="待办标题"
          prop="taskTitle"
        >
          <el-input
            v-model="form.taskTitle"
            placeholder="例如：输出 Q2 预算压降方案并提交财务复核"
            maxlength="255"
          />
        </el-form-item>
        <el-form-item
          label="补充说明"
          prop="taskDetail"
        >
          <el-input
            v-model="form.taskDetail"
            type="textarea"
            :rows="3"
            placeholder="填写验收标准或背景说明"
          />
        </el-form-item>
        <el-row :gutter="14">
          <el-col :span="12">
            <el-form-item
              label="负责人"
              prop="assigneeName"
            >
              <el-input
                v-model="form.assigneeName"
                placeholder="例如：张三"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item
              label="截止日期"
              prop="dueDate"
            >
              <el-date-picker
                v-model="form.dueDate"
                type="date"
                value-format="YYYY-MM-DD"
                placeholder="选择日期"
                style="width: 100%"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="14">
          <el-col :span="12">
            <el-form-item
              label="优先级"
              prop="priority"
            >
              <el-select
                v-model="form.priority"
                style="width: 100%"
              >
                <el-option
                  label="高优先级"
                  value="1"
                />
                <el-option
                  label="中优先级"
                  value="2"
                />
                <el-option
                  label="低优先级"
                  value="3"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item
              label="状态"
              prop="status"
            >
              <el-select
                v-model="form.status"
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
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button
          type="primary"
          :loading="submitting"
          @click="submitForm"
        >
          保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts" name="MeetingAction">
import { computed, onMounted, reactive, ref, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import type { FormInstance, FormRules } from 'element-plus'
import modal from '@/plugins/modal'
import {
  addMeetingAction,
  delMeetingAction,
  listMeetingActions,
  listMeetings,
  updateMeetingAction,
  type ActionForm,
  type ActionItem,
  type ActionPriority,
  type ActionQuery,
  type ActionStatus,
  type MeetingItem,
  type MeetingScope,
} from '@/api/meeting'

const router = useRouter()
const queryRef = useTemplateRef<FormInstance>('queryRef')
const formRef = useTemplateRef<FormInstance>('formRef')

const loading = ref(false)
const submitting = ref(false)
const showSearch = ref(true)
const dialogOpen = ref(false)
const dialogTitle = ref('新增待办')
const total = ref(0)
const actionList = ref<ActionItem[]>([])
const meetingOptions = ref<MeetingItem[]>([])
const selectedIds = ref<number[]>([])
const multiple = ref(true)
const groupPage = ref(1)

// 一次性拉取全部待办后按会议归集，避免同一会议的待办被分页拆散
const FETCH_PAGE_SIZE = 200
// 分页以「会议」为单位，保证每个会议的待办完整展示
const GROUPS_PER_PAGE = 10

const queryParams = reactive<ActionQuery & { scope: MeetingScope }>({
  taskTitle: undefined,
  assigneeName: undefined,
  priority: '',
  status: '',
  scope: 'all',
})

const createDefaultForm = (): ActionForm => ({
  actionId: undefined,
  meetingId: meetingOptions.value[0]?.meetingId ?? 1001,
  taskTitle: '',
  taskDetail: '',
  assigneeName: '',
  priority: '2',
  dueDate: null,
  status: '0',
})

const form = reactive<ActionForm>(createDefaultForm())

const rules: FormRules<ActionForm> = {
  meetingId: [{ required: true, message: '请选择关联会议', trigger: 'change' }],
  taskTitle: [{ required: true, message: '请输入待办标题', trigger: 'blur' }],
}

function priorityLabel(priority: ActionPriority): string {
  const map: Record<ActionPriority, string> = { '1': '高', '2': '中', '3': '低' }
  return map[priority] ?? '中'
}

function priorityTagType(priority: ActionPriority): 'danger' | 'warning' | 'info' {
  const map: Record<ActionPriority, 'danger' | 'warning' | 'info'> = {
    '1': 'danger',
    '2': 'warning',
    '3': 'info',
  }
  return map[priority] ?? 'warning'
}

function statusLabel(status: ActionStatus): string {
  const map: Record<ActionStatus, string> = {
    '0': '待处理',
    '1': '进行中',
    '2': '已完成',
    '3': '已取消',
  }
  return map[status] ?? '待处理'
}

function statusTagType(status: ActionStatus): 'warning' | 'primary' | 'success' | 'info' {
  const map: Record<ActionStatus, 'warning' | 'primary' | 'success' | 'info'> = {
    '0': 'warning',
    '1': 'primary',
    '2': 'success',
    '3': 'info',
  }
  return map[status] ?? 'warning'
}

type ActionTableRow = ActionItem & {
  isGroupHeader?: boolean
  groupTitle?: string
  groupCount?: number
  groupDone?: number
}

// 表格列数：选择 + ID + 待办事项 + 负责人 + 优先级 + 截止日期 + 状态 + 操作
const TABLE_COLUMN_COUNT = 8

interface ActionGroup {
  meetingId: number
  title: string
  items: ActionItem[]
}

// 按会议归集：同一个会议的全部待办放进同一组
const meetingGroups = computed<ActionGroup[]>(() => {
  const groups = new Map<number, ActionGroup>()
  for (const item of actionList.value) {
    const existing = groups.get(item.meetingId)
    if (existing) {
      existing.items.push(item)
      continue
    }
    groups.set(item.meetingId, {
      meetingId: item.meetingId,
      title: item.meetingTitle || `会议 #${item.meetingId}`,
      items: [item],
    })
  }
  return [...groups.values()]
})

// 当前页展示的会议分组
const pagedGroups = computed<ActionGroup[]>(() => {
  const start = (groupPage.value - 1) * GROUPS_PER_PAGE
  return meetingGroups.value.slice(start, start + GROUPS_PER_PAGE)
})

// 表格数据：每个会议先插入一行组标题，再跟该会议的全部待办
const tableRows = computed<ActionTableRow[]>(() => {
  const rows: ActionTableRow[] = []
  for (const group of pagedGroups.value) {
    rows.push({
      actionId: 0,
      meetingId: group.meetingId,
      taskTitle: '',
      priority: '2',
      status: '0',
      isGroupHeader: true,
      groupTitle: group.title,
      groupCount: group.items.length,
      groupDone: group.items.filter((item) => item.status === '2').length,
    })
    rows.push(...group.items)
  }
  return rows
})

function spanMethod({ row, columnIndex }: { row: ActionTableRow; columnIndex: number }) {
  if (!row.isGroupHeader) {
    return { rowspan: 1, colspan: 1 }
  }
  // 组标题行：隐藏选择列，其余列合并成一格显示会议信息
  if (columnIndex === 0) {
    return { rowspan: 0, colspan: 0 }
  }
  return columnIndex === 1
    ? { rowspan: 1, colspan: TABLE_COLUMN_COUNT - 1 }
    : { rowspan: 0, colspan: 0 }
}

function rowClassName({ row }: { row: ActionTableRow }) {
  return row.isGroupHeader ? 'meeting-group-row' : ''
}

async function getList() {
  loading.value = true
  try {
    // 分页拉取全量待办，保证按会议归集时不会漏掉跨页的记录
    const rows: ActionItem[] = []
    let pageNum = 1
    let totalCount = 0
    for (;;) {
      const res = await listMeetingActions({
        ...queryParams,
        pageNum,
        pageSize: FETCH_PAGE_SIZE,
        priority: queryParams.priority || undefined,
        status: queryParams.status || undefined,
        scope: queryParams.scope,
      })
      const pageRows = res.rows ?? []
      rows.push(...pageRows)
      totalCount = res.total ?? rows.length
      if (pageRows.length === 0 || rows.length >= totalCount) break
      pageNum += 1
    }
    actionList.value = rows
    total.value = totalCount
    groupPage.value = 1
  } finally {
    loading.value = false
  }
}

async function loadMeetingOptions() {
  try {
    const res = await listMeetings({ pageNum: 1, pageSize: 100 })
    meetingOptions.value = res.rows ?? []
  } catch {
    meetingOptions.value = []
  }
}

function handleQuery() {
  groupPage.value = 1
  getList()
}

function resetQuery() {
  queryRef.value?.resetFields()
  queryParams.taskTitle = undefined
  queryParams.assigneeName = undefined
  queryParams.priority = ''
  queryParams.status = ''
  queryParams.scope = 'all'
  handleQuery()
}

function handleSelectionChange(selection: ActionItem[]) {
  selectedIds.value = selection.map((item) => item.actionId)
  multiple.value = selection.length === 0
}

function handleAdd() {
  Object.assign(form, createDefaultForm())
  dialogTitle.value = '新增会议待办'
  dialogOpen.value = true
}

function handleUpdate(row: ActionItem) {
  Object.assign(form, {
    actionId: row.actionId,
    meetingId: row.meetingId,
    minutesId: row.minutesId ?? null,
    taskTitle: row.taskTitle,
    taskDetail: row.taskDetail ?? '',
    assigneeName: row.assigneeName ?? '',
    priority: row.priority || '2',
    dueDate: row.dueDate ?? null,
    status: row.status || '0',
  })
  dialogTitle.value = '编辑会议待办'
  dialogOpen.value = true
}

async function submitForm() {
  if (!formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    if (form.actionId) {
      await updateMeetingAction(form)
      modal.msgSuccess('待办已更新')
    } else {
      await addMeetingAction(form)
      modal.msgSuccess('待办已创建')
    }
    dialogOpen.value = false
    await getList()
  } finally {
    submitting.value = false
  }
}

async function markDone(row: ActionItem) {
  await updateMeetingAction({
    actionId: row.actionId,
    meetingId: row.meetingId,
    minutesId: row.minutesId ?? null,
    taskTitle: row.taskTitle,
    taskDetail: row.taskDetail ?? '',
    assigneeName: row.assigneeName ?? '',
    priority: row.priority,
    dueDate: row.dueDate ?? null,
    status: '2',
  })
  modal.msgSuccess('已标记完成')
  getList()
}

function handleDelete(row?: ActionItem) {
  const ids = row ? [row.actionId] : selectedIds.value
  if (ids.length === 0) return
  modal
    .confirm(`确认删除选中的 ${ids.length} 条待办吗？`)
    .then(() => delMeetingAction(ids))
    .then(() => {
      modal.msgSuccess('删除成功')
      getList()
    })
    .catch(() => {})
}

function goMeetingMinutes(meetingId: number) {
  router.push(`/meeting/minutes/${meetingId}`)
}

onMounted(() => {
  getList()
  loadMeetingOptions()
})
</script>

<style scoped lang="scss">
.meeting-action-page {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.search-bar {
  padding: 14px 16px 0;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
}

.task-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;

  .task-title {
    font-weight: 600;
    color: #0f172a;
    &.is-done {
      text-decoration: line-through;
      color: #94a3b8;
    }
  }

  .task-detail {
    font-size: 12px;
    color: #64748b;
  }
}

.group-pagination {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 12px;

  &__summary {
    font-size: 13px;
    color: #64748b;
  }
}

.op-cell {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  white-space: nowrap;

  :deep(.el-button + .el-button) {
    margin-left: 0;
  }
}

.group-header {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  text-align: left;
}

:deep(.meeting-group-row) {
  td {
    background-color: #f1f5f9 !important;
  }
}
</style>
