<template>
  <div
    class="xiaomei-avatar-stage"
    :class="[isStandby ? 'is-standby' : `is-${state}`, `mode-${rendererMode}`]"
  >
    <!-- 顶部状态与预警悬浮条 -->
    <div class="stage-badges">
      <div
        class="state-pill"
        :class="isStandby ? 'pill-standby' : `pill-${state}`"
      >
        <span class="state-dot" />
        <span class="state-label">{{ stateLabel }}</span>
        <span
          v-if="state === 'followup' && followupRemainSec > 0"
          class="followup-timer"
        >
          · 追问免唤醒倒计时 {{ followupRemainSec }}s
        </span>
      </div>
      <div
        class="renderer-tag"
        title="插件式渲染器：当前为 2D SVG + Canvas 驱动，预留 Live2D / WebRTC 扩展接口"
      >
        小美 · 2D 实时数字人
      </div>
    </div>

    <!-- 预警举手气泡卡片 -->
    <transition name="alert-pop">
      <div
        v-if="state === 'alert' && alertTitle"
        class="alert-bubble"
      >
        <div class="alert-bubble-head">
          <span class="alert-icon">!</span>
          <span>慢脑主动预警</span>
        </div>
        <div class="alert-bubble-title">{{ alertTitle }}</div>
      </div>
    </transition>

    <!-- 中心舞台：Canvas 声波光环 + 精致矢量 2D 数字人 -->
    <div class="avatar-canvas-wrap">
      <canvas
        ref="haloCanvasRef"
        class="halo-canvas"
      />

      <!-- 思考脉冲三光点 -->
      <transition name="fade-soft">
        <div
          v-if="state === 'thinking'"
          class="thinking-dots"
        >
          <span class="dot d1" />
          <span class="dot d2" />
          <span class="dot d3" />
        </div>
      </transition>

      <!-- 2D 职业女助理矢量 SVG -->
      <svg
        class="avatar-svg"
        viewBox="0 0 320 320"
        xmlns="http://www.w3.org/2000/svg"
        role="img"
        aria-label="小美同学智能会议数字人"
      >
        <defs>
          <radialGradient
            id="xmBgAura"
            cx="50%"
            cy="45%"
            r="52%"
          >
            <stop
              offset="0%"
              :stop-color="auraInnerColor"
              stop-opacity="0.28"
            />
            <stop
              offset="75%"
              :stop-color="auraOuterColor"
              stop-opacity="0.08"
            />
            <stop
              offset="100%"
              :stop-color="auraOuterColor"
              stop-opacity="0"
            />
          </radialGradient>

          <linearGradient
            id="xmHairGrad"
            x1="0%"
            y1="0%"
            x2="100%"
            y2="100%"
          >
            <stop
              offset="0%"
              stop-color="#2F2633"
            />
            <stop
              offset="55%"
              stop-color="#1E1824"
            />
            <stop
              offset="100%"
              stop-color="#3B2E3F"
            />
          </linearGradient>

          <linearGradient
            id="xmHairShine"
            x1="0%"
            y1="0%"
            x2="100%"
            y2="0%"
          >
            <stop
              offset="0%"
              stop-color="#FFFFFF"
              stop-opacity="0"
            />
            <stop
              offset="50%"
              stop-color="#D9C7E8"
              stop-opacity="0.26"
            />
            <stop
              offset="100%"
              stop-color="#FFFFFF"
              stop-opacity="0"
            />
          </linearGradient>

          <linearGradient
            id="xmSkinGrad"
            x1="0%"
            y1="0%"
            x2="0%"
            y2="100%"
          >
            <stop
              offset="0%"
              stop-color="#FFEADF"
            />
            <stop
              offset="65%"
              stop-color="#FAD8C7"
            />
            <stop
              offset="100%"
              stop-color="#F1C3AE"
            />
          </linearGradient>

          <linearGradient
            id="xmBlazerGrad"
            x1="0%"
            y1="0%"
            x2="100%"
            y2="100%"
          >
            <stop
              offset="0%"
              stop-color="#1F3A52"
            />
            <stop
              offset="100%"
              stop-color="#102537"
            />
          </linearGradient>

          <linearGradient
            id="xmBlouseGrad"
            x1="0%"
            y1="0%"
            x2="0%"
            y2="100%"
          >
            <stop
              offset="0%"
              stop-color="#FFFFFF"
            />
            <stop
              offset="100%"
              stop-color="#E7EFF5"
            />
          </linearGradient>

          <clipPath id="xmCircleClip">
            <circle
              cx="160"
              cy="160"
              r="116"
            />
          </clipPath>
        </defs>

        <!-- 背景底盘圆 -->
        <circle
          cx="160"
          cy="160"
          r="118"
          fill="#F8FAFC"
          :stroke="ringBorderColor"
          stroke-width="2.5"
        />
        <circle
          cx="160"
          cy="160"
          r="115"
          fill="url(#xmBgAura)"
        />

        <!-- 裁剪内的数字人本体（带呼吸起伏） -->
        <g clip-path="url(#xmCircleClip)">
          <g :transform="`translate(0, ${breathOffsetY.toFixed(2)})`">
            <!-- 后层长发轮廓 -->
            <path
              d="M94 134 C86 178, 92 226, 108 258 L212 258 C228 226, 234 178, 226 134 C220 88, 194 64, 160 64 C126 64, 100 88, 94 134 Z"
              fill="url(#xmHairGrad)"
            />

            <!-- 肩膀与职业西装外套 -->
            <path
              d="M72 288 C78 242, 106 226, 134 220 L186 220 C214 226, 242 242, 248 288 Z"
              fill="url(#xmBlazerGrad)"
            />
            <!-- 白色职业衬衫内搭 -->
            <path
              d="M135 218 L160 258 L185 218 Z"
              fill="url(#xmBlouseGrad)"
            />
            <!-- 西装翻领细节 -->
            <path
              d="M135 218 L120 232 L134 246 L154 268 L160 258 Z"
              fill="#2B4C6A"
            />
            <path
              d="M185 218 L200 232 L186 246 L166 268 L160 258 Z"
              fill="#2B4C6A"
            />
            <!-- 精致青绿工牌胸针 -->
            <circle
              cx="196"
              cy="252"
              r="4.2"
              :fill="accentPinColor"
            />
            <circle
              cx="196"
              cy="252"
              r="1.8"
              fill="#FFFFFF"
            />

            <!-- 颈部与颈部阴影 -->
            <path
              d="M146 196 L174 196 L177 224 C168 232, 152 232, 143 224 Z"
              fill="url(#xmSkinGrad)"
            />
            <path
              d="M147 204 Q160 214 173 204 L173 212 Q160 220 147 212 Z"
              fill="#E5B29A"
              opacity="0.5"
            />

            <!-- 头部组（支持轻微倾斜表达专注/倾听） -->
            <g :transform="`rotate(${headTiltDeg.toFixed(2)} 160 154)`">
              <!-- 左右耳朵 -->
              <ellipse
                cx="109"
                cy="154"
                rx="8.5"
                ry="12.5"
                fill="#F7CFBC"
              />
              <ellipse
                cx="211"
                cy="154"
                rx="8.5"
                ry="12.5"
                fill="#F7CFBC"
              />

              <!-- 右耳精致蓝牙智能耳麦（呼应会议助理定位） -->
              <rect
                x="208"
                y="147"
                width="6"
                height="16"
                rx="3"
                fill="#0F766E"
              />
              <circle
                cx="211"
                cy="155"
                r="1.8"
                :fill="isStandby ? '#94A3B8' : state === 'speaking' || state === 'listening' ? '#5EEAD4' : '#FCD34D'"
              />

              <!-- 脸庞椭圆轮廓 -->
              <path
                d="M111 136 C111 102, 132 88, 160 88 C188 88, 209 102, 209 136 C209 175, 187 205, 160 205 C133 205, 111 175, 111 136 Z"
                fill="url(#xmSkinGrad)"
              />

              <!-- 温和腮红 -->
              <ellipse
                cx="129"
                cy="165"
                rx="11"
                ry="5.5"
                fill="#F48FB1"
                opacity="0.22"
              />
              <ellipse
                cx="191"
                cy="165"
                rx="11"
                ry="5.5"
                fill="#F48FB1"
                opacity="0.22"
              />

              <!-- 眉毛（随状态微动） -->
              <path
                :d="leftBrowPath"
                fill="none"
                stroke="#3A2A35"
                stroke-width="2.8"
                stroke-linecap="round"
              />
              <path
                :d="rightBrowPath"
                fill="none"
                stroke="#3A2A35"
                stroke-width="2.8"
                stroke-linecap="round"
              />

              <!-- 左眼 -->
              <g :transform="`translate(137, 147)`">
                <g v-if="blinkProgress < 0.85">
                  <ellipse
                    cx="0"
                    cy="0"
                    rx="10.5"
                    :ry="Math.max(1.2, 8.6 * (1 - blinkProgress))"
                    fill="#FFFFFF"
                  />
                  <circle
                    :cx="gazeX"
                    :cy="gazeY"
                    r="5.6"
                    fill="#261C2C"
                  />
                  <circle
                    :cx="gazeX + 1.8"
                    :cy="gazeY - 2.1"
                    r="2.1"
                    fill="#FFFFFF"
                  />
                  <circle
                    :cx="gazeX - 1.6"
                    :cy="gazeY + 1.8"
                    r="1.1"
                    fill="#C4B5FD"
                    opacity="0.7"
                  />
                  <path
                    d="M-11 -1 Q0 -10.5 11 -1"
                    fill="none"
                    stroke="#241926"
                    stroke-width="2.6"
                    stroke-linecap="round"
                  />
                </g>
                <path
                  v-else
                  d="M-10 1 Q0 5 10 1"
                  fill="none"
                  stroke="#241926"
                  stroke-width="2.6"
                  stroke-linecap="round"
                />
              </g>

              <!-- 右眼 -->
              <g :transform="`translate(183, 147)`">
                <g v-if="blinkProgress < 0.85">
                  <ellipse
                    cx="0"
                    cy="0"
                    rx="10.5"
                    :ry="Math.max(1.2, 8.6 * (1 - blinkProgress))"
                    fill="#FFFFFF"
                  />
                  <circle
                    :cx="gazeX"
                    :cy="gazeY"
                    r="5.6"
                    fill="#261C2C"
                  />
                  <circle
                    :cx="gazeX + 1.8"
                    :cy="gazeY - 2.1"
                    r="2.1"
                    fill="#FFFFFF"
                  />
                  <circle
                    :cx="gazeX - 1.6"
                    :cy="gazeY + 1.8"
                    r="1.1"
                    fill="#C4B5FD"
                    opacity="0.7"
                  />
                  <path
                    d="M-11 -1 Q0 -10.5 11 -1"
                    fill="none"
                    stroke="#241926"
                    stroke-width="2.6"
                    stroke-linecap="round"
                  />
                </g>
                <path
                  v-else
                  d="M-10 1 Q0 5 10 1"
                  fill="none"
                  stroke="#241926"
                  stroke-width="2.6"
                  stroke-linecap="round"
                />
              </g>

              <!-- 精致鼻影 -->
              <path
                d="M159 156 Q157 164 161 166"
                fill="none"
                stroke="#D9A38D"
                stroke-width="1.8"
                stroke-linecap="round"
              />

              <!-- 口型（随 lipSyncLevel 60fps 平滑开合） -->
              <g transform="translate(160, 181)">
                <template v-if="smoothedLip < 0.08">
                  <path
                    :d="closedMouthPath"
                    fill="none"
                    stroke="#C7636B"
                    stroke-width="2.8"
                    stroke-linecap="round"
                  />
                </template>
                <template v-else>
                  <ellipse
                    cx="0"
                    cy="1"
                    :rx="mouthRx"
                    :ry="mouthRy"
                    fill="#9D3545"
                    stroke="#C7636B"
                    stroke-width="1.6"
                  />
                  <!-- 上齿柔和微露 -->
                  <path
                    v-if="mouthRy > 3.2"
                    :d="`M${-(mouthRx * 0.65).toFixed(1)} ${(-mouthRy + 1.6).toFixed(1)} Q0 ${(-mouthRy + 3.8).toFixed(1)} ${(mouthRx * 0.65).toFixed(1)} ${(-mouthRy + 1.6).toFixed(1)}`"
                    fill="#FFF7F7"
                  />
                  <!-- 舌尖高光 -->
                  <ellipse
                    v-if="mouthRy > 4.2"
                    cx="0"
                    :cy="(mouthRy * 0.45).toFixed(1)"
                    :rx="(mouthRx * 0.45).toFixed(1)"
                    :ry="(mouthRy * 0.32).toFixed(1)"
                    fill="#E07582"
                    opacity="0.7"
                  />
                </template>
              </g>

              <!-- 前刘海与侧发 -->
              <path
                d="M104 134 C104 92, 128 70, 160 70 C192 70, 216 92, 216 134 C211 112, 198 100, 182 96 C178 109, 166 118, 150 120 C142 110, 134 102, 124 98 C114 108, 108 120, 104 134 Z"
                fill="url(#xmHairGrad)"
              />
              <!-- 发丝高光带 -->
              <path
                d="M118 96 Q160 78 202 96 Q160 88 118 96 Z"
                fill="url(#xmHairShine)"
              />
              <!-- 侧面金属感小发夹 -->
              <rect
                x="191"
                y="102"
                width="14"
                height="4"
                rx="2"
                transform="rotate(24 198 104)"
                fill="#14B8A6"
              />
            </g>
          </g>
        </g>

        <!-- Alert 态举手提醒动效（置于圆框边缘外侧更立体） -->
        <g
          class="alert-hand-group"
          :class="{ 'is-raised': state === 'alert' }"
          transform="translate(226, 206)"
        >
          <g class="alert-hand-wave">
            <rect
              x="6"
              y="26"
              width="20"
              height="36"
              rx="10"
              fill="#1F3A52"
            />
            <path
              d="M4 28 C2 16, 4 6, 9 5 C12 4.5, 13 10, 13 14 L13 2 C13 -1, 18 -1, 18 2 L18 14 L20 4 C20 1, 25 1.5, 25 5 L24 16 L27 9 C28 6.5, 32 8, 31 11 L27 28 C25 35, 19 38, 14 38 C8 38, 5 34, 4 28 Z"
              fill="#FAD8C7"
              stroke="#E2B19B"
              stroke-width="1.2"
            />
            <!-- 举手预警光晕小徽章 -->
            <circle
              cx="30"
              cy="2"
              r="9"
              fill="#EA580C"
            />
            <text
              x="30"
              y="5.5"
              text-anchor="middle"
              fill="#FFFFFF"
              font-size="11"
              font-weight="700"
            >
              !
            </text>
          </g>
        </g>
      </svg>
    </div>

    <!-- 实时字幕条 -->
    <div
      v-if="speakingSubtitle"
      class="subtitle-strip"
    >
      <span class="subtitle-tag">小美</span>
      <span class="subtitle-text">{{ speakingSubtitle }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, useTemplateRef, watch } from 'vue'
