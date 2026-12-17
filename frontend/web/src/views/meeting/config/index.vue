<template>
  <div
    v-loading="loading"
    class="app-container meeting-config-page"
  >
    <!-- 顶部状态概览与快捷操作 -->
    <div class="config-header">
      <div>
        <h2 class="page-title">小美同学 · AI 引擎与飞书联动配置</h2>
        <p class="page-desc">
          动态读写系统参数并实时刷新 Provider 工厂，支持阿里云百炼 / DeepSeek / 火山方舟等 OpenAI 兼容模型与飞书开放平台无缝切换。
        </p>
      </div>
      <div class="header-actions">
        <el-tag
          :type="effectiveModeTagType"
          size="large"
          effect="dark"
        >
          当前生效：{{ effectiveModeLabel }}
        </el-tag>
        <el-button
          icon="Connection"
          :loading="testing"
          @click="handleTest"
        >
          测试连通性
        </el-button>
        <el-button
          v-hasPermi="['meeting:config:edit']"
          type="primary"
          icon="Check"
          :loading="saving"
          @click="handleSave"
        >
          保存配置
        </el-button>
      </div>
    </div>

    <!-- 连通性测试反馈横幅 -->
    <el-alert
      v-if="testResult"
      :title="testSummaryTitle"
      :type="testAlertType"
      show-icon
      closable
      class="test-result-alert"
      @close="testResult = null"
    >
      <template #default>
        <div class="test-metrics">
          <span>生效模式：<b>{{ testResult.effectiveMode || testResult.mode || form.mode }}</b></span>
          <span v-if="testResult.llmMessage">大模型：{{ testResult.llmMessage }} ({{ testResult.llmLatencyMs ?? testResult.latencyMs ?? 0 }}ms)</span>
          <span v-if="testResult.feishuMessage">飞书：{{ testResult.feishuMessage }} ({{ testResult.feishuLatencyMs ?? 0 }}ms)</span>
          <span v-if="!testResult.llmMessage && testResult.message">{{ testResult.message }}</span>
        </div>
      </template>
    </el-alert>

    <el-form
      ref="formRef"
      :model="form"
      label-width="145px"
      class="config-form"
    >
      <!-- 卡片 1：大模型 OpenAI 兼容配置 -->
      <el-card
        shadow="never"
        class="config-card"
      >
        <template #header>
          <div class="card-head">
            <span class="card-title">1. 大模型双脑配置（OpenAI 兼容协议）</span>
            <div class="preset-btns">
              <span class="preset-label">快速预设：</span>
              <el-button
                link
                type="primary"
                size="small"
                @click="applyLlmPreset('dashscope')"
              >
                阿里云百炼
              </el-button>
              <el-button
                link
                type="primary"
                size="small"
                @click="applyLlmPreset('deepseek')"
              >
                DeepSeek
              </el-button>
              <el-button
                link
                type="primary"
                size="small"
                @click="applyLlmPreset('ark')"
              >
                火山方舟
              </el-button>
            </div>
          </div>
        </template>

        <el-row :gutter="20">
          <el-col :span="12">
            <el-form-item label="大模型供应商">
              <el-select
                v-model="form.llmProvider"
                style="width: 100%"
              >
                <el-option
                  label="OpenAI 兼容通用协议 (openai_compat)"
                  value="openai_compat"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="API Base URL">
              <el-input
                v-model="form.llmBaseUrl"
                placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1"
              />
            </el-form-item>
          </el-col>
        </el-row>

        <el-form-item label="API Key">
          <el-input
            v-model="form.llmApiKey"
            type="password"
            show-password
            placeholder="留空表示保持原有密钥不变；输入新密钥将加密/安全保存"
          >
            <template
              v-if="form.llmApiKeyConfigured"
              #append
            >
              <el-tag
                type="success"
                size="small"
              >
                已配置
              </el-tag>
            </template>
          </el-input>
        </el-form-item>

        <el-row :gutter="20">
          <el-col :span="8">
            <el-form-item label="快对话模型">
              <el-input
                v-model="form.llmFastModel"
                placeholder="qwen-turbo / qwen-flash"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="慢思考与纪要模型">
              <el-input
                v-model="form.llmStrongModel"
                placeholder="qwen-plus / qwen-max"
              />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="备用兜底模型">
              <el-input
                v-model="form.llmFallbackModel"
                placeholder="qwen-turbo"
              />
            </el-form-item>
          </el-col>
        </el-row>
      </el-card>

      <!-- 卡片 3：语音 ASR / TTS 供应商 -->
      <el-card
        shadow="never"
        class="config-card"
      >
        <template #header>
          <div class="card-head">
            <span class="card-title">2. 语音识别（ASR）与语音合成（TTS）</span>
            <span class="card-sub">实时采集 16kHz 麦克风音频推送云端流式识别，支持云端或浏览器语音播报</span>
          </div>
        </template>
        <el-row :gutter="20">
          <el-col :span="12">
            <el-form-item label="ASR 识别供应商">
              <el-select
                v-model="form.asrProvider"
                style="width: 100%"
              >
                <el-option
                  label="阿里云实时流式语音识别 (aliyun_paraformer)"
                  value="aliyun_paraformer"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="ASR 模型名称">
              <el-input
                v-model="form.asrModel"
                placeholder="qwen-audio-3.0-realtime-plus"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="20">
          <el-col :span="12">
            <el-form-item label="TTS 合成供应商">
              <el-select
                v-model="form.ttsProvider"
                style="width: 100%"
              >
                <el-option
                  label="阿里云百炼 CosyVoice (aliyun_cosyvoice)"
                  value="aliyun_cosyvoice"
                />
                <el-option
                  label="浏览器原生语音 (browser_tts)"
                  value="browser_tts"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="TTS 模型与音色">
              <el-input
                v-model="form.ttsVoice"
                placeholder="cosyvoice-v3-flash:longxiaochun"
              />
            </el-form-item>
          </el-col>
        </el-row>
      </el-card>

      <!-- 卡片 4：慢思考阀门与防打扰参数 -->
      <el-card
        shadow="never"
        class="config-card"
      >
        <template #header>
          <div class="card-head">
            <span class="card-title">3. 慢思考防打扰阀门与追问窗口</span>
            <span class="card-sub">精准控制小美主动提醒频率，避免打断正常讨论</span>
          </div>
        </template>
        <el-row :gutter="20">
          <el-col :span="12">
            <el-form-item label="慢思考巡检间隔(秒)">
              <el-input-number
                :model-value="form.slowBrainInterval"
                :min="5"
                :max="300"
                :step="5"
                style="width: 100%"
                @update:model-value="(val) => { if (typeof val === 'number') form.slowBrainInterval = val }"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="主动插话冷却(秒)">
              <el-input-number
                :model-value="form.slowBrainCooldown"
                :min="10"
                :max="3600"
                :step="30"
                style="width: 100%"
                @update:model-value="(val) => { if (typeof val === 'number') form.slowBrainCooldown = val }"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="20">
          <el-col :span="12">
            <el-form-item label="默认严重度门槛">
              <div class="slider-wrap">
                <el-slider
                  :model-value="form.slowBrainThreshold"
                  :min="1"
                  :max="10"
                  :step="1"
                  show-stops
                  @update:model-value="(val) => { form.slowBrainThreshold = Array.isArray(val) ? val[0] : val }"
                />
                <span class="slider-val">{{ form.slowBrainThreshold }} / 10</span>
              </div>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="追问免唤醒窗口(秒)">
              <el-input-number
                :model-value="form.followupWindow"
                :min="3"
                :max="60"
                :step="1"
                style="width: 100%"
                @update:model-value="(val) => { if (typeof val === 'number') form.followupWindow = val }"
              />
            </el-form-item>
          </el-col>
        </el-row>
      </el-card>

      <!-- 卡片 5：飞书联动配置 -->
      <el-card
        shadow="never"
        class="config-card"
      >
        <template #header>
          <div class="card-head">
            <span class="card-title">4. 飞书开放平台闭环联动</span>
            <el-button
              link
              type="primary"
              icon="Refresh"
              @click="loadChats"
            >
              刷新群列表
            </el-button>
          </div>
        </template>
        <el-row :gutter="20">
          <el-col :span="12">
            <el-form-item label="Feishu App ID">
              <el-input
                v-model="form.feishuAppId"
                placeholder="cli_xxxxxxxxxxxxx"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="Feishu App Secret">
              <el-input
                v-model="form.feishuAppSecret"
                type="password"
                show-password
                placeholder="留空保持不变"
              >
                <template
                  v-if="form.feishuAppSecretConfigured"
                  #append
                >
                  <el-tag
                    type="success"
                    size="small"
                  >
                    已配置
                  </el-tag>
                </template>
              </el-input>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="默认纪要接收群">
          <el-select
            v-model="form.feishuDefaultChatId"
            placeholder="选择默认接收飞书群"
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
      </el-card>
    </el-form>

    <!-- 底部操作 bar -->
    <div class="config-footer">
      <el-button
        icon="Connection"
        :loading="testing"
        @click="handleTest"
      >
        测试连通性
      </el-button>
      <el-button
        v-hasPermi="['meeting:config:edit']"
        type="primary"
        icon="Check"
        :loading="saving"
        @click="handleSave"
      >
        保存并即时生效
      </el-button>
    </div>
  </div>
