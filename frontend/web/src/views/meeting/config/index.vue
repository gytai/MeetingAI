<template>
  <div
    v-loading="loading"
    class="app-container meeting-config-page"
  >
    <!-- 顶部状态概览与快捷操作 -->
    <div class="config-header">
      <div>
        <h2 class="page-title">小美同学 · AI 引擎与推送联动配置</h2>
        <p class="page-desc">
          动态读写系统参数并实时刷新 Provider 工厂，统一管理大模型双脑、飞书与企业微信推送通道以及会前/逾期自动提醒。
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
          <div class="card-head card-head-wrap">
            <span class="card-title">1. 大模型双脑配置（OpenAI 兼容协议）</span>
            <div class="card-head-actions">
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
              <el-button
                v-hasPermi="['meeting:config:edit']"
                type="primary"
                plain
                size="small"
                icon="Connection"
                :loading="testingLlm"
                @click="handleTestLlm"
              >
                测试大模型连通
              </el-button>
            </div>
          </div>
        </template>

        <el-alert
          v-if="llmTestResult"
          :title="llmTestResult.ok ? '大模型连通测试通过' : '大模型连通测试失败'"
          :type="llmTestResult.ok ? 'success' : 'error'"
          show-icon
          closable
          class="inline-test-alert"
          @close="llmTestResult = null"
        >
          <div class="inline-test-detail">
            <span>生效模式：<b>{{ llmTestResult.effectiveMode || form.effectiveMode || form.mode }}</b></span>
            <span>模型：<b>{{ llmTestResult.model || form.llmFastModel }}</b></span>
            <span>耗时：<b>{{ llmTestResult.latencyMs ?? llmTestResult.llmLatencyMs ?? 0 }} ms</b></span>
            <span>{{ llmTestResult.message || llmTestResult.llmMessage }}</span>
          </div>
        </el-alert>

        <el-row :gutter="20">
          <el-col
            :xs="24"
            :sm="12"
          >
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
          <el-col
            :xs="24"
            :sm="12"
          >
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
          <el-col
            :xs="24"
            :sm="8"
          >
            <el-form-item label="快对话模型">
              <el-input
                v-model="form.llmFastModel"
                placeholder="qwen-turbo / qwen-flash"
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="8"
          >
            <el-form-item label="慢思考与纪要模型">
              <el-input
                v-model="form.llmStrongModel"
                placeholder="qwen-plus / qwen-max"
              />
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="8"
          >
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
          <div class="card-head card-head-wrap">
            <div class="card-head-title-group">
              <span class="card-title">2. 语音识别（ASR）与语音合成（TTS）</span>
              <span class="card-sub">实时采集 16kHz 麦克风音频推送云端流式识别，支持云端或浏览器语音播报</span>
            </div>
            <div class="speech-head-actions">
              <el-button
                v-hasPermi="['meeting:config:edit']"
                type="primary"
                plain
                size="small"
                icon="Connection"
                :loading="testingSpeech"
                @click="handleTestSpeech"
              >
                测试语音识别连通
              </el-button>
              <el-button
                v-hasPermi="['meeting:config:edit']"
                type="success"
                plain
                size="small"
                :icon="ttsPreviewPlaying ? 'VideoPause' : 'Headset'"
                :loading="ttsPreviewLoading"
                @click="handlePreviewTts"
              >
                {{ ttsPreviewPlaying ? '停止试听' : '试听小美声音' }}
              </el-button>
            </div>
          </div>
        </template>

        <el-alert
          v-if="speechTestResult"
          :title="speechTestResult.ok ? '语音识别（ASR）连通测试通过' : '语音识别（ASR）连通测试失败'"
          :type="speechTestResult.ok ? 'success' : 'error'"
          show-icon
          closable
          class="inline-test-alert"
          @close="speechTestResult = null"
        >
          <div class="inline-test-detail">
            <span>ASR 供应商：<b>{{ speechTestResult.asrProvider || form.asrProvider }}</b></span>
            <span>模型：<b>{{ speechTestResult.asrModel || form.asrModel }}</b></span>
            <span>耗时：<b>{{ speechTestResult.latencyMs ?? speechTestResult.asrLatencyMs ?? 0 }} ms</b></span>
            <span>{{ speechTestResult.message || speechTestResult.asrMessage }}</span>
          </div>
        </el-alert>

        <el-row :gutter="20">
          <el-col
            :xs="24"
            :sm="12"
          >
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
          <el-col
            :xs="24"
            :sm="12"
          >
            <el-form-item label="ASR 模型名称">
              <el-input
                v-model="form.asrModel"
                placeholder="qwen-audio-3.0-realtime-plus"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="20">
          <el-col
            :xs="24"
            :sm="12"
          >
            <el-form-item label="TTS 合成供应商">
              <el-select
                v-model="form.ttsProvider"
                style="width: 100%"
                @change="handleTtsProviderChange"
              >
                <el-option
                  label="阿里云百炼 CosyVoice · 失败自动用 Edge 神经女声兜底 (aliyun_cosyvoice)"
                  value="aliyun_cosyvoice"
                />
                <el-option
                  label="微软 Edge 神经语音 · 免费超自然推荐 (edge_tts)"
                  value="edge_tts"
                />
                <el-option
                  label="浏览器原生语音 (browser_tts)"
                  value="browser_tts"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col
            :xs="24"
            :sm="12"
          >
            <el-form-item label="TTS 模型与音色">
              <el-select
                v-model="form.ttsVoice"
                filterable
                allow-create
                default-first-option
                placeholder="cosyvoice-v3-flash:longxiaochun"
                style="width: 100%"
              >
                <el-option
                  v-for="opt in ttsVoiceOptions"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <div
          v-if="ttsPreviewResult"
          class="tts-preview-result"
        >
          <el-tag
            size="small"
            :type="ttsPreviewResult.ok ? 'success' : 'danger'"
            effect="light"
          >
            {{ ttsPreviewResult.ok ? '试听就绪' : '试听失败' }}
          </el-tag>
          <span>实际引擎：<b>{{ ttsPreviewActualLabel }}</b></span>
          <span>音色：<b>{{ ttsPreviewResult.voice || form.ttsVoice }}</b></span>
          <span>耗时：<b>{{ ttsPreviewResult.latencyMs ?? 0 }} ms</b></span>
          <el-tag
            v-if="ttsPreviewResult.fallbackUsed"
            size="small"
            type="warning"
            effect="plain"
          >
            已触发 Edge 神经语音兜底
          </el-tag>
          <span class="tts-preview-msg">{{ ttsPreviewResult.message }}</span>
        </div>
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
          <el-col
            :xs="24"
            :sm="12"
          >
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
          <el-col
            :xs="24"
            :sm="12"
          >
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
          <el-col
            :xs="24"
            :sm="12"
          >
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
          <el-col
            :xs="24"
            :sm="12"
          >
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

      <!-- 卡片 4：推送通道与自动提醒（飞书 / 企业微信统一闭环配置） -->
      <el-card
        shadow="never"
        class="config-card"
      >
        <template #header>
          <div class="card-head">
            <div class="card-title-group">
              <span class="card-title">4. 推送通道与自动提醒（纪要推送 / 待办催办）</span>
              <el-tag
                :type="pushChannelStatusTagType"
                size="small"
                effect="light"
              >
                {{ pushChannelStatusLabel }}
              </el-tag>
            </div>
            <span class="card-sub">飞书联动 / 企微群机器人与自建应用精准私信 / 会前会后提醒统一收口</span>
          </div>
        </template>

        <div class="push-channel-grid">
          <el-form-item label="飞书通道">
            <el-switch
              :model-value="form.pushFeishuEnabled === '1'"
              @change="(val: unknown) => { form.pushFeishuEnabled = val ? '1' : '0' }"
            />
            <span class="form-tip push-inline-tip">开启后在下方配置飞书群机器人 Webhook 或飞书应用扫码绑定；关闭后不再走飞书推送与催办</span>
          </el-form-item>

          <div
            v-if="form.pushFeishuEnabled === '1'"
            class="channel-config-panel feishu-config-panel"
          >
            <div class="channel-panel-head">
              <div class="channel-panel-title-group">
                <span class="channel-panel-title">飞书开放平台闭环联动</span>
                <el-tag
                  :type="feishuStatusTagType"
                  size="small"
                  effect="light"
                >
                  {{ feishuStatusTagLabel }}
                </el-tag>
              </div>
              <el-button
                v-if="feishuConnectTab === 'real'"
                link
                type="primary"
                icon="Refresh"
                :loading="loadingChats"
                @click="loadChats(true)"
              >
                刷新群列表
              </el-button>
            </div>

            <!-- 飞书独立连通测试结果（Webhook 发卡 / 应用凭证鉴权互不干扰） -->
            <el-alert
              v-if="feishuTestResult"
              :title="feishuTestResult.ok ? '飞书连通测试通过' : '飞书连通测试失败'"
              :type="feishuTestResult.ok ? 'success' : 'error'"
              show-icon
              closable
              class="inline-test-alert"
              @close="feishuTestResult = null"
            >
              <div class="inline-test-detail">
                <span>当前模式：<b>{{ feishuTestModeLabel }}</b></span>
                <span>耗时：<b>{{ feishuTestResult.latencyMs ?? feishuTestResult.feishuLatencyMs ?? 0 }} ms</b></span>
                <span>{{ feishuTestResult.message || feishuTestResult.feishuMessage }}</span>
              </div>
            </el-alert>

            <!-- 双模式选择器 -->
            <div class="feishu-mode-switcher">
              <div
                class="mode-option-card"
                :class="{ 'is-active': feishuConnectTab === 'webhook' }"
                @click="selectFeishuTab('webhook')"
              >
                <div class="mode-option-head">
                  <span class="mode-option-title">群机器人 Webhook</span>
                  <el-tag
                    type="success"
                    size="small"
                    effect="plain"
                  >
                    推荐个人号 · 30秒秒连
                  </el-tag>
                </div>
                <div class="mode-option-desc">
                  粘贴 1 条群机器人链接即可推送「纪要结论 + 行动待办」交互卡片，无需开放平台审批，永不报 21001。
                </div>
              </div>
              <div
                class="mode-option-card"
                :class="{ 'is-active': feishuConnectTab === 'real' }"
                @click="selectFeishuTab('real')"
              >
                <div class="mode-option-head">
                  <span class="mode-option-title">飞书应用扫码绑定</span>
                  <el-tag
                    type="primary"
                    size="small"
                    effect="plain"
                  >
                    企业 / 团队组织 · 三件套
                  </el-tag>
                </div>
                <div class="mode-option-desc">
                  扫码自动创建并绑定应用，支持自动创建飞书云文档 + 群卡片 + 飞书原生任务（个人号请先建免费团队组织）。
                </div>
              </div>
            </div>

            <!-- 模式一：群机器人 Webhook（个人号 / 零门槛） -->
            <div
              v-if="feishuConnectTab === 'webhook'"
              class="feishu-webhook-panel"
            >
              <div class="webhook-guide-bar">
                <span class="guide-badge">怎么拿链接？</span>
                <span>
                  打开飞书任意群 → 右上角 <b>群设置</b> → <b>群机器人</b> → <b>添加自定义机器人</b> → 复制 Webhook 地址粘贴到下方即可。
                </span>
              </div>

              <el-form-item label="Webhook 地址">
                <div class="webhook-url-row">
                  <el-input
                    v-model="form.feishuWebhookUrl"
                    placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx"
                    clearable
                  />
                  <el-button
                    v-hasPermi="['meeting:config:edit']"
                    type="success"
                    plain
                    icon="Promotion"
                    :loading="testingWebhook"
                    @click="handleTestWebhook"
                  >
                    测试飞书 Webhook 连通
                  </el-button>
                </div>
              </el-form-item>

              <el-form-item label="签名校验密钥">
                <el-input
                  v-model="form.feishuWebhookSecret"
                  type="password"
                  show-password
                  placeholder="可选：仅当你在飞书自定义机器人里勾选了「签名校验」时才需要填写；留空保持不变"
                >
                  <template
                    v-if="form.feishuWebhookSecretConfigured"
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
            </div>

            <!-- 模式二：飞书应用扫码绑定（企业/团队组织） -->
            <template v-else>
              <!-- 飞书扫码一键绑定状态横幅 -->
              <div
                class="feishu-bind-banner"
                :class="{ 'is-bound': feishuBound }"
              >
                <div class="feishu-bind-info">
                  <div class="feishu-bind-icon">
                    <img
                      v-if="feishuBound && form.feishuBotAvatar"
                      :src="form.feishuBotAvatar"
                      :alt="form.feishuBotName || '飞书机器人'"
                      class="feishu-bot-avatar"
                    >
                    <el-icon
                      v-else
                      :size="22"
                    >
                      <CircleCheckFilled v-if="feishuBound" />
                      <Iphone v-else />
                    </el-icon>
                  </div>
                  <div class="feishu-bind-text">
                    <div class="feishu-bind-title">
                      <template v-if="feishuBound">
                        <span>已绑定飞书机器人</span>
                        <span
                          v-if="form.feishuBotName"
                          class="bot-name-pill"
                        >
                          {{ form.feishuBotName }}
                        </span>
                        <code
                          class="app-id-pill is-clickable"
                          title="点击复制应用 ID"
                          @click="copyFeishuAppId"
                        >
                          ID: {{ form.feishuAppId }}
                        </code>
                      </template>
                      <template v-else>
                        手机飞书扫一扫，免填 ID 一键完成绑定
                      </template>
                    </div>
                    <div class="feishu-bind-desc">
                      <template v-if="feishuBound">
                        <template v-if="form.feishuBotName">
                          凭证已安全保存并启用真实联动；在飞书群里搜索并添加「<b>{{ form.feishuBotName }}</b>」后，点右上角刷新即可下拉选群。
                        </template>
                        <template v-else>
                          凭证已安全保存并启用真实联动；若遇到个人号 21001 策略限制，建议切回左侧「群机器人 Webhook」模式。
                        </template>
                      </template>
                      <template v-else>
                        无需登录飞书开发者后台抄写 App ID 和 App Secret，扫码确认后系统自动创建并绑定专属会议机器人。
                      </template>
                    </div>
                  </div>
                </div>

                <div class="feishu-bind-actions">
                  <el-button
                    v-hasPermi="['meeting:config:edit']"
                    type="primary"
                    icon="Iphone"
                    @click="openQrBindDialog"
                  >
                    {{ feishuBound ? '重新扫码换绑' : '飞书扫码一键绑定' }}
                  </el-button>
                  <el-button
                    v-hasPermi="['meeting:config:edit']"
                    type="success"
                    plain
                    icon="Connection"
                    :loading="testingFeishuApp"
                    @click="handleTestFeishuApp"
                  >
                    测试飞书应用连通
                  </el-button>
                  <el-button
                    v-if="feishuBound"
                    v-hasPermi="['meeting:config:edit']"
                    type="danger"
                    plain
                    :loading="unbinding"
                    @click="handleUnbindFeishu"
                  >
                    解除绑定
                  </el-button>
                </div>
              </div>

              <el-form-item
                label="默认纪要接收群"
                class="feishu-chat-item"
              >
                <el-select
                  v-model="form.feishuDefaultChatId"
                  placeholder="选择默认接收飞书群（支持搜索或手动输入群 ID）"
                  filterable
                  allow-create
                  clearable
                  style="width: 100%"
                >
                  <el-option
                    v-for="chat in feishuChats"
                    :key="chat.chatId"
                    :label="chat.memberCount ? `${chat.name}（${chat.memberCount}人）` : chat.name"
                    :value="chat.chatId"
                  >
                    <div class="chat-option-row">
                      <span class="chat-option-name">{{ chat.name }}</span>
                      <span class="chat-option-meta">
                        {{ chat.memberCount ? `${chat.memberCount}人 · ` : '' }}{{ chat.chatId }}
                      </span>
                    </div>
                  </el-option>
                </el-select>
                <div
                  v-if="feishuBound && feishuChats.length === 0"
                  class="chat-empty-hint"
                >
                  暂未检测到机器人所在的飞书群：请在飞书里打开目标群 → 群设置 → 群机器人 → 添加刚绑定的应用，然后点击右上角「刷新群列表」。
                </div>
              </el-form-item>

              <!-- 高级兜底：手动填写 App ID / App Secret（默认折叠） -->
              <el-collapse
                v-model="feishuManualPanels"
                class="feishu-manual-collapse"
              >
                <el-collapse-item name="manual">
                  <template #title>
                    <span class="manual-collapse-title">
                      高级选项：手动填写 App ID / App Secret（企业限制扫码建应用时兜底使用）
                    </span>
                  </template>
                  <el-row :gutter="20">
                    <el-col
                      :xs="24"
                      :sm="12"
                    >
                      <el-form-item label="Feishu App ID">
                        <el-input
                          v-model="form.feishuAppId"
                          placeholder="cli_xxxxxxxxxxxxx"
                        />
                      </el-form-item>
                    </el-col>
                    <el-col
                      :xs="24"
                      :sm="12"
                    >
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
                </el-collapse-item>
              </el-collapse>
            </template>
          </div>

          <el-form-item
            label="企业微信通道"
            class="wecom-switch-item"
          >
            <el-switch
              :model-value="form.pushWecomEnabled === '1'"
              @change="(val: unknown) => { form.pushWecomEnabled = val ? '1' : '0' }"
            />
            <span class="form-tip push-inline-tip">开启后在下方配置企微群机器人 Webhook 或自建应用精准私信（需填写实际企微凭证）</span>
          </el-form-item>
        </div>

        <div
          v-if="form.pushWecomEnabled === '1'"
          class="channel-config-panel wecom-config-panel"
        >
          <el-form-item label="企微投递模式">
            <div class="delivery-mode-wrap">
              <el-radio-group
                :model-value="form.pushWecomDeliveryMode"
                @update:model-value="handleDeliveryModeChange"
              >
                <el-radio-button value="webhook">仅群机器人</el-radio-button>
                <el-radio-button value="app">仅自建应用精准私信</el-radio-button>
                <el-radio-button value="both">群机器人 + 自建应用双路合并</el-radio-button>
              </el-radio-group>
              <div class="form-tip mode-hint">{{ wecomDeliveryModeHint }}</div>
            </div>
          </el-form-item>

          <!-- 群机器人 Webhook 模式 -->
          <div
            v-if="form.pushWecomDeliveryMode === 'webhook' || form.pushWecomDeliveryMode === 'both'"
            class="push-sub-group"
          >
            <div class="sub-group-title">
              <span>企微群机器人（Webhook）</span>
              <el-tag
                size="small"
                type="info"
                effect="plain"
              >
                群聊广播
              </el-tag>
            </div>
            <el-form-item label="企微 Webhook">
              <div class="webhook-url-row">
                <el-input
                  v-model="form.pushWecomWebhookUrl"
                  placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=xxxx"
                  clearable
                />
                <el-button
                  v-hasPermi="['meeting:config:edit']"
                  :loading="testingWecom"
                  @click="handleTestWecom"
                >
                  测试企微群机器人连通
                </el-button>
              </div>
            </el-form-item>
            <el-form-item label="企微签名密钥">
              <el-input
                v-model="form.pushWecomSecret"
                type="password"
                show-password
                placeholder="可选：群机器人「签名校验」密钥；留空保持不变"
              >
                <template
                  v-if="form.pushWecomSecretConfigured"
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
            <el-alert
              v-if="wecomWebhookTestResult"
              :title="wecomWebhookTestResult.ok ? '企微群机器人连通测试通过' : '企微群机器人连通测试失败'"
              :type="wecomWebhookTestResult.ok ? 'success' : 'error'"
              show-icon
              closable
              class="inline-test-alert"
              @close="wecomWebhookTestResult = null"
            >
              <div class="inline-test-detail">
                <span>耗时：<b>{{ wecomWebhookTestResult.latencyMs ?? 0 }} ms</b></span>
                <span>{{ wecomWebhookTestResult.message }}</span>
              </div>
            </el-alert>
          </div>

          <!-- 自建应用精准私信模式 -->
          <div
            v-if="form.pushWecomDeliveryMode === 'app' || form.pushWecomDeliveryMode === 'both'"
            class="push-sub-group"
          >
            <div class="sub-group-title">
              <span>企微自建应用（精准私信 / 日程 / 回调销项）</span>
              <el-tag
                :type="wecomAppReady ? 'success' : 'info'"
                size="small"
                effect="plain"
              >
                {{ wecomAppReady ? '应用凭证已就绪' : '凭证待填写' }}
              </el-tag>
            </div>
            <el-row :gutter="16">
              <el-col
                :xs="24"
                :sm="12"
              >
                <el-form-item label="CorpID">
                  <el-input
                    v-model="form.wecomCorpId"
                    placeholder="ww1a2b3c4d5e6f7g8h"
                  />
                </el-form-item>
              </el-col>
              <el-col
                :xs="24"
                :sm="12"
              >
                <el-form-item label="AgentID">
                  <el-input
                    v-model="form.wecomAgentId"
                    placeholder="1000002"
                  />
                </el-form-item>
              </el-col>
            </el-row>
            <el-form-item label="应用 Secret">
              <el-input
                v-model="form.wecomSecret"
                type="password"
                show-password
                placeholder="填写企微自建应用 Secret；留空保持不变"
              >
                <template
                  v-if="form.wecomSecretConfigured"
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
            <el-row :gutter="16">
              <el-col
                :xs="24"
                :sm="12"
              >
                <el-form-item label="回调 Token">
                  <el-input
                    v-model="form.wecomCallbackToken"
                    type="password"
                    show-password
                    placeholder="接收企微卡片按钮点击回调"
                  >
                    <template
                      v-if="form.wecomCallbackTokenConfigured"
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
              <el-col
                :xs="24"
                :sm="12"
              >
                <el-form-item label="回调 AESKey">
                  <el-input
                    v-model="form.wecomCallbackAesKey"
                    type="password"
                    show-password
                    placeholder="43 位 EncodingAESKey"
                  >
                    <template
                      v-if="form.wecomCallbackAesKeyConfigured"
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
            <el-form-item label="H5 应用基址">
              <el-input
                v-model="form.wecomAppBaseUrl"
                placeholder="https://meeting.example.com（企微工作台 /m/home 公网基址，用于私信卡片直达）"
              />
            </el-form-item>
            <el-form-item label="预留文档导出">
              <el-switch
                :model-value="form.wecomDocExportEnabled === '1'"
                @change="(val: unknown) => { form.wecomDocExportEnabled = val ? '1' : '0' }"
              />
              <span class="form-tip push-inline-tip">一期预留企微文档 / 智能表格扩展开关，默认关闭</span>
            </el-form-item>
            <el-form-item>
              <el-button
                v-hasPermi="['meeting:config:edit']"
                icon="Connection"
                :loading="testingWecomApp"
                @click="handleTestWecomApp"
              >
                测试企微自建应用连通
              </el-button>
            </el-form-item>
            <el-alert
              v-if="wecomAppTestResult"
              :title="wecomAppTestResult.ok ? '企微自建应用连通测试通过' : '企微自建应用连通测试失败'"
              :type="wecomAppTestResult.ok ? 'success' : 'error'"
              show-icon
              closable
              class="inline-test-alert"
              @close="wecomAppTestResult = null"
            >
              <div class="inline-test-detail">
                <span>耗时：<b>{{ wecomAppTestResult.latencyMs ?? 0 }} ms</b></span>
                <span>{{ wecomAppTestResult.message }}</span>
              </div>
            </el-alert>
          </div>
        </div>

        <!-- 自动提醒配置 -->
        <div class="push-sub-group remind-group">
          <div class="sub-group-title">
            <span>自动提醒配置</span>
            <el-tag
              size="small"
              type="primary"
              effect="plain"
            >
              会前敲门 · 逾期催办
            </el-tag>
          </div>
          <el-row :gutter="16">
            <el-col
              :xs="24"
              :sm="8"
            >
              <el-form-item label="会前提醒">
                <el-switch
                  :model-value="form.remindUpcomingEnabled === '1'"
                  @change="(val: unknown) => { form.remindUpcomingEnabled = val ? '1' : '0' }"
                />
              </el-form-item>
            </el-col>
            <el-col
              :xs="24"
              :sm="8"
            >
              <el-form-item label="提前分钟数">
                <el-input-number
                  v-model="form.remindUpcomingLeadMinutes"
                  :min="1"
                  :max="120"
                  :step="1"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col
              :xs="24"
              :sm="8"
            >
              <el-form-item label="逾期待办催办">
                <el-switch
                  :model-value="form.remindOverdueEnabled === '1'"
                  @change="(val: unknown) => { form.remindOverdueEnabled = val ? '1' : '0' }"
                />
              </el-form-item>
            </el-col>
          </el-row>
          <div class="form-tip remind-tip">
            会前提醒按计划开始时间提前敲门并带出同系列上期遗留待办；逾期待办每日定时催办，有责任人企微 userid 时精准私信，未认领时仅提醒主持人。
          </div>
        </div>
      </el-card>
    </el-form>

    <!-- 飞书扫码一键绑定弹窗 -->
    <el-dialog
      v-model="qrDialogOpen"
      title="飞书扫码一键绑定"
      width="460px"
      align-center
      append-to-body
      :close-on-click-modal="false"
      class="feishu-qr-dialog"
      @close="handleQrDialogClose"
    >
      <div class="qr-bind-body">
        <!-- 版本切换：国内飞书 / 国际版 Lark -->
        <div class="qr-brand-bar">
          <span class="qr-brand-label">飞书版本</span>
          <el-radio-group
            :model-value="qrBrand"
            size="small"
            :disabled="qrStatus === 'loading' || qrStatus === 'completed'"
            @update:model-value="handleQrBrandChange"
          >
            <el-radio-button value="feishu">飞书（国内版）</el-radio-button>
            <el-radio-button value="lark">Lark（国际版）</el-radio-button>
          </el-radio-group>
        </div>

        <!-- 扫码完成态 -->
        <div
          v-if="qrStatus === 'completed'"
          class="qr-success-box"
        >
          <el-icon
            class="qr-success-icon"
            :size="54"
          >
            <CircleCheckFilled />
          </el-icon>
          <div class="qr-success-title">飞书绑定成功！</div>
          <div class="qr-success-sub">
            <template v-if="qrBoundBotName">
              机器人 <b>{{ qrBoundBotName }}</b>（<code class="app-id-pill">{{ qrBoundAppId }}</code>）已自动保存并生效
            </template>
            <template v-else>
              应用凭证 <code class="app-id-pill">{{ qrBoundAppId }}</code> 已自动保存并生效
            </template>
          </div>
        </div>

        <!-- 二维码展示区 -->
        <div
          v-else
          class="qr-stage"
        >
          <div class="qr-canvas-frame">
            <AQRCode
              :value="qrVerificationUri || 'https://open.feishu.cn'"
              :size="208"
              :bordered="false"
              color="#0f172a"
              bg-color="#ffffff"
              :status="qrCodeWidgetStatus"
              @refresh="startQrBindSession"
            />
          </div>

          <div
            class="qr-status-pill"
            :class="`is-${qrStatus}`"
          >
            <span
              v-if="qrStatus === 'pending' || qrStatus === 'loading'"
              class="status-dot"
            />
            <span>{{ qrStatusMessage }}</span>
          </div>

          <div
            v-if="qrUserCode && qrStatus === 'pending'"
            class="qr-code-meta"
          >
            <span>一次性授权码：</span>
            <code class="qr-user-code">{{ qrUserCode }}</code>
            <el-button
              v-if="qrVerificationUri"
              link
              type="primary"
              size="small"
              @click="openQrLinkInBrowser"
            >
              电脑已登飞书？直接网页打开
            </el-button>
          </div>
        </div>

        <!-- 三步极简指引 -->
        <ol class="qr-steps">
          <li>打开手机<b>飞书 App</b>，点右上角「+」→「扫一扫」扫描上方二维码</li>
          <li>在手机端确认创建/授权智能会议机器人</li>
          <li>本页面自动接收并保存凭证，完成后把机器人拉进目标群即可选群</li>
        </ol>
      </div>

      <template #footer>
        <div class="qr-dialog-footer">
          <el-button
            v-if="qrStatus !== 'completed'"
            icon="Refresh"
            :loading="qrStatus === 'loading'"
            @click="startQrBindSession"
          >
            刷新二维码
          </el-button>
          <el-button
            :type="qrStatus === 'completed' ? 'primary' : 'default'"
            @click="qrDialogOpen = false"
          >
            {{ qrStatus === 'completed' ? '完成' : '取消' }}
          </el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 底部操作 bar -->
    <div class="config-footer">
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
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import type { CollapseModelValue } from 'element-plus'
import { QRCode as AQRCode } from 'ant-design-vue'
import { CircleCheckFilled, Iphone } from '@element-plus/icons-vue'
import modal from '@/plugins/modal'
import {
  getMeetingAIConfig,
  listFeishuChats,
  pollFeishuQrBind,
  previewMeetingTts,
  startFeishuQrBind,
  testFeishuConfig,
  testFeishuWebhook,
  testMeetingLlmConfig,
  testMeetingSpeechConfig,
  testWecomApp,
  testWecomWebhook,
  unbindFeishuConfig,
  unwrapListResponse,
  updateMeetingAIConfig,
  type FeishuBrand,
  type FeishuChatItem,
  type FeishuConfigTestResult,
  type LlmConfigTestResult,
  type MeetingAIConfig,
  type MeetingTtsPreviewResult,
  type SpeechConfigTestResult,
  type WecomAppTestResult,
} from '@/api/meeting'
import { normalizeWecomDeliveryMode } from '@/utils/wecomMobile'