import type { AvatarState } from '@/api/meeting'

export interface XiaoMeiAvatarProps {
  state?: AvatarState
  micActive?: boolean
  lipSyncLevel?: number
  emotion?: string
  speakingSubtitle?: string
  alertTitle?: string
  followupRemainSec?: number
  /** 插件式渲染器类型，默认 2d_svg，后续可扩展 live2d / webrtc */
  rendererMode?: '2d_svg' | 'live2d' | 'webrtc'
}

const props = withDefaults(defineProps<XiaoMeiAvatarProps>(), {
  state: 'listening',
  micActive: false,
  lipSyncLevel: 0,
  emotion: 'friendly',
  speakingSubtitle: '',
  alertTitle: '',
  followupRemainSec: 0,
  rendererMode: '2d_svg',
})

const haloCanvasRef = useTemplateRef<HTMLCanvasElement>('haloCanvasRef')

// 60fps 驱动的柔和动画态
const breathOffsetY = ref(0)
const blinkProgress = ref(0)
const smoothedLip = ref(0)
const gazeX = ref(0)
const gazeY = ref(0)
const headTiltDeg = ref(0)

let rafId: number | null = null
let nextBlinkAt = performance.now() + 2800
let blinkStartAt = -1
const BLINK_DURATION_MS = 165