</template>

<script setup lang="ts" name="MeetingAIConfig">
import { computed, onMounted, reactive, ref } from 'vue'
import modal from '@/plugins/modal'
import {
  getMeetingAIConfig,
  listFeishuChats,
  testMeetingAIConfig,
  unwrapListResponse,
  updateMeetingAIConfig,
  type AIConfigTestResult,
  type FeishuChatItem,
  type MeetingAIConfig,
} from '@/api/meeting'

const loading = ref(false)
const saving = ref(false)
const testing = ref(false)
const testResult = ref<AIConfigTestResult | null>(null)
const feishuChats = ref<FeishuChatItem[]>([])

const form = reactive<MeetingAIConfig>({
  mode: 'cloud',
  effectiveMode: 'cloud',
  llmProvider: 'openai_compat',
  llmBaseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
  llmApiKey: '',
  llmApiKeyConfigured: false,
  llmFastModel: 'qwen-turbo',
  llmStrongModel: 'qwen-plus',
  llmFallbackModel: 'qwen-turbo',
  asrProvider: 'aliyun_paraformer',
  asrModel: 'qwen-audio-3.0-realtime-plus',
  ttsProvider: 'aliyun_cosyvoice',
  ttsVoice: 'cosyvoice-v3-flash:longxiaochun',
  slowBrainInterval: 25,
  slowBrainThreshold: 8,
  slowBrainCooldown: 180,
  followupWindow: 10,
  feishuMode: 'real',
  feishuAppId: '',
  feishuAppSecret: '',
  feishuAppSecretConfigured: false,
  feishuDefaultChatId: '',
})