interface SimpleTestResult {
  ok: boolean
  latencyMs?: number
  message?: string
}

const loading = ref(false)
const saving = ref(false)
const testingLlm = ref(false)
const testingSpeech = ref(false)
const testingWebhook = ref(false)
const testingFeishuApp = ref(false)
const testingWecom = ref(false)
const testingWecomApp = ref(false)
const loadingChats = ref(false)
const unbinding = ref(false)
const ttsPreviewLoading = ref(false)
const ttsPreviewPlaying = ref(false)
const ttsPreviewResult = ref<MeetingTtsPreviewResult | null>(null)
let ttsPreviewAudio: HTMLAudioElement | null = null
let ttsPreviewDestroyed = false
const llmTestResult = ref<LlmConfigTestResult | null>(null)
const speechTestResult = ref<SpeechConfigTestResult | null>(null)
const feishuTestResult = ref<FeishuConfigTestResult | null>(null)
const wecomWebhookTestResult = ref<SimpleTestResult | null>(null)
const wecomAppTestResult = ref<WecomAppTestResult | null>(null)
const feishuChats = ref<FeishuChatItem[]>([])
const feishuManualPanels = ref<CollapseModelValue>([])
const feishuConnectTab = ref<'webhook' | 'real'>('webhook')

// 飞书扫码一键绑定弹窗状态
type QrBindStatus = 'idle' | 'loading' | 'pending' | 'completed' | 'denied' | 'expired' | 'failed'
const qrDialogOpen = ref(false)
const qrBrand = ref<FeishuBrand>('feishu')
const qrStatus = ref<QrBindStatus>('idle')
const qrStatusMessage = ref('正在向飞书申请扫码授权...')
const qrSessionId = ref('')
const qrVerificationUri = ref('')
const qrUserCode = ref('')
const qrBoundAppId = ref('')
const qrBoundBotName = ref('')
const qrPollIntervalSec = ref(5)
let qrPollTimer: ReturnType<typeof setTimeout> | null = null
let qrCloseTimer: ReturnType<typeof setTimeout> | null = null
let qrSessionSeq = 0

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
  feishuMode: 'webhook',
  feishuAppId: '',
  feishuAppSecret: '',
  feishuAppSecretConfigured: false,
  feishuDefaultChatId: '',
  feishuBotName: '',
  feishuBotAvatar: '',
  feishuWebhookUrl: '',
  feishuWebhookSecret: '',
  feishuWebhookSecretConfigured: false,
  pushFeishuEnabled: '1',
  pushWecomEnabled: '0',
  pushWecomWebhookUrl: '',
  pushWecomSecret: '',
  pushWecomSecretConfigured: false,
  pushWecomDeliveryMode: 'webhook',
  remindUpcomingEnabled: '1',
  remindUpcomingLeadMinutes: 10,
  remindOverdueEnabled: '1',
  wecomMode: 'real',
  wecomCorpId: '',
  wecomAgentId: '',
  wecomSecret: '',
  wecomSecretConfigured: false,
  wecomCallbackToken: '',
  wecomCallbackTokenConfigured: false,
  wecomCallbackAesKey: '',
  wecomCallbackAesKeyConfigured: false,
  wecomAppBaseUrl: '',
  wecomDocExportEnabled: '0',
})