const isStandby = computed(() => props.state === 'listening' && !props.micActive)

const stateLabel = computed(() => {
  switch (props.state) {
    case 'thinking':
      return '快脑思考中'
    case 'speaking':
      return '小美语音播报中'
    case 'alert':
      return '慢脑举手预警'
    case 'followup':
      return '侧耳倾听追问'
    default:
      return props.micActive ? '静默旁听记录中' : '麦克风未开启 · 待命中'
  }
})

const auraInnerColor = computed(() => {
  switch (props.state) {
    case 'alert':
      return '#F97316'
    case 'thinking':
      return '#3B82F6'
    case 'speaking':
      return '#0EA5E9'
    case 'followup':
      return '#10B981'
    default:
      return props.micActive ? '#14B8A6' : '#94A3B8'
  }
})

const auraOuterColor = computed(() => {
  switch (props.state) {
    case 'alert':
      return '#EF4444'
    case 'thinking':
      return '#6366F1'
    case 'speaking':
      return '#14B8A6'
    case 'followup':
      return '#059669'
    default:
      return props.micActive ? '#0D9488' : '#CBD5E1'
  }
})

const ringBorderColor = computed(() => {
  switch (props.state) {
    case 'alert':
      return '#F97316'
    case 'thinking':
      return '#60A5FA'
    case 'speaking':
      return '#0EA5E9'
    case 'followup':
      return '#10B981'
    default:
      return '#CBD5E1'
  }
})