const effectiveModeLabel = computed(() => {
  if (form.llmApiKeyConfigured || testResult.value?.llmOk) return '云端大模型 (Cloud)'
  return '待配置云端密钥'
})

const effectiveModeTagType = computed<'success' | 'warning' | 'info'>(() => {
  if (form.llmApiKeyConfigured || testResult.value?.llmOk) return 'success'
  return 'warning'
})

const testAlertType = computed<'success' | 'warning' | 'error'>(() => {
  if (!testResult.value) return 'success'
  if (testResult.value.llmOk === false && testResult.value.feishuOk === false) {
    return 'error'
  }
  if (testResult.value.llmOk === false || testResult.value.feishuOk === false) {
    return 'warning'
  }
  return 'success'
})

const testSummaryTitle = computed(() => {
  if (!testResult.value) return ''
  if (testResult.value.llmOk === false && testResult.value.feishuOk === false) {
    return '连通性检查失败：大模型与飞书链路均未通过'
  }
  if (testResult.value.llmOk === false) {
    return '部分通过：大模型未连通，请检查 API 配置'
  }
  if (testResult.value.feishuOk === false) {
    return '部分通过：大模型已连通，但飞书 Real 模式未配置或鉴权失败'
  }
  if (testResult.value.feishuMode === 'mock') {
    return '大模型连通正常（飞书当前为 Mock 演示模式）'
  }
  return '连通性检查全部通过，大模型与飞书真实链路均正常'
})

function applyLlmPreset(preset: 'dashscope' | 'deepseek' | 'ark') {
  form.llmProvider = 'openai_compat'
  if (preset === 'dashscope') {
    form.llmBaseUrl = 'https://dashscope.aliyuncs.com/compatible-mode/v1'
    form.llmFastModel = 'qwen-turbo'
    form.llmStrongModel = 'qwen-plus'
    form.llmFallbackModel = 'qwen-turbo'
  } else if (preset === 'deepseek') {
    form.llmBaseUrl = 'https://api.deepseek.com/v1'
    form.llmFastModel = 'deepseek-chat'
    form.llmStrongModel = 'deepseek-reasoner'
    form.llmFallbackModel = 'deepseek-chat'
  } else {
    form.llmBaseUrl = 'https://ark.cn-beijing.volces.com/api/v3'
    form.llmFastModel = 'doubao-1-5-lite-32k'
    form.llmStrongModel = 'doubao-1-5-pro-32k'
    form.llmFallbackModel = 'doubao-1-5-lite-32k'
  }
  modal.msgSuccess('已应用预设模型参数')
}