interface TtsVoiceOption {
  value: string
  label: string
}

const EDGE_TTS_VOICES: TtsVoiceOption[] = [
  { value: 'zh-CN-XiaoxiaoNeural', label: 'zh-CN-XiaoxiaoNeural（晓晓 · 温暖知性女声，推荐）' },
  { value: 'zh-CN-XiaoyiNeural', label: 'zh-CN-XiaoyiNeural（晓伊 · 活泼亲切女声）' },
  { value: 'zh-CN-YunjianNeural', label: 'zh-CN-YunjianNeural（云健 · 沉稳专业男声）' },
  { value: 'zh-CN-YunxiNeural', label: 'zh-CN-YunxiNeural（云希 · 清朗自然男声）' },
  { value: 'zh-CN-liaoning-XiaobeiNeural', label: 'zh-CN-liaoning-XiaobeiNeural（晓北 · 轻松自然女声）' },
]

const ALIYUN_COSYVOICE_VOICES: TtsVoiceOption[] = [
  { value: 'cosyvoice-v3-flash:longanyang', label: 'cosyvoice-v3-flash:longanyang（龙安洋 · 自然对话声，v3-flash 推荐）' },
  { value: 'cosyvoice-v3-flash:longxiaochun', label: 'cosyvoice-v3-flash:longxiaochun（龙小淳 · 温柔知性女声）' },
  { value: 'cosyvoice-v2:longxiaochun_v2', label: 'cosyvoice-v2:longxiaochun_v2（龙小淳 v2 · 亲切自然女声）' },
  { value: 'cosyvoice-v2:longxiaoxia_v2', label: 'cosyvoice-v2:longxiaoxia_v2（龙小夏 v2 · 沉稳干练女声）' },
  { value: 'cosyvoice-v2:longwan_v2', label: 'cosyvoice-v2:longwan_v2（龙婉 v2 · 柔和优雅女声）' },
]