const accentPinColor = computed(() => {
  if (props.state === 'alert') return '#EA580C'
  if (props.state === 'speaking') return '#0EA5E9'
  return '#14B8A6'
})

const leftBrowPath = computed(() => {
  if (props.state === 'alert' || props.emotion === 'serious') {
    return 'M124 132 Q136 128 148 134'
  }
  if (props.state === 'thinking') {
    return 'M124 134 Q136 129 148 132'
  }
  return 'M124 133 Q136 128 148 132'
})

const rightBrowPath = computed(() => {
  if (props.state === 'alert' || props.emotion === 'serious') {
    return 'M172 134 Q184 126 196 130'
  }
  if (props.state === 'thinking') {
    return 'M172 130 Q184 126 196 132'
  }
  return 'M172 132 Q184 128 196 133'
})

const closedMouthPath = computed(() => {
  if (props.state === 'alert' || props.emotion === 'serious') {
    return 'M-9 1 Q0 2.5 9 1'
  }
  if (props.state === 'thinking') {
    return 'M-8 1 Q0 3 8 0'
  }
  return 'M-11 -1 Q0 7 11 -1'
})

const mouthRx = computed(() => Number((6.2 + smoothedLip.value * 5.8).toFixed(2)))
const mouthRy = computed(() => Number((2.2 + smoothedLip.value * 6.8).toFixed(2)))

