<template>
  <div class="m-page wecom-book">
    <div class="book-head">
      <el-button
        link
        icon="ArrowLeft"
        class="book-back"
        @click="backHome"
      >
        返回首页
      </el-button>
      <h1 class="m-page-title">预定会议</h1>
      <p class="m-page-sub">填好时间与参会人，一键写进企微日程并提前敲门提醒</p>
    </div>

    <el-form
      label-position="top"
      class="book-form"
      @submit.prevent
    >
      <div class="m-card">
        <div class="m-card-title">
          <span>会议信息</span>
          <span class="m-tag">企微日程同步</span>
        </div>
        <el-form-item label="会议主题">
          <el-input
            v-model="form.title"
            maxlength="64"
            show-word-limit
            placeholder="例如：数据工程部周会"
          />
        </el-form-item>
        <el-form-item label="会议系列（系列键）">
          <el-input
            v-model="form.seriesKey"
            maxlength="64"
            placeholder="选填：同系列会议复用，会前提醒带出上期遗留待办"
          />
        </el-form-item>
        <div class="book-time-grid">
          <el-form-item label="计划开始时间">
            <input
              v-model="plannedStartLocal"
              type="datetime-local"
              class="m-native-datetime"
              aria-label="计划开始时间"
            >
          </el-form-item>
          <el-form-item label="计划结束时间">
            <input
              v-model="plannedEndLocal"
              type="datetime-local"
              class="m-native-datetime"
              aria-label="计划结束时间"
            >
          </el-form-item>
        </div>
        <el-form-item label="会议地点">
          <el-input
            v-model="form.location"
            maxlength="128"
            placeholder="例如：3F 小会议室 / 线上会议"
          />
        </el-form-item>
        <div class="book-sync-row">
          <div>
            <div class="book-sync-title">同步写入企微日程</div>
            <div class="m-form-tip">参会人企微日历自动收到日程与提醒</div>
          </div>
          <el-switch
            :model-value="form.syncWecomSchedule"
            @change="(val: unknown) => { form.syncWecomSchedule = Boolean(val) }"
          />
        </div>
      </div>

      <div class="m-card">
        <div class="m-card-title">
          <span>参会人</span>
          <span class="m-tag is-success">{{ selectedAttendees.length }} 人</span>
        </div>

        <div class="attendee-tools">
          <el-button
            type="primary"
            plain
            round
            icon="ChatDotRound"
            :loading="picking"
            @click="handlePickWecom"
          >
            企微选人组件
          </el-button>
          <span class="m-muted">企微客户端内可直接调起通讯录选人</span>
        </div>

        <div
          v-if="selectedAttendees.length > 0"
          class="selected-attendees"
        >
          <div
            v-for="person in selectedAttendees"
            :key="person.wecomUserid"
            class="attendee-chip"
          >
            <span class="attendee-chip-name">{{ person.displayName }}</span>
            <span class="attendee-chip-id">{{ person.wecomUserid }}</span>
            <button
              type="button"
              class="attendee-chip-remove"
              aria-label="移除参会人"
              @click="removeAttendee(person.wecomUserid)"
            >
              ×
            </button>
          </div>
        </div>

        <div class="manual-add">
          <div class="manual-title">手工快速添加</div>
          <div class="manual-row">
            <el-input
              v-model="manualUserid"
              placeholder="企微 userid"
              clearable
            />
            <el-input
              v-model="manualName"
              placeholder="姓名"
              clearable
            />
            <el-button
              type="primary"
              icon="Plus"
              @click="addManualAttendee"
            >
              添加
            </el-button>
          </div>
        </div>

        <div class="bound-users-head">
          <span>已绑定企微同事</span>
          <span class="m-muted">{{ boundUsers.length }} 人</span>
        </div>
        <div
          v-if="loadingUsers"
          class="m-empty"
        >
          正在加载同事列表...
        </div>
        <div
          v-else-if="boundUsers.length === 0"
          class="bound-empty-tip"
        >
          暂未加载到已绑定同事，可直接使用上方「企微选人组件」或手工添加。
        </div>
        <div
          v-else
          class="bound-user-list"
        >
          <label
            v-for="user in boundUsers"
            :key="user.wecomUserid"
            class="bound-user-item"
          >
            <el-checkbox
              :model-value="isSelected(user.wecomUserid)"
              @change="(val: unknown) => toggleBoundUser(user, Boolean(val))"
            />
            <div class="bound-user-info">
              <span class="bound-user-name">{{ user.wecomName || user.wecomUserid }}</span>
              <span class="bound-user-meta">
                {{ user.wecomUserid }}
                <template v-if="user.deptName"> · {{ user.deptName }}</template>
              </span>
            </div>
          </label>
        </div>
      </div>

      <el-button
        type="primary"
        size="large"
        round
        class="m-primary-full book-submit"
        :loading="submitting"
        @click="handleSubmit"
      >
        预定会议
      </el-button>
    </el-form>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { addMeeting, listWecomUsers, type MeetingForm } from '@/api/meeting'
