<script setup lang="ts">
/**
 * 会议纪要面板：查看、在线编辑保存（原地或另存新版本）、飞书/企微推送状态与失败重试。
 *
 * 复用后端 PUT /meeting/minutes/{minutesId} 与 POST /meeting/minutes/{minutesId}/push-feishu，
 * 不另造存储；权限不足或保存失败时给出明确提示。
 */
import { computed, onMounted, ref, watch } from 'vue'

import { feishuStatus, wecomStatus, type ChannelStatus, type PushChannels, type PushReceipt } from '@shared/push'
import type { MinutesItem, MinutesResult } from '@shared/types'
import { appState } from '../state'

const props = defineProps<{ meetingId: number }>()

const result = ref<MinutesResult | null>(null)
const loading = ref(false)
const error = ref('')
const editing = ref(false)
const draft = ref('')
const saving = ref(false)
const saveMessage = ref('')
const pushing = ref(false)
const receipt = ref<PushReceipt | null>(null)
const pushError = ref('')
const channels = ref<PushChannels | null>(null)
const canEditMinutes = ref(true)

/** 会话权限里是否有纪要编辑权（管理员通配 *:*:* 同样放行）；无权限时编辑按钮事前置灰。 */
const hasMinutesEditPermission = computed(() => {
  const permissions = appState.session?.permissions ?? []
  return permissions.includes('*:*:*') || permissions.includes('meeting:minutes:edit')
})

const latest = computed<MinutesItem | null>(() => result.value?.latest ?? null)
const versions = computed(() => result.value?.versions ?? [])

const feishu = computed<ChannelStatus>(() => feishuStatus(latest.value))
const wecom = computed<ChannelStatus>(() =>
  // 优先用纪要表持久化的企微状态，刷新或重启后不回退
  wecomStatus(latest.value, receipt.value?.channelResults ?? null, channels.value),
)

const canEdit = computed(
  () => Boolean(latest.value?.minutesId) && hasMinutesEditPermission.value && canEditMinutes.value,
)

async function load(): Promise<void> {
  loading.value = true
  error.value = ''
  try {
    const res = await window.desktop.getMinutes(props.meetingId)
    if (!res.ok) {
      error.value = res.message
      result.value = null
      return
    }
    result.value = res.data?.data ?? null
    const channelResult = await window.desktop.pushChannels()
    channels.value = channelResult.ok ? (channelResult.data?.data ?? null) : null
  } finally {
    loading.value = false
  }
}

function startEdit(): void {
  draft.value = latest.value?.summaryMd ?? ''
  editing.value = true
  saveMessage.value = ''
}

function cancelEdit(): void {
  editing.value = false
  draft.value = ''
}

async function save(createNewVersion: boolean): Promise<void> {
  if (!latest.value) return
  saving.value = true
  saveMessage.value = ''
  error.value = ''
  try {
    const res = await window.desktop.updateMinutes(latest.value.minutesId, {
      summaryMd: draft.value,
      structuredJson: latest.value.structuredJson ?? null,
      createNewVersion,
    })
    if (!res.ok) {
      // 权限不足给出专属提示，其余按可操作原因展示
      error.value = res.kind === 'forbidden' ? '权限不足：当前账号没有 meeting:minutes:edit 权限' : `保存失败：${res.message}`
      if (res.kind === 'forbidden') canEditMinutes.value = false
      return
    }
    editing.value = false
    saveMessage.value = createNewVersion ? '已另存为新版本' : '纪要已保存'
    await load()
  } finally {
    saving.value = false
  }
}

async function push(): Promise<void> {
  if (!latest.value) return
  pushing.value = true
  pushError.value = ''
  try {
    const res = await window.desktop.pushMinutes(latest.value.minutesId)
    // 失败时也要刷新：后端已把失败态落库，界面需显示「推送失败，可重试」
    await load()
    if (!res.ok) {
      pushError.value = res.kind === 'forbidden' ? '权限不足：当前账号没有 meeting:feishu:push 权限' : res.message
      return
    }
    receipt.value = res.data?.data ?? null
  } finally {
    pushing.value = false
  }
}