function defaultVoiceForProvider(provider: string): string {
  if (provider === 'edge_tts') return EDGE_TTS_VOICES[0].value
  if (provider === 'aliyun_cosyvoice') return ALIYUN_COSYVOICE_VOICES[0].value
  return 'zh-CN-XiaoxiaoNeural'
}

const ttsVoiceOptions = computed<TtsVoiceOption[]>(() => {
  if (form.ttsProvider === 'edge_tts') return EDGE_TTS_VOICES
  if (form.ttsProvider === 'aliyun_cosyvoice') return ALIYUN_COSYVOICE_VOICES
  return []
})

const ttsPreviewActualLabel = computed(() => {
  const p = ttsPreviewResult.value?.actualProvider || ''
  if (p === 'aliyun_cosyvoice') return '阿里云百炼 CosyVoice'
  if (p === 'edge_tts') return '微软 Edge 神经语音'
  if (p === 'browser_tts') return '浏览器原生语音'
  return p || '-'
})

function handleTtsProviderChange(val: string | number | boolean | undefined) {
  const provider = String(val ?? '')
  const current = (form.ttsVoice || '').trim()
  const isAlien =
    provider === 'edge_tts'
      ? current.includes(':') || /cosyvoice/i.test(current)
      : provider === 'aliyun_cosyvoice'
        ? current.startsWith('zh-CN-')
        : false
  if (!current || isAlien) {
    form.ttsVoice = defaultVoiceForProvider(provider)
  }
}