import { pickWecomEnterpriseContacts } from '@/utils/wecomJsSdk'
import type { NormalizedWecomUser } from '@/utils/wecomMobile'
import { toRfc3339 } from '@/utils/time'

interface SelectedAttendee {
  wecomUserid: string
  displayName: string
}

const router = useRouter()

const submitting = ref(false)
const picking = ref(false)
const loadingUsers = ref(false)
const boundUsers = ref<NormalizedWecomUser[]>([])
const selectedAttendees = ref<SelectedAttendee[]>([])
const manualUserid = ref('')
const manualName = ref('')

const form = reactive({
  title: '',
  seriesKey: '',
  plannedStartTime: '',
  plannedEndTime: '',
  location: '',
  syncWecomSchedule: true,
})

/** 将 YYYY-MM-DD HH:mm:ss 转为原生 datetime-local 需要的 YYYY-MM-DDTHH:mm。 */
function toLocalDateTimeInput(value: string): string {
  if (!value) return ''
  const matched = value.trim().match(/^(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2})/)
  return matched ? `${matched[1]}T${matched[2]}` : ''
}

/** 将原生 datetime-local 的值还原为原接口/校验使用的 YYYY-MM-DD HH:mm:ss。 */
function fromLocalDateTimeInput(value: string): string {
  if (!value) return ''
  const normalized = value.trim().replace('T', ' ')
  if (/^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(normalized)) {
    return `${normalized}:00`
  }
  return normalized
}

const plannedStartLocal = computed({
  get: () => toLocalDateTimeInput(form.plannedStartTime),
  set: (value: string) => {
    form.plannedStartTime = fromLocalDateTimeInput(value)
  },
})

const plannedEndLocal = computed({
  get: () => toLocalDateTimeInput(form.plannedEndTime),
  set: (value: string) => {
    form.plannedEndTime = fromLocalDateTimeInput(value)
  },
})

function isSelected(wecomUserid: string): boolean {
  return selectedAttendees.value.some((item) => item.wecomUserid === wecomUserid)
}

function appendAttendees(items: SelectedAttendee[]) {
  let added = 0
  for (const item of items) {
    const wecomUserid = item.wecomUserid.trim()
    if (!wecomUserid || isSelected(wecomUserid)) continue
    selectedAttendees.value.push({
      wecomUserid,
      displayName: item.displayName.trim() || wecomUserid,
    })
    added += 1
  }
  return added
}

function toggleBoundUser(user: NormalizedWecomUser, checked: boolean) {
  if (checked) {
    appendAttendees([
      { wecomUserid: user.wecomUserid, displayName: user.wecomName || user.wecomUserid },
    ])
  } else {
    removeAttendee(user.wecomUserid)
  }
}

function removeAttendee(wecomUserid: string) {
  selectedAttendees.value = selectedAttendees.value.filter(
    (item) => item.wecomUserid !== wecomUserid
  )
}