function drawHaloCanvas(now: number) {
  const canvas = haloCanvasRef.value
  if (!canvas) return
  const dpr = window.devicePixelRatio || 1
  const rect = canvas.getBoundingClientRect()
  const cssW = Math.max(1, Math.round(rect.width))
  const cssH = Math.max(1, Math.round(rect.height))
  if (canvas.width !== Math.round(cssW * dpr) || canvas.height !== Math.round(cssH * dpr)) {
    canvas.width = Math.round(cssW * dpr)
    canvas.height = Math.round(cssH * dpr)
  }

  const ctx = canvas.getContext('2d')
  if (!ctx) return

  ctx.save()
  ctx.scale(dpr, dpr)
  ctx.clearRect(0, 0, cssW, cssH)

  const cx = cssW / 2
  const cy = cssH / 2
  const baseR = Math.min(cssW, cssH) * 0.37
  const t = now * 0.001

  if (props.state === 'speaking') {
    // 径向音频频谱柱状波纹
    const bars = 40
    const energy = Math.max(0.14, smoothedLip.value)
    for (let i = 0; i < bars; i++) {
      const angle = (i / bars) * Math.PI * 2 - Math.PI / 2
      const wave =
        0.45 +
        0.55 *
          Math.abs(Math.sin(t * 7.5 + i * 0.65) * Math.cos(t * 4.2 - i * 0.35))
      const len = 6 + energy * 24 * wave
      const r0 = baseR + 4
      const r1 = r0 + len
      ctx.beginPath()
      ctx.moveTo(cx + Math.cos(angle) * r0, cy + Math.sin(angle) * r0)
      ctx.lineTo(cx + Math.cos(angle) * r1, cy + Math.sin(angle) * r1)
      ctx.strokeStyle = i % 2 === 0 ? 'rgba(14, 165, 233, 0.72)' : 'rgba(20, 184, 166, 0.72)'
      ctx.lineWidth = 3
      ctx.lineCap = 'round'
      ctx.stroke()
    }
  } else if (props.state === 'alert') {
    // 琥珀红预警脉冲波纹
    for (let k = 0; k < 3; k++) {
      const phase = (t * 0.9 + k * 0.33) % 1
      const r = baseR + phase * 32
      ctx.beginPath()
      ctx.arc(cx, cy, r, 0, Math.PI * 2)
      ctx.strokeStyle = `rgba(234, 88, 12, ${(1 - phase) * 0.55})`
      ctx.lineWidth = 2.5
      ctx.stroke()
    }
  } else if (props.state === 'thinking') {
    // 旋转思索光弧
    for (let k = 0; k < 2; k++) {
      const start = t * (k === 0 ? 1.8 : -1.3) + k * Math.PI
      ctx.beginPath()
      ctx.arc(cx, cy, baseR + 9 + k * 7, start, start + Math.PI * 0.75)
      ctx.strokeStyle = k === 0 ? 'rgba(59, 130, 246, 0.62)' : 'rgba(99, 102, 241, 0.42)'
      ctx.lineWidth = 3
      ctx.lineCap = 'round'
      ctx.stroke()
    }
  } else if (props.state === 'followup') {
    // 侧耳倾听双环 + 温和呼吸
    const pulse = (Math.sin(t * 3.4) + 1) * 0.5
    ctx.beginPath()
    ctx.arc(cx, cy, baseR + 7 + pulse * 8, 0, Math.PI * 2)
    ctx.strokeStyle = `rgba(16, 185, 129, ${0.32 + pulse * 0.35})`
    ctx.lineWidth = 3
    ctx.setLineDash([8, 6])
    ctx.stroke()
    ctx.setLineDash([])
  } else if (props.micActive) {
    // listening 且麦克风开启: 温和青绿色声波律动环
    for (let k = 0; k < 2; k++) {
      const phase = (t * 0.48 + k * 0.5) % 1
      const r = baseR + 4 + phase * 22
      ctx.beginPath()
      ctx.arc(cx, cy, r, 0, Math.PI * 2)
      ctx.strokeStyle = `rgba(20, 184, 166, ${(1 - phase) * 0.38})`
      ctx.lineWidth = 2
      ctx.stroke()
    }
  } else {
    // 未开麦待命: 静态淡灰外圈，不播放收音波纹
    ctx.beginPath()
    ctx.arc(cx, cy, baseR + 8, 0, Math.PI * 2)
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.28)'
    ctx.lineWidth = 1.5
    ctx.stroke()
  }

  ctx.restore()
}