const wecomDeliveryModeHint = computed(() => {
  if (form.pushWecomDeliveryMode === 'webhook') {
    return '仅向企微群机器人 Webhook 推送纪要卡片（保留兼容，不支持企微侧待办状态回写）'
  }
  if (form.pushWecomDeliveryMode === 'app') {
    return '通过企微自建应用向参会人私信纪要卡片，并向责任人私发待办按钮交互卡片（支持卡片原地销项）'
  }
  return '同时向群机器人与参会人/责任人精准私信，双路合并且单路失败不阻断'
})

const pushChannelStatusLabel = computed(() => {
  const feishuOn = form.pushFeishuEnabled === '1'
  const wecomOn = form.pushWecomEnabled === '1'
  if (feishuOn && wecomOn) return '飞书 + 企微双通道开启'
  if (feishuOn) return '仅飞书通道开启'
  if (wecomOn) return `仅企微通道（${form.pushWecomDeliveryMode === 'both' ? '双路' : form.pushWecomDeliveryMode === 'app' ? '自建应用' : '群机器人'}）`
  return '推送通道均已关闭'
})

const pushChannelStatusTagType = computed<'success' | 'warning' | 'info'>(() => {
  const feishuOn = form.pushFeishuEnabled === '1'
  const wecomOn = form.pushWecomEnabled === '1'
  if (feishuOn && wecomOn) return 'success'
  if (feishuOn || wecomOn) return 'warning'
  return 'info'
})

const hasLlmKey = computed(() => Boolean(form.llmApiKeyConfigured || (form.llmApiKey || '').trim()))

const effectiveModeLabel = computed(() => {
  if (hasLlmKey.value) return '云端大模型 (Cloud)'
  return '待配置云端密钥'
})

const effectiveModeTagType = computed<'success' | 'warning' | 'info'>(() => {
  if (hasLlmKey.value) return 'success'
  return 'warning'
})

const feishuTestModeLabel = computed(() => {
  const mode = feishuTestResult.value?.mode || feishuTestResult.value?.feishuMode || feishuConnectTab.value
  if (mode === 'webhook') return '群机器人 Webhook'
  if (mode === 'real') return '飞书应用（Real）'
  if (mode === 'mock') return 'Mock 演示模式'
  return mode || '-'
})

const wecomAppReady = computed(() => {
  return Boolean(
    (form.wecomCorpId || '').trim() &&
      (form.wecomAgentId || '').trim() &&
      (form.wecomSecretConfigured || (form.wecomSecret || '').trim())
  )
})

const feishuBound = computed(() => {
  return Boolean(form.feishuAppId.trim() && form.feishuAppSecretConfigured)
})

const feishuWebhookReady = computed(() => {
  const url = (form.feishuWebhookUrl || '').trim()
  return (
    url.startsWith('https://open.feishu.cn/open-apis/bot/v2/hook/') ||
    url.startsWith('https://open.larksuite.com/open-apis/bot/v2/hook/')
  )
})

const feishuStatusTagType = computed<'success' | 'info' | 'warning'>(() => {
  if (feishuConnectTab.value === 'webhook') {
    return feishuWebhookReady.value ? 'success' : 'info'
  }
  return feishuBound.value ? 'success' : 'info'
})

const feishuStatusTagLabel = computed(() => {
  if (feishuConnectTab.value === 'webhook') {
    return feishuWebhookReady.value ? '群机器人 Webhook 已就绪' : 'Webhook 待填写'
  }
  return feishuBound.value ? '已扫码/凭证绑定' : '未绑定（演示模式）'
})

const qrCodeWidgetStatus = computed<'active' | 'expired' | 'loading'>(() => {
  if (qrStatus.value === 'loading') return 'loading'
  if (qrStatus.value === 'expired' || qrStatus.value === 'denied' || qrStatus.value === 'failed') {
    return 'expired'
  }
  return 'active'
})

function resolveErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message) return err.message
  if (typeof err === 'string' && err) return err
  return fallback
}

function handleDeliveryModeChange(val: string | number | boolean | undefined) {
  const text = String(val ?? '')
  if (text === 'webhook' || text === 'app' || text === 'both') {
    form.pushWecomDeliveryMode = text
  }
}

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
      form.ttsVoice = d.ttsVoice || defaultVoiceForProvider(form.ttsProvider)
      form.slowBrainInterval = Number(d.slowBrainInterval ?? 25)
      form.slowBrainThreshold = Number(d.slowBrainThreshold ?? 8)
      form.slowBrainCooldown = Number(d.slowBrainCooldown ?? 180)
      form.followupWindow = Number(d.followupWindow ?? 10)
      form.feishuMode =
        d.feishuMode === 'webhook' ? 'webhook' : d.feishuMode === 'real' ? 'real' : 'mock'
      form.feishuAppId = d.feishuAppId || ''
      form.feishuAppSecret = d.feishuAppSecret || ''
      form.feishuAppSecretConfigured = Boolean(d.feishuAppSecretConfigured ?? d.hasFeishuAppSecret)
      form.feishuDefaultChatId = d.feishuDefaultChatId || ''
      form.feishuBotName = typeof d.feishuBotName === 'string' ? d.feishuBotName : ''
      form.feishuBotAvatar = typeof d.feishuBotAvatar === 'string' ? d.feishuBotAvatar : ''
      form.feishuWebhookUrl = typeof d.feishuWebhookUrl === 'string' ? d.feishuWebhookUrl : ''
      form.feishuWebhookSecret = typeof d.feishuWebhookSecret === 'string' ? d.feishuWebhookSecret : ''
      form.feishuWebhookSecretConfigured = Boolean(d.feishuWebhookSecretConfigured)
      form.pushFeishuEnabled = String(d.pushFeishuEnabled ?? '1') === '0' ? '0' : '1'
      form.pushWecomEnabled = String(d.pushWecomEnabled ?? '0') === '1' ? '1' : '0'
      form.pushWecomWebhookUrl = typeof d.pushWecomWebhookUrl === 'string' ? d.pushWecomWebhookUrl : ''
      form.pushWecomSecret = typeof d.pushWecomSecret === 'string' ? d.pushWecomSecret : ''
      form.pushWecomSecretConfigured = Boolean(d.pushWecomSecretConfigured)
      form.pushWecomDeliveryMode = normalizeWecomDeliveryMode(d.pushWecomDeliveryMode)
      form.remindUpcomingEnabled = String(d.remindUpcomingEnabled ?? '1') === '0' ? '0' : '1'
      const leadMinutes = Number(d.remindUpcomingLeadMinutes ?? 10)
      form.remindUpcomingLeadMinutes = Number.isFinite(leadMinutes)
        ? Math.min(120, Math.max(1, Math.round(leadMinutes)))
        : 10
      form.remindOverdueEnabled = String(d.remindOverdueEnabled ?? '1') === '0' ? '0' : '1'
      form.wecomMode = 'real'
      form.wecomCorpId = typeof d.wecomCorpId === 'string' ? d.wecomCorpId : ''
      form.wecomAgentId = typeof d.wecomAgentId === 'string' ? d.wecomAgentId : ''
      form.wecomSecret = typeof d.wecomSecret === 'string' ? d.wecomSecret : ''
      form.wecomSecretConfigured = Boolean(d.wecomSecretConfigured)
      form.wecomCallbackToken = typeof d.wecomCallbackToken === 'string' ? d.wecomCallbackToken : ''
      form.wecomCallbackTokenConfigured = Boolean(d.wecomCallbackTokenConfigured)
      form.wecomCallbackAesKey =
        typeof d.wecomCallbackAesKey === 'string' ? d.wecomCallbackAesKey : ''
      form.wecomCallbackAesKeyConfigured = Boolean(d.wecomCallbackAesKeyConfigured)
      form.wecomAppBaseUrl = typeof d.wecomAppBaseUrl === 'string' ? d.wecomAppBaseUrl : ''
      form.wecomDocExportEnabled = String(d.wecomDocExportEnabled ?? '0') === '1' ? '1' : '0'

      // 根据当前保存的模式自动定位标签页（未配置时默认推荐个人号更友好的 Webhook 模式）
      if (form.feishuMode === 'webhook') {
        feishuConnectTab.value = 'webhook'
      } else if (form.feishuMode === 'real' && form.feishuAppId) {
        feishuConnectTab.value = 'real'
      } else if (form.feishuWebhookUrl) {
        feishuConnectTab.value = 'webhook'
      } else {
        feishuConnectTab.value = 'webhook'
      }
    }
  } finally {
    loading.value = false
  }
}