async function loadConfig() {
  loading.value = true
  try {
    const res = await getMeetingAIConfig()
    if (res.data) {
      const d = res.data as MeetingAIConfig & Record<string, unknown>
      form.mode = 'cloud'
      form.effectiveMode = 'cloud'
      form.llmProvider = d.llmProvider === 'mock' ? 'openai_compat' : d.llmProvider || 'openai_compat'
      form.llmBaseUrl = d.llmBaseUrl || 'https://dashscope.aliyuncs.com/compatible-mode/v1'
      form.llmApiKey = d.llmApiKey ?? (typeof d.apiKey === 'string' ? d.apiKey : '')
      form.llmApiKeyConfigured = Boolean(d.llmApiKeyConfigured ?? d.hasApiKey)
      form.llmFastModel = d.llmFastModel || (typeof d.fastModel === 'string' ? d.fastModel : 'qwen-turbo')
      form.llmStrongModel = d.llmStrongModel || (typeof d.strongModel === 'string' ? d.strongModel : 'qwen-plus')
      form.llmFallbackModel = d.llmFallbackModel || (typeof d.fallbackModel === 'string' ? d.fallbackModel : 'qwen-turbo')
      form.asrProvider = d.asrProvider === 'mock' ? 'aliyun_paraformer' : d.asrProvider || 'aliyun_paraformer'
      form.asrModel = d.asrModel || 'qwen-audio-3.0-realtime-plus'
      form.ttsProvider = d.ttsProvider === 'mock' ? 'browser_tts' : d.ttsProvider || 'aliyun_cosyvoice'
      form.ttsVoice = d.ttsVoice || 'cosyvoice-v3-flash:longxiaochun'
      form.slowBrainInterval = Number(d.slowBrainInterval ?? 25)
      form.slowBrainThreshold = Number(d.slowBrainThreshold ?? 8)
      form.slowBrainCooldown = Number(d.slowBrainCooldown ?? 180)
      form.followupWindow = Number(d.followupWindow ?? 10)
      form.feishuMode = 'real'
      form.feishuAppId = d.feishuAppId || ''
      form.feishuAppSecret = d.feishuAppSecret || ''
      form.feishuAppSecretConfigured = Boolean(d.feishuAppSecretConfigured ?? d.hasFeishuAppSecret)
      form.feishuDefaultChatId = d.feishuDefaultChatId || ''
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

async function handleSave() {
  saving.value = true
  try {
    await updateMeetingAIConfig({ ...form })
    modal.msgSuccess('AI 引擎与飞书配置已保存并刷新生效')
    await loadConfig()
  } finally {
    saving.value = false
  }
}

async function handleTest() {
  testing.value = true
  try {
    const res = await testMeetingAIConfig({ ...form })
    testResult.value = res.data ?? {
      effectiveMode: form.effectiveMode || form.mode,
      message: res.msg || '测试完成',
    }
    if (testResult.value.effectiveMode) {
      form.effectiveMode = testResult.value.effectiveMode
    }
    if (testResult.value.llmOk === false || testResult.value.feishuOk === false) {
      modal.msgWarning('连通性检测完成，存在未通过项，请查看页面顶部详情')
    } else {
      modal.msgSuccess('连通性检测通过')
    }
  } finally {
    testing.value = false
  }
}

onMounted(() => {
  loadConfig()
  loadChats()
})
</script>

<style scoped lang="scss">
.meeting-config-page {
  max-width: 1120px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding-bottom: 32px;
}

.config-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  padding: 18px 22px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid #e2e8f0;

  .page-title {
    margin: 0 0 6px;
    font-size: 20px;
    font-weight: 700;
    color: #0f172a;
  }

  .page-desc {
    margin: 0;
    font-size: 13px;
    color: #64748b;
  }

  .header-actions {
    display: flex;
    align-items: center;
    gap: 10px;
    flex-shrink: 0;
  }
}

.test-result-alert {
  border-radius: 10px;
}

.test-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-top: 4px;
  font-size: 13px;
}

.config-form {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.config-card {
  border-radius: 12px;
  border: 1px solid #e2e8f0;

  .card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }

  .card-title {
    font-size: 15px;
    font-weight: 700;
    color: #0f172a;
  }

  .card-sub {
    font-size: 12px;
    color: #64748b;
  }

  .preset-btns {
    display: flex;
    align-items: center;
    gap: 6px;
    .preset-label {
      font-size: 12px;
      color: #64748b;
    }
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

.config-footer {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  padding: 14px 20px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
}
</style>