function animate(now: number) {
  const t = now * 0.001

  // 1. 自然呼吸起伏
  breathOffsetY.value = Math.sin(t * 2.1) * 2.2

  // 2. 自动随机眨眼（2.5s ~ 5s）
  if (blinkStartAt < 0 && now >= nextBlinkAt) {
    blinkStartAt = now
  }
  if (blinkStartAt >= 0) {
    const elapsed = now - blinkStartAt
    if (elapsed >= BLINK_DURATION_MS) {
      blinkProgress.value = 0
      blinkStartAt = -1
      nextBlinkAt = now + 2500 + Math.random() * 2500
    } else {
      const half = BLINK_DURATION_MS / 2
      blinkProgress.value = elapsed <= half ? elapsed / half : 1 - (elapsed - half) / half
    }
  }

  // 3. 口型平滑插值
  const targetLip = props.state === 'speaking' ? Math.min(1, Math.max(0, props.lipSyncLevel)) : 0
  smoothedLip.value += (targetLip - smoothedLip.value) * 0.32
  if (smoothedLip.value < 0.01 && targetLip === 0) {
    smoothedLip.value = 0
  }

  // 4. 视线与轻微头部倾斜
  let targetGazeX = 0
  let targetGazeY = 0
  let targetTilt = 0
  if (props.state === 'thinking') {
    targetGazeX = Math.sin(t * 1.4) * 2.4
    targetGazeY = -1.6
    targetTilt = -2.6
  } else if (props.state === 'followup') {
    targetGazeX = 1.2
    targetGazeY = 0
    targetTilt = 3.2
  } else if (props.state === 'alert') {
    targetGazeX = 0
    targetGazeY = -0.6
    targetTilt = -1.2
  } else if (props.state === 'speaking') {
    targetGazeX = Math.sin(t * 0.9) * 0.8
    targetGazeY = 0
    targetTilt = Math.sin(t * 1.3) * 1.4
  }
  gazeX.value += (targetGazeX - gazeX.value) * 0.1
  gazeY.value += (targetGazeY - gazeY.value) * 0.1
  headTiltDeg.value += (targetTilt - headTiltDeg.value) * 0.08

  // 5. 绘制 Canvas 声波光环
  drawHaloCanvas(now)

  rafId = requestAnimationFrame(animate)
}