function addManualAttendee() {
  const wecomUserid = manualUserid.value.trim()
  if (!wecomUserid) {
    ElMessage.warning('请输入企微 userid')
    return
  }
  if (isSelected(wecomUserid)) {
    ElMessage.info('该同事已在参会人列表中')
    return
  }
  const added = appendAttendees([
    { wecomUserid, displayName: manualName.value.trim() || wecomUserid },
  ])
  if (added > 0) {
    ElMessage.success('已添加参会人')
    manualUserid.value = ''
    manualName.value = ''
  }
}

async function loadBoundUsers() {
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

async function handlePickWecom() {
  picking.value = true
  try {
    const contacts = await pickWecomEnterpriseContacts()
    if (contacts.length === 0) {
      ElMessage.info('未选择同事')
      return
    }
    const added = appendAttendees(
      contacts.map((item) => ({
        wecomUserid: item.wecomUserid,
        displayName: item.name || item.wecomUserid,
      }))
    )
    ElMessage.success(
      added > 0 ? `已添加 ${added} 位企微同事` : '所选同事已在参会人列表中'
    )
  } catch (err) {
    const reason = err instanceof Error && err.message ? err.message : '当前环境无法调起企微选人组件'
    ElMessage.warning(`${reason}，请使用下方勾选或手工添加`)
  } finally {
    picking.value = false
  }
}

function parseIsoTime(localValue: string, label: string): string | null {
  if (!localValue) return null
  try {
    return toRfc3339(localValue) ?? null
  } catch {
    throw new Error(`${label}格式无效，请重新选择`)
  }
}

async function handleSubmit() {
  const title = form.title.trim()
  if (!title) {
    ElMessage.warning('请填写会议主题')
    return
  }
  if (!form.plannedStartTime) {
    ElMessage.warning('请选择计划开始时间')
    return
  }
  let startIso: string | null = null
  let endIso: string | null = null
  try {
    startIso = parseIsoTime(form.plannedStartTime, '计划开始时间')
    endIso = parseIsoTime(form.plannedEndTime, '计划结束时间')
  } catch (err) {
    ElMessage.warning(err instanceof Error ? err.message : '时间格式无效')
    return
  }
  if (startIso && endIso && new Date(endIso).getTime() <= new Date(startIso).getTime()) {
    ElMessage.warning('计划结束时间必须晚于开始时间')
    return
  }

  submitting.value = true
  try {
    const payload: MeetingForm = {
      title,
      seriesKey: form.seriesKey.trim() || undefined,
      wakeWord: '小美同学',
      interjectMode: '1',
      severityThreshold: 8,
      cooldownSeconds: 180,
      plannedStartTime: startIso,
      plannedEndTime: endIso,
      location: form.location.trim(),
      syncWecomSchedule: form.syncWecomSchedule,
      attendees: selectedAttendees.value.map((item) => ({
        wecomUserid: item.wecomUserid,
        displayName: item.displayName,
        role: 'attendee',
      })),
    }
    await addMeeting(payload)
    ElMessage.success(
      form.syncWecomSchedule ? '会议已预定并同步写入企微日程' : '会议已预定'
    )
    await router.replace('/m/home')
  } finally {
    submitting.value = false
  }
}

function backHome() {
  void router.push('/m/home')
}

onMounted(() => {
  void loadBoundUsers()
})
</script>

<style scoped>
.wecom-book {
  padding-top: 8px;
}

.book-head {
  padding: 4px 2px 0;
  display: flex;
  flex-direction: column;
  align-items: flex-start;
}

.book-back {
  padding: 0 8px;
  margin-left: -8px;
  margin-bottom: 4px;
  min-height: 44px;
  font-size: 13px;
}

.book-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.book-time-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 0 12px;
}