async function loadChats(showFeedback = false) {
  loadingChats.value = true
  try {
    const res = await listFeishuChats(showFeedback)
    feishuChats.value = unwrapListResponse(res)
    if (showFeedback) {
      if (feishuChats.value.length > 0) {
        modal.msgSuccess(`已刷新，获取到 ${feishuChats.value.length} 个可用飞书群`)
      } else {
        modal.msgWarning('当前未查到机器人所在的飞书群，请先将机器人拉入目标群')
      }
    }
  } catch {
    feishuChats.value = []
  } finally {
    loadingChats.value = false
  }
}

function clearQrTimers() {
  if (qrPollTimer !== null) {
    clearTimeout(qrPollTimer)
    qrPollTimer = null
  }
  if (qrCloseTimer !== null) {
    clearTimeout(qrCloseTimer)
    qrCloseTimer = null
  }
}

function openQrBindDialog() {
  qrDialogOpen.value = true
  void startQrBindSession()
}

function handleQrBrandChange(val: string | number | boolean | undefined) {
  qrBrand.value = val === 'lark' ? 'lark' : 'feishu'
  void startQrBindSession()
}

function handleQrDialogClose() {
  qrSessionSeq += 1
  clearQrTimers()
  qrSessionId.value = ''
}

function openQrLinkInBrowser() {
  if (!qrVerificationUri.value) return
  window.open(qrVerificationUri.value, '_blank', 'noopener,noreferrer')
}

async function copyFeishuAppId() {
  const appId = form.feishuAppId.trim()
  if (!appId) return
  try {
    await navigator.clipboard.writeText(appId)
    modal.msgSuccess(`已复制飞书应用 ID：${appId}`)
  } catch {
    modal.msg(`飞书应用 ID：${appId}`)
  }
}

async function startQrBindSession() {
  const seq = ++qrSessionSeq
  clearQrTimers()
  qrStatus.value = 'loading'
  qrStatusMessage.value = '正在向飞书申请扫码二维码...'
  qrSessionId.value = ''
  qrVerificationUri.value = ''
  qrUserCode.value = ''
  qrBoundAppId.value = ''
  qrBoundBotName.value = ''

  try {
    const res = await startFeishuQrBind(qrBrand.value)
    if (seq !== qrSessionSeq || !qrDialogOpen.value) return
    const data = res.data
    if (!data?.sessionId || !data?.verificationUri) {
      qrStatus.value = 'failed'
      qrStatusMessage.value = '未获取到有效的飞书扫码链接，请点击刷新重试'
      return
    }
    qrSessionId.value = data.sessionId
    qrVerificationUri.value = data.verificationUri
    qrUserCode.value = data.userCode || ''
    qrPollIntervalSec.value = Math.max(3, Number(data.interval || 5))
    qrStatus.value = 'pending'
    qrStatusMessage.value = '请使用手机飞书扫码并在手机端确认授权'
    scheduleQrPoll(seq, qrPollIntervalSec.value * 1000)
  } catch (err) {
    if (seq !== qrSessionSeq || !qrDialogOpen.value) return
    qrStatus.value = 'failed'
    qrStatusMessage.value =
      err instanceof Error && err.message ? err.message : '发起飞书扫码失败，请检查网络或重试'
  }
}

function scheduleQrPoll(seq: number, delayMs: number) {
  clearQrTimers()
  qrPollTimer = setTimeout(() => {
    void pollQrStatus(seq)
  }, delayMs)
}

async function pollQrStatus(seq: number) {
  if (seq !== qrSessionSeq || !qrDialogOpen.value || !qrSessionId.value) return
  try {
    const res = await pollFeishuQrBind(qrSessionId.value)
    if (seq !== qrSessionSeq || !qrDialogOpen.value) return
    const data = res.data
    if (!data) {
      scheduleQrPoll(seq, qrPollIntervalSec.value * 1000)
      return
    }

    const nextSec = Math.max(3, Number(data.interval || qrPollIntervalSec.value || 5))
    qrPollIntervalSec.value = nextSec

    if (data.status === 'pending') {
      qrStatus.value = 'pending'
      qrStatusMessage.value = data.message || '等待手机飞书扫码并点击确认...'
      scheduleQrPoll(seq, nextSec * 1000)
      return
    }

    if (data.status === 'completed') {
      clearQrTimers()
      qrStatus.value = 'completed'
      qrBoundAppId.value = data.appId || ''
      qrBoundBotName.value = data.botName || ''
      qrStatusMessage.value = data.message || '飞书扫码绑定成功'
      modal.msgSuccess('飞书扫码绑定成功，凭证已自动保存并生效')

      await loadConfig()
      if (Array.isArray(data.chats)) {
        feishuChats.value = data.chats
        if (!form.feishuDefaultChatId && data.chats.length > 0) {
          form.feishuDefaultChatId = data.chats[0].chatId
        }
      } else {
        await loadChats()
      }

      qrCloseTimer = setTimeout(() => {
        if (seq === qrSessionSeq) {
          qrDialogOpen.value = false
        }
      }, 1400)
      return
    }

    clearQrTimers()
    if (data.status === 'denied') {
      qrStatus.value = 'denied'
      qrStatusMessage.value = data.message || '已在手机端取消授权，请点击刷新重试'
    } else if (data.status === 'expired') {
      qrStatus.value = 'expired'
      qrStatusMessage.value = data.message || '二维码已过期，请点击刷新重新生成'
    } else {
      qrStatus.value = 'failed'
      qrStatusMessage.value = data.message || '扫码绑定未完成，请刷新二维码重试'
    }
  } catch {
    if (seq !== qrSessionSeq || !qrDialogOpen.value) return
    // 偶发网络抖动继续按间隔重试，不中断用户扫码
    scheduleQrPoll(seq, (qrPollIntervalSec.value + 2) * 1000)
  }
}

async function handleUnbindFeishu() {
  try {
    await modal.confirm('确认解除当前飞书应用绑定吗？解除后将清空已保存的飞书凭证并切回演示模式。')
  } catch {
    return
  }
  unbinding.value = true
  try {
    await unbindFeishuConfig()
    modal.msgSuccess('已解除飞书绑定')
    await loadConfig()
    await loadChats()
  } finally {
    unbinding.value = false
  }
}

function selectFeishuTab(tab: 'webhook' | 'real') {
  feishuConnectTab.value = tab
  form.feishuMode = tab
}

async function handleTestLlm() {
  testingLlm.value = true
  try {
    const res = await testMeetingLlmConfig({
      llmProvider: form.llmProvider,
      llmBaseUrl: form.llmBaseUrl,
      llmApiKey: form.llmApiKey,
      llmFastModel: form.llmFastModel,
      llmStrongModel: form.llmStrongModel,
      llmFallbackModel: form.llmFallbackModel,
    })
    const data = res.data
    if (!data) throw new Error(res.msg || '大模型连通测试失败')
    llmTestResult.value = data
    if (data.effectiveMode) {
      form.effectiveMode = data.effectiveMode
    }
    const latency = data.latencyMs ?? data.llmLatencyMs ?? 0
    if (data.ok || data.llmOk) {
      modal.msgSuccess(`大模型连通正常（${latency}ms）`)
    } else {
      modal.msgWarning(data.message || data.llmMessage || '大模型连通测试失败')
    }
  } catch (err) {
    llmTestResult.value = {
      ok: false,
      latencyMs: 0,
      message: resolveErrorMessage(err, '大模型连通测试失败'),
    }
  } finally {
    testingLlm.value = false
  }
}

async function handleTestSpeech() {
  testingSpeech.value = true
  try {
    const res = await testMeetingSpeechConfig({
      llmBaseUrl: form.llmBaseUrl,
      llmApiKey: form.llmApiKey,
      asrProvider: form.asrProvider,
      asrModel: form.asrModel,
      ttsProvider: form.ttsProvider,
      ttsVoice: form.ttsVoice,
    })
    const data = res.data
    if (!data) throw new Error(res.msg || '语音识别连通测试失败')
    speechTestResult.value = data
    const latency = data.latencyMs ?? data.asrLatencyMs ?? 0
    if (data.ok || data.asrOk) {
      modal.msgSuccess(`语音识别（ASR）连通正常（${latency}ms）`)
    } else {
      modal.msgWarning(data.message || data.asrMessage || '语音识别连通测试失败')
    }
  } catch (err) {
    speechTestResult.value = {
      ok: false,
      latencyMs: 0,
      message: resolveErrorMessage(err, '语音识别连通测试失败'),
    }
  } finally {
    testingSpeech.value = false
  }
}

async function handleTestFeishuApp() {
  testingFeishuApp.value = true
  try {
    const res = await testFeishuConfig({
      feishuMode: 'real',
      feishuAppId: form.feishuAppId,
      feishuAppSecret: form.feishuAppSecret,
    })
    const data = res.data
    if (!data) throw new Error(res.msg || '飞书应用连通测试失败')
    feishuTestResult.value = data
    if (data.ok) {
      modal.msgSuccess(`飞书应用连通正常（${data.latencyMs ?? 0}ms）`)
    } else {
      modal.msgWarning(data.message || '飞书应用连通测试失败')
    }
  } catch (err) {
    feishuTestResult.value = {
      ok: false,
      mode: 'real',
      latencyMs: 0,
      message: resolveErrorMessage(err, '飞书应用连通测试失败'),
    }
  } finally {
    testingFeishuApp.value = false
  }
}