watch(
  () => props.state,
  (val) => {
    if (val !== 'speaking') {
      smoothedLip.value = 0
    }
  }
)

onMounted(() => {
  rafId = requestAnimationFrame(animate)
})

onBeforeUnmount(() => {
  if (rafId !== null) {
    cancelAnimationFrame(rafId)
    rafId = null
  }
})
</script>

<style scoped lang="scss">
.xiaomei-avatar-stage {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 100%;
  padding: 14px 16px 12px;
  border-radius: 16px;
  background: linear-gradient(160deg, #ffffff 0%, #f1f5f9 100%);
  border: 1px solid #e2e8f0;
  box-shadow: 0 6px 24px rgba(15, 23, 42, 0.05);
  overflow: hidden;
  transition: border-color 0.25s ease, box-shadow 0.25s ease;

  &.is-speaking {
    border-color: rgba(14, 165, 233, 0.45);
    box-shadow: 0 8px 28px rgba(14, 165, 233, 0.12);
  }

  &.is-alert {
    border-color: rgba(234, 88, 12, 0.55);
    box-shadow: 0 8px 28px rgba(234, 88, 12, 0.14);
  }

  &.is-followup {
    border-color: rgba(16, 185, 129, 0.5);
  }
}

.stage-badges {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 4px;
  z-index: 2;
}

.state-pill {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.2px;
  background: #f1f5f9;
  color: #334155;
  border: 1px solid #e2e8f0;

  .state-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: #14b8a6;
  }

  &.pill-standby {
    background: #f8fafc;
    color: #64748b;
    border-color: #cbd5e1;
    .state-dot {
      background: #94a3b8;
    }
  }

  &.pill-listening {
    background: #f0fdfa;
    color: #0f766e;
    border-color: #99f6e4;
    .state-dot {
      background: #14b8a6;
    }
  }

  &.pill-thinking {
    background: #eff6ff;
    color: #1d4ed8;
    border-color: #bfdbfe;
    .state-dot {
      background: #3b82f6;
      animation: dotPulse 1s infinite;
    }
  }

  &.pill-speaking {
    background: #f0f9ff;
    color: #0369a1;
    border-color: #bae6fd;
    .state-dot {
      background: #0ea5e9;
      animation: dotPulse 0.8s infinite;
    }
  }

  &.pill-alert {
    background: #fff7ed;
    color: #c2410c;
    border-color: #fed7aa;
    .state-dot {
      background: #ea580c;
      animation: dotPulse 0.7s infinite;
    }
  }

  &.pill-followup {
    background: #ecfdf5;
    color: #047857;
    border-color: #a7f3d0;
    .state-dot {
      background: #10b981;
      animation: dotPulse 1.1s infinite;
    }
  }
}