.m-native-datetime {
  width: 100%;
  min-height: 44px;
  box-sizing: border-box;
  padding: 10px 12px;
  border: 1px solid #dcdfe6;
  border-radius: 8px;
  background: #ffffff;
  color: #0f172a;
  font-size: 16px;
  line-height: 1.4;
  font-family: inherit;
  -webkit-appearance: none;
  appearance: none;
  outline: none;
  transition: border-color 0.16s ease, box-shadow 0.16s ease;
}

.m-native-datetime:focus {
  border-color: #409eff;
  box-shadow: 0 0 0 2px rgba(64, 158, 255, 0.14);
}

.m-native-datetime::-webkit-date-and-time-value {
  text-align: left;
}

.book-sync-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 11px 12px;
  border-radius: 12px;
  background: #f8fbff;
  border: 1px solid #dbeafe;
}

.book-sync-row > div:first-child {
  min-width: 0;
  flex: 1;
}

.book-sync-row .el-switch {
  flex-shrink: 0;
}

.book-sync-title {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
}

.attendee-tools {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.attendee-tools .el-button {
  min-height: 44px;
  margin-left: 0;
}

.selected-attendees {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}

.attendee-chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  max-width: 100%;
  padding: 4px 6px 4px 10px;
  border-radius: 999px;
  background: #eff6ff;
  border: 1px solid #bfdbfe;
  font-size: 12px;
  color: #1d4ed8;
  box-sizing: border-box;
}

.attendee-chip-name {
  min-width: 0;
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attendee-chip-id {
  font-size: 10px;
  color: #60a5fa;
  min-width: 0;
  max-width: 96px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.attendee-chip-remove {
  border: none;
  background: transparent;
  color: #3b82f6;
  font-size: 18px;
  line-height: 1;
  cursor: pointer;
  width: 30px;
  height: 30px;
  min-width: 30px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 0;
  border-radius: 50%;
  -webkit-tap-highlight-color: transparent;
}

.attendee-chip-remove:active {
  background: rgba(59, 130, 246, 0.14);
}

.manual-add {
  padding: 12px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px dashed #cbd5e1;
  margin-bottom: 14px;
}

.manual-title {
  font-size: 12px;
  font-weight: 600;
  color: #475569;
  margin-bottom: 8px;
}

.manual-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 8px;
}

.manual-row .el-input {
  min-width: 0;
}

.manual-row .el-button {
  grid-column: 1 / -1;
  width: 100%;
  min-height: 44px;
  margin-left: 0;
}

@media (max-width: 340px) {
  .manual-row {
    grid-template-columns: 1fr;
  }
}

.bound-users-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
  font-size: 12px;
  font-weight: 600;
  color: #475569;
}

.bound-empty-tip {
  padding: 12px;
  border-radius: 12px;
  background: #f8fafc;
  font-size: 12px;
  line-height: 1.55;
  color: #94a3b8;
}

.bound-user-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  max-height: 280px;
  overflow-y: auto;
  -webkit-overflow-scrolling: touch;
}

.bound-user-item {
  display: flex;
  align-items: center;
  gap: 10px;
  min-height: 48px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid #eef2f9;
  background: #ffffff;
  cursor: pointer;
  box-sizing: border-box;
}

.bound-user-item:active {
  background: #f8fbff;
}

.bound-user-item .el-checkbox {
  flex-shrink: 0;
  height: 44px;
}

.bound-user-info {
  display: flex;
  flex-direction: column;
  gap: 1px;
  min-width: 0;
  flex: 1;
}

.bound-user-name {
  font-size: 13px;
  font-weight: 600;
  color: #0f172a;
  overflow-wrap: anywhere;
}

.bound-user-meta {
  font-size: 11px;
  color: #94a3b8;
  word-break: break-all;
  line-height: 1.45;
}

.book-submit {
  height: 48px;
  min-height: 48px;
  font-size: 15px;
  font-weight: 700;
  margin-left: 0;
}

@media (max-width: 360px) {
  .attendee-chip-name {
    max-width: 106px;
  }

  .attendee-chip-id {
    max-width: 72px;
  }
}
</style>