async function handleTestWebhook() {
  const url = (form.feishuWebhookUrl || '').trim()
  if (!url) {
    const message = '请先粘贴飞书群自定义机器人的 Webhook 地址'
    feishuTestResult.value = { ok: false, mode: 'webhook', latencyMs: 0, message }
    modal.msgWarning(message)
    return
  }
  testingWebhook.value = true
  try {
    const res = await testFeishuWebhook({
      webhookUrl: url,
      webhookSecret: form.feishuWebhookSecret || undefined,
    })
    const data = res.data
    const latency = data?.latencyMs ?? 0
    const message = data?.message || res.msg || '测试卡片已发送'
    const ok = Boolean(data?.ok ?? true)
    feishuTestResult.value = { ok, mode: 'webhook', latencyMs: latency, message }
    if (ok) {
      modal.msgSuccess(`${message}（${latency}ms）`)
    } else {
      modal.msgWarning(message)
    }
  } catch (err) {
    const message = resolveErrorMessage(err, '飞书 Webhook 连通测试失败')
    feishuTestResult.value = { ok: false, mode: 'webhook', latencyMs: 0, message }
  } finally {
    testingWebhook.value = false
  }
}

async function handleTestWecom() {
  const url = (form.pushWecomWebhookUrl || '').trim()
  if (!url) {
    const message = '请先填写企业微信群机器人 Webhook 地址'
    wecomWebhookTestResult.value = { ok: false, latencyMs: 0, message }
    modal.msgWarning(message)
    return
  }
  testingWecom.value = true
  try {
    const res = await testWecomWebhook({
      webhookUrl: url,
      webhookSecret: form.pushWecomSecret || undefined,
    })
    const data = res.data
    const latency = data?.latencyMs ?? 0
    const message = data?.message || res.msg || '企微群机器人测试消息已发送'
    const ok = Boolean(data?.ok ?? true)
    wecomWebhookTestResult.value = { ok, latencyMs: latency, message }
    if (ok) {
      modal.msgSuccess(`${message}（${latency}ms）`)
    } else {
      modal.msgWarning(message)
    }
  } catch (err) {
    wecomWebhookTestResult.value = {
      ok: false,
      latencyMs: 0,
      message: resolveErrorMessage(err, '企微群机器人连通测试失败'),
    }
  } finally {
    testingWecom.value = false
  }
}

async function handleTestWecomApp() {
  if (!wecomAppReady.value) {
    modal.msgWarning('请先填写企微自建应用的 CorpID、AgentID 和应用 Secret 并保存')
    return
  }
  testingWecomApp.value = true
  try {
    const res = await testWecomApp({
      corpId: form.wecomCorpId,
      agentId: form.wecomAgentId,
      secret: form.wecomSecret,
    })
    const data = res.data
    if (!data) throw new Error(res.msg || '企微自建应用连通测试失败')
    const message = data.message || res.msg || '企微自建应用连通正常'
    const ok = Boolean(data.ok ?? true)
    wecomAppTestResult.value = {
      ok,
      mode: data.mode || 'real',
      latencyMs: data.latencyMs ?? 0,
      message,
      token: data.token,
      jsapiTicket: data.jsapiTicket,
    }
    if (ok) {
      modal.msgSuccess(`${message}（${data.latencyMs ?? 0}ms）`)
    } else {
      modal.msgWarning(message)
    }
  } catch (err) {
    wecomAppTestResult.value = {
      ok: false,
      mode: 'real',
      latencyMs: 0,
      message: resolveErrorMessage(err, '企微自建应用连通测试失败'),
    }
  } finally {
    testingWecomApp.value = false
  }
}

function disposeTtsPreviewAudio() {
  if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
    try {
      window.speechSynthesis.cancel()
    } catch {
      // ignore
    }
  }
  if (ttsPreviewAudio) {
    try {
      ttsPreviewAudio.pause()
      ttsPreviewAudio.src = ''
    } catch {
      // ignore
    }
    ttsPreviewAudio = null
  }
  ttsPreviewPlaying.value = false
}

function playPreviewBrowserSpeech(text: string) {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) {
    ttsPreviewPlaying.value = false
    return
  }
  const utter = new SpeechSynthesisUtterance(text)
  utter.lang = 'zh-CN'
  utter.rate = 1.0
  utter.pitch = 1.0
  utter.onend = () => {
    ttsPreviewPlaying.value = false
  }
  utter.onerror = () => {
    ttsPreviewPlaying.value = false
  }
  ttsPreviewPlaying.value = true
  try {
    window.speechSynthesis.speak(utter)
  } catch {
    ttsPreviewPlaying.value = false
  }
}

async function handlePreviewTts() {
  if (ttsPreviewPlaying.value) {
    disposeTtsPreviewAudio()
    return
  }
  disposeTtsPreviewAudio()
  ttsPreviewLoading.value = true
  try {
    const res = await previewMeetingTts({
      mode: form.mode,
      llmBaseUrl: form.llmBaseUrl,
      llmApiKey: form.llmApiKey || undefined,
      ttsProvider: form.ttsProvider,
      ttsVoice: form.ttsVoice,
      sampleText: '大家好，我是小美同学，将为大家提供实时会议纪要、风险提醒与待办跟进。',
    })
    if (ttsPreviewDestroyed) return
    const data = res.data
    if (!data) throw new Error(res.msg || '试听接口未返回结果')
    ttsPreviewResult.value = data
    if (!data.ok) {
      modal.msgWarning(data.message || '试听生成失败')
      return
    }
    if (data.audioFormat === 'mp3' && data.audioBase64) {
      const audio = new Audio(`data:audio/mp3;base64,${data.audioBase64}`)
      ttsPreviewAudio = audio
      ttsPreviewPlaying.value = true
      audio.onended = () => {
        if (ttsPreviewAudio === audio) {
          ttsPreviewAudio = null
          ttsPreviewPlaying.value = false
        }
      }
      audio.onerror = () => {
        if (ttsPreviewAudio === audio) {
          ttsPreviewAudio = null
          ttsPreviewPlaying.value = false
        }
      }
      audio.play().catch(() => {
        if (ttsPreviewAudio === audio) {
          ttsPreviewAudio = null
          ttsPreviewPlaying.value = false
        }
        modal.msgWarning('浏览器自动播放受限，请再次点击「试听小美声音」播放')
      })
    } else {
      playPreviewBrowserSpeech(
        '大家好，我是小美同学，将为大家提供实时会议纪要、风险提醒与待办跟进。'
      )
    }
  } catch (err) {
    if (ttsPreviewDestroyed) return
    const message = resolveErrorMessage(err, '试听小美声音失败')
    ttsPreviewResult.value = {
      ok: false,
      requestedProvider: form.ttsProvider,
      actualProvider: '',
      voice: form.ttsVoice,
      audioFormat: '',
      audioBase64: '',
      latencyMs: 0,
      fallbackUsed: false,
      message,
    }
    modal.msgWarning(message)
  } finally {
    ttsPreviewLoading.value = false
  }
}

async function handleSave() {
  saving.value = true
  try {
    let resolvedFeishuMode: 'mock' | 'real' | 'webhook' = 'mock'
    if (feishuConnectTab.value === 'webhook') {
      resolvedFeishuMode = (form.feishuWebhookUrl || '').trim() ? 'webhook' : 'mock'
    } else {
      const hasFeishuCreds = Boolean(
        form.feishuAppId.trim() && (form.feishuAppSecret.trim() || form.feishuAppSecretConfigured)
      )
      resolvedFeishuMode = hasFeishuCreds ? 'real' : 'mock'
    }
    const payload: MeetingAIConfig = {
      ...form,
      feishuMode: resolvedFeishuMode,
      wecomMode: 'real',
    }
    await updateMeetingAIConfig(payload)
    modal.msgSuccess('AI 引擎与推送通道配置已保存并刷新生效')
    await loadConfig()
    await loadChats()
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  loadConfig()
  loadChats()
})