.followup-timer {
  color: #059669;
  font-variant-numeric: tabular-nums;
}

.renderer-tag {
  font-size: 11px;
  color: #64748b;
  padding: 3px 9px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.85);
  border: 1px solid #e2e8f0;
}

.alert-bubble {
  position: absolute;
  top: 48px;
  right: 16px;
  max-width: 230px;
  padding: 9px 12px;
  border-radius: 12px;
  background: linear-gradient(135deg, #fff7ed 0%, #ffedd5 100%);
  border: 1px solid #fb923c;
  box-shadow: 0 8px 20px rgba(234, 88, 12, 0.18);
  z-index: 4;

  .alert-bubble-head {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 11px;
    font-weight: 700;
    color: #c2410c;
    margin-bottom: 3px;
  }

  .alert-icon {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 15px;
    height: 15px;
    border-radius: 50%;
    background: #ea580c;
    color: #fff;
    font-size: 10px;
    font-weight: 800;
  }

  .alert-bubble-title {
    font-size: 12px;
    font-weight: 600;
    color: #7c2d12;
    line-height: 1.4;
  }
}

.avatar-canvas-wrap {
  position: relative;
  width: 256px;
  height: 256px;
  display: flex;
  align-items: center;
  justify-content: center;
}

.halo-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
}

.avatar-svg {
  position: relative;
  width: 238px;
  height: 238px;
  z-index: 1;
  user-select: none;
}

.thinking-dots {
  position: absolute;
  top: 8px;
  left: 50%;
  transform: translateX(-50%);
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 5px 11px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.94);
  border: 1px solid #bfdbfe;
  box-shadow: 0 4px 12px rgba(59, 130, 246, 0.16);
  z-index: 3;

  .dot {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #2563eb;
    animation: thinkBounce 1.1s ease-in-out infinite;
  }

  .d2 {
    animation-delay: 0.18s;
  }

  .d3 {
    animation-delay: 0.36s;
  }
}

.alert-hand-group {
  opacity: 0;
  transition: opacity 0.25s ease;

  &.is-raised {
    opacity: 1;
    .alert-hand-wave {
      animation: raiseWave 1.1s ease-in-out infinite;
      transform-origin: 16px 46px;
    }
  }
}

.subtitle-strip {
  width: 100%;
  margin-top: 6px;
  padding: 8px 12px;
  border-radius: 10px;
  background: #0f172a;
  color: #f8fafc;
  display: flex;
  align-items: flex-start;
  gap: 8px;
  font-size: 13px;
  line-height: 1.5;

  .subtitle-tag {
    flex-shrink: 0;
    padding: 1px 7px;
    border-radius: 6px;
    background: #0ea5e9;
    color: #fff;
    font-size: 11px;
    font-weight: 700;
    margin-top: 1px;
  }

  .subtitle-text {
    flex: 1;
    word-break: break-word;
  }
}

@keyframes dotPulse {
  0%,
  100% {
    transform: scale(1);
    opacity: 1;
  }
  50% {
    transform: scale(1.35);
    opacity: 0.55;
  }
}

@keyframes thinkBounce {
  0%,
  80%,
  100% {
    transform: translateY(0);
    opacity: 0.45;
  }
  40% {
    transform: translateY(-4px);
    opacity: 1;
  }
}

@keyframes raiseWave {
  0%,
  100% {
    transform: rotate(-4deg) translateY(0);
  }
  50% {
    transform: rotate(8deg) translateY(-4px);
  }
}

.alert-pop-enter-active,
.alert-pop-leave-active {
  transition: all 0.25s ease;
}

.alert-pop-enter-from,
.alert-pop-leave-to {
  opacity: 0;
  transform: translateY(-6px) scale(0.95);
}

.fade-soft-enter-active,
.fade-soft-leave-active {
  transition: opacity 0.2s ease;
}

.fade-soft-enter-from,
.fade-soft-leave-to {
  opacity: 0;
}
</style>