function formatTime(value: string): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const pad = (item: number) => String(item).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

watch(() => props.meetingId, load)
onMounted(load)
</script>

<template>
  <section>
    <div v-if="loading" class="empty-card"><p>正在加载纪要…</p></div>
    <div v-else-if="!latest" class="glass-card empty-card">
      <h3>还没有纪要</h3>
      <p>录音转写完成后会自动生成会议纪要。</p>
    </div>

    <template v-else>
      <div class="glass-card summary-card">
        <div class="section-head">
          <div>
            <h3>会议纪要</h3>
            <p>
              版本 v{{ latest.version }} · 最后更新 {{ latest.updateTime || latest.createTime || '未知' }}
              <span v-if="versions.length > 1">· 共 {{ versions.length }} 个版本</span>
            </p>
          </div>
          <span class="tag tag-ready">已生成</span>
        </div>

        <div v-if="result?.minutesSyncHint" class="settings-subnote">{{ result.minutesSyncHint }}</div>

        <template v-if="!editing">
          <p>{{ latest.summaryMd || '暂无纪要正文' }}</p>
          <div style="display: flex; gap: 9px; margin-top: 12px">
            <el-button size="small" :disabled="!canEdit" :title="canEdit ? '' : '无编辑权限或纪要未生成'" @click="startEdit">
              编辑
            </el-button>
            <el-button size="small" :loading="pushing" @click="push">
              {{ feishu.state === 'failed' || wecom.state === 'failed' ? '重试推送' : '推送纪要' }}
            </el-button>
          </div>
        </template>

        <template v-else>
          <el-input v-model="draft" type="textarea" :rows="12" placeholder="编辑会议纪要 Markdown 正文" />
          <div style="display: flex; gap: 9px; margin-top: 12px">
            <el-button type="primary" size="small" :loading="saving" @click="save(false)">保存</el-button>
            <el-button size="small" :loading="saving" @click="save(true)">另存为新版本</el-button>
            <el-button size="small" :disabled="saving" @click="cancelEdit">取消</el-button>
          </div>
        </template>

        <p v-if="saveMessage" class="settings-subnote">{{ saveMessage }}</p>
        <p v-if="error" class="form-error">{{ error }}</p>
        <p v-if="pushError" class="form-error">推送失败：{{ pushError }}</p>
      </div>

      <div class="glass-card summary-card">
        <div class="section-head">
          <div>
            <h3>推送状态</h3>
            <p>复用 P0 统一推送通道与配置开关；失败可重试，不静默降级</p>
          </div>
        </div>

        <div class="connection-state-list">
          <div class="connection-state">
            <span>{{ feishu.label }}{{ channels && !channels.feishuEnabled ? '（通道未开启）' : '' }}</span>
            <em :style="{ color: feishu.state === 'failed' ? '#b91c1c' : '#334155' }">
              {{ feishu.message }}
              <span v-if="feishu.pushedAt">· {{ formatTime(feishu.pushedAt) }}</span>
            </em>
          </div>
          <div v-if="feishu.url" class="connection-state">
            <span>飞书云文档</span>
            <em style="color: #334155">{{ feishu.url }}</em>
          </div>
          <div class="connection-state">
            <span>{{ wecom.label }}</span>
            <em :style="{ color: wecom.state === 'failed' ? '#b91c1c' : '#334155' }">
              {{ wecom.message }}
              <span v-if="wecom.pushedAt">· {{ formatTime(wecom.pushedAt) }}</span>
            </em>
          </div>
        </div>

        <div class="platform-note">
          <strong>企业微信能力边界</strong><br />
          <span v-for="item in wecom.unsupported" :key="item">{{ item }}；</span>
          待办状态以站内与飞书任务为准。
        </div>

        <div v-if="receipt" class="settings-subnote">
          本次推送回执：模式 {{ receipt.mode || '未知' }}，同步待办 {{ receipt.syncedActionCount ?? 0 }} 条。
        </div>
      </div>
    </template>
  </section>
</template>