onBeforeUnmount(() => {
  qrSessionSeq += 1
  clearQrTimers()
  ttsPreviewDestroyed = true
  disposeTtsPreviewAudio()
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

.inline-test-alert {
  margin-bottom: 14px;
  border-radius: 10px;
}

.inline-test-detail {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 16px;
  margin-top: 4px;
  font-size: 13px;
  line-height: 1.5;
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

  .card-head-wrap {
    flex-wrap: wrap;
  }

  .card-head-actions {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 10px;
  }

  .card-head-title-group {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    min-width: 0;
  }

  .card-title {
    font-size: 15px;
    font-weight: 700;
    color: #0f172a;
  }

  .card-title-group {
    display: flex;
    align-items: center;
    gap: 10px;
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

.feishu-mode-switcher {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 18px;
}

.mode-option-card {
  padding: 13px 15px;
  border-radius: 12px;
  border: 1.5px solid #e2e8f0;
  background: #f8fafc;
  cursor: pointer;
  transition:
    border-color 0.18s ease,
    background-color 0.18s ease,
    box-shadow 0.18s ease;

  &:hover {
    border-color: #93c5fd;
    background: #ffffff;
  }

  &.is-active {
    border-color: #3b82f6;
    background: linear-gradient(135deg, #eff6ff 0%, #f5f3ff 100%);
    box-shadow: 0 4px 14px -6px rgba(37, 99, 235, 0.28);
  }

  .mode-option-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 6px;
  }

  .mode-option-title {
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }

  .mode-option-desc {
    font-size: 12px;
    line-height: 1.5;
    color: #475569;
  }
}

.feishu-webhook-panel {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.webhook-guide-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 10px 14px;
  margin-bottom: 14px;
  border-radius: 10px;
  background: #f0fdf4;
  border: 1px solid #bbf7d0;
  font-size: 12px;
  line-height: 1.55;
  color: #166534;

  .guide-badge {
    padding: 1px 7px;
    border-radius: 999px;
    font-weight: 700;
    background: rgba(16, 185, 129, 0.16);
    color: #047857;
  }
}

.webhook-url-row {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;

  .el-input {
    flex: 1;
  }
}

.feishu-bind-banner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 18px;
  margin-bottom: 18px;
  border-radius: 12px;
  background: linear-gradient(135deg, #f0f7ff 0%, #f5f3ff 100%);
  border: 1px solid #dbeafe;

  &.is-bound {
    background: linear-gradient(135deg, #ecfdf5 0%, #f0f9ff 100%);
    border-color: #a7f3d0;
  }

  .feishu-bind-info {
    display: flex;
    align-items: flex-start;
    gap: 12px;
    min-width: 0;
  }

  .feishu-bind-icon {
    width: 40px;
    height: 40px;
    border-radius: 11px;
    display: flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    overflow: hidden;
    background: rgba(59, 130, 246, 0.12);
    color: #2563eb;
  }

  .feishu-bot-avatar {
    width: 100%;
    height: 100%;
    object-fit: cover;
    display: block;
  }

  &.is-bound .feishu-bind-icon {
    background: rgba(16, 185, 129, 0.14);
    color: #059669;
  }

  .feishu-bind-text {
    display: flex;
    flex-direction: column;
    gap: 4px;
    min-width: 0;
  }

  .feishu-bind-title {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    font-size: 14px;
    font-weight: 700;
    color: #0f172a;
  }

  .feishu-bind-desc {
    font-size: 12px;
    line-height: 1.5;
    color: #475569;
  }

  .feishu-bind-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-shrink: 0;
  }
}

.bot-name-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 9px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  background: rgba(16, 185, 129, 0.14);
  color: #047857;
  border: 1px solid rgba(16, 185, 129, 0.28);
}

.app-id-pill {
  padding: 2px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  background: rgba(15, 23, 42, 0.06);
  color: #0f172a;

  &.is-clickable {
    cursor: pointer;
    transition: background-color 0.16s ease;

    &:hover {
      background: rgba(15, 23, 42, 0.11);
    }
  }
}

.feishu-chat-item {
  margin-bottom: 14px;
}

.chat-option-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;

  .chat-option-name {
    font-weight: 500;
  }

  .chat-option-meta {
    font-size: 12px;
    color: #94a3b8;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }
}

.chat-empty-hint {
  margin-top: 6px;
  font-size: 12px;
  line-height: 1.5;
  color: #64748b;
}

.feishu-manual-collapse {
  border-top: 1px dashed #e2e8f0;
  border-bottom: none;
  margin-top: 4px;

  :deep(.el-collapse-item__header) {
    height: 40px;
    border-bottom: none;
    background: transparent;
  }

  :deep(.el-collapse-item__wrap) {
    border-bottom: none;
    background: transparent;
  }

  :deep(.el-collapse-item__content) {
    padding: 12px 0 0;
  }

  .manual-collapse-title {
    font-size: 12px;
    font-weight: 500;
    color: #64748b;
  }
}

.qr-bind-body {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 14px;
  padding: 4px 4px 2px;
}

.qr-brand-bar {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  border-radius: 10px;
  background: rgba(148, 163, 184, 0.1);

  .qr-brand-label {
    font-size: 12px;
    font-weight: 600;
    color: #475569;
  }
}

.qr-stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  width: 100%;
}

.qr-canvas-frame {
  padding: 12px;
  border-radius: 16px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  box-shadow: 0 8px 24px -10px rgba(15, 23, 42, 0.16);
}

.qr-status-pill {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  padding: 6px 14px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 500;
  background: rgba(59, 130, 246, 0.1);
  color: #1d4ed8;

  &.is-expired,
  &.is-denied,
  &.is-failed {
    background: rgba(239, 68, 68, 0.1);
    color: #dc2626;
  }

  .status-dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: currentColor;
    animation: qr-pulse 1.4s ease-in-out infinite;
  }
}

@keyframes qr-pulse {
  0%,
  100% {
    opacity: 1;
    transform: scale(1);
  }
  50% {
    opacity: 0.35;
    transform: scale(0.75);
  }
}

.qr-code-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  justify-content: center;
  gap: 6px;
  font-size: 12px;
  color: #64748b;

  .qr-user-code {
    padding: 2px 8px;
    border-radius: 6px;
    font-weight: 700;
    letter-spacing: 0.06em;
    background: rgba(15, 23, 42, 0.06);
    color: #0f172a;
    font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  }
}

.qr-success-box {
  width: 100%;
  padding: 28px 16px;
  border-radius: 14px;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  background: rgba(16, 185, 129, 0.1);
  border: 1px solid rgba(16, 185, 129, 0.28);

  .qr-success-icon {
    color: #10b981;
  }

  .qr-success-title {
    font-size: 16px;
    font-weight: 700;
    color: #047857;
  }

  .qr-success-sub {
    font-size: 12px;
    color: #334155;
  }
}

.qr-steps {
  width: 100%;
  margin: 2px 0 0;
  padding: 12px 14px 12px 30px;
  border-radius: 12px;
  background: rgba(148, 163, 184, 0.09);
  font-size: 12px;
  line-height: 1.7;
  color: #475569;
}

.qr-dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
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

.speech-head-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
}

.tts-preview-result {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 14px;
  margin-top: 4px;
  padding: 9px 12px;
  border-radius: 10px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
  font-size: 12px;
  line-height: 1.5;
  color: #475569;

  .tts-preview-msg {
    color: #64748b;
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

.push-channel-grid {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.push-inline-tip {
  margin-left: 12px;
}

.channel-config-panel {
  margin-top: 6px;
  padding: 14px 16px 4px;
  border-radius: 12px;
  background: #f8fafc;
  border: 1px solid #e2e8f0;
}

.feishu-config-panel {
  margin-bottom: 14px;
}

.channel-panel-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.channel-panel-title-group {
  display: flex;
  align-items: center;
  gap: 8px;
}

.channel-panel-title {
  font-size: 13px;
  font-weight: 700;
  color: #0f172a;
}

.wecom-switch-item {
  margin-top: 4px;
}

.wecom-config-panel {
  padding-top: 12px;
}

.delivery-mode-wrap {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.mode-hint {
  line-height: 1.5;
}

.push-sub-group {
  margin: 4px 0 16px;
  padding: 12px 14px 2px;
  border-radius: 12px;
  background: #ffffff;
  border: 1px dashed #cbd5e1;

  .sub-group-title {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 12px;
    font-size: 13px;
    font-weight: 700;
    color: #0f172a;
  }
}

.remind-group {
  margin-top: 8px;
  border-style: solid;
  border-color: #dbeafe;
  background: #f8fbff;
}

.remind-tip {
  margin-top: -4px;
  padding-bottom: 12px;
  line-height: 1.55;
}

@media (max-width: 768px) {
  .config-header {
    flex-direction: column;
    align-items: stretch;
    padding: 14px 16px;
  }

  .config-header .header-actions {
    flex-wrap: wrap;
  }

  .config-card .card-head {
    align-items: flex-start;
    flex-wrap: wrap;
  }

  .config-card .preset-btns {
    flex-wrap: wrap;
  }

  .feishu-mode-switcher {
    grid-template-columns: 1fr;
  }

  .feishu-bind-banner {
    flex-direction: column;
    align-items: flex-start;
  }

  .feishu-bind-actions {
    flex-wrap: wrap;
  }

  .webhook-url-row {
    flex-wrap: wrap;
  }

  .webhook-url-row .el-button {
    margin-left: 0;
  }

  .channel-panel-head {
    flex-wrap: wrap;
  }

  .push-inline-tip {
    display: block;
    margin-left: 0;
    margin-top: 4px;
  }

  .config-footer {
    flex-wrap: wrap;
    justify-content: stretch;
  }

  .config-footer .el-button {
    flex: 1;
    margin-left: 0;
  }

  :deep(.config-form .el-form-item) {
    display: block;
  }

  :deep(.config-form .el-form-item__label) {
    width: auto !important;
    justify-content: flex-start;
    margin-bottom: 6px;
    line-height: 1.4;
  }

  :deep(.config-form .el-form-item__content) {
    margin-left: 0 !important;
  }
}
</style>
