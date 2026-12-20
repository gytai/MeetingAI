<template>
  <div
    class="scene-analysis-panel"
    :style="{ '--fm-font-scale': String(fontScale || 1) }"
  >
    <!-- 1. 顶部「小美智能场景洞察」紫蓝渐变 Hero 卡片 -->
    <section class="scene-hero-card">
      <div class="scene-hero-orb" />
      <div class="scene-hero-left">
        <div class="scene-hero-eyebrow">
          <span class="spark-icon">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <path d="M12 3l1.9 5.3L19 10l-5.1 1.7L12 17l-1.9-5.3L5 10l5.1-1.7L12 3z" />
              <path d="M19 16l.8 2.2L22 19l-2.2.8L19 22l-.8-2.2L16 19l2.2-.8L19 16z" />
            </svg>
          </span>
          <span>小美智能场景洞察</span>
          <span
            v-if="sceneInsight.sceneType"
            class="scene-type-badge"
          >
            {{ sceneInsight.sceneType }}
          </span>
        </div>

        <p class="scene-executive-summary">
          {{ sceneInsight.executiveSummary || '已基于会议逐字稿与结构化纪要完成多维度质量诊断。' }}
        </p>
      </div>

      <div class="scene-hero-right">
        <div class="score-showcase">
          <div class="score-number-row">
            <span class="score-value">{{ clampedOverallScore }}</span>
            <span class="score-denom">/ 100</span>
          </div>
          <span class="score-grade-pill">{{ scoreGradeLabel(clampedOverallScore) }}</span>
        </div>

        <button
          type="button"
          class="reanalyze-pill-btn"
          :disabled="analyzing"
          @click="emit('reanalyze')"
        >
          <svg
            :class="{ 'is-spinning': analyzing }"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <path d="M21 12a9 9 0 1 1-2.64-6.36" />
            <polyline points="21 3 21 9 15 9" />
          </svg>
          <span>{{ analyzing ? '分析生成中...' : '重新生成分析' }}</span>
        </button>
      </div>
    </section>

    <!-- 2. 四维健康度评分卡片组 -->
    <section
      v-if="dimensions.length > 0"
      class="scene-section"
    >
      <div class="scene-section-head">
        <h3 class="scene-section-title">会议健康度四维诊断</h3>
        <span class="scene-section-sub">从目标清晰度、风险识别、决策闭环与行动可执行性综合评估</span>
      </div>

      <div class="scene-dimensions-grid">
        <div
          v-for="(dim, idx) in dimensions"
          :key="dim.dimension || idx"
          class="scene-dim-card"
        >
          <div class="dim-top">
            <span class="dim-name">{{ dim.dimension }}</span>
            <span
              class="dim-score"
              :class="scoreTierClass(dim.score)"
            >
              {{ clampScore(dim.score) }}<small>分</small>
            </span>
          </div>
          <div class="dim-bar-track">
            <div
              class="dim-bar-fill"
              :class="scoreTierClass(dim.score)"
              :style="{ width: `${clampScore(dim.score)}%` }"
            />
          </div>
          <p class="dim-comment">{{ dim.comment }}</p>
        </div>
      </div>
    </section>

    <!-- 3. 参会人发言分布与观点洞察（ECharts） -->
    <section
      v-if="speakerStats.length > 0"
      class="scene-section"
    >
      <div class="scene-section-head">
        <div>
          <h3 class="scene-section-title">参会人发言分布与观点洞察</h3>
          <span class="scene-section-sub">基于逐字稿统计各位参会人的表达占比、发言频次与核心主张</span>
        </div>
        <div class="chart-mode-switch">
          <button
            type="button"
            class="chart-mode-btn"
            :class="{ 'is-active': chartType === 'bar' }"
            @click="chartType = 'bar'"
          >
            占比柱图
          </button>
          <button
            type="button"
            class="chart-mode-btn"
            :class="{ 'is-active': chartType === 'pie' }"
            @click="chartType = 'pie'"
          >
            环形分布
          </button>
        </div>
      </div>

      <div class="scene-speaker-layout">
        <div class="scene-chart-card">
          <div
            ref="chartContainerRef"
            class="speaker-echarts-box"
          />
        </div>

        <div class="scene-speaker-cards">
          <div
            v-for="(stat, sIdx) in speakerStats"
            :key="stat.speaker || sIdx"
            class="scene-speaker-card"
          >
            <div class="speaker-card-top">
              <div class="speaker-identity">
                <span
                  class="speaker-avatar"
                  :style="{ background: SPEAKER_COLORS[sIdx % SPEAKER_COLORS.length] }"
                >
                  {{ speakerInitial(stat.speaker) }}
                </span>
                <span class="speaker-name">{{ stat.speaker || '参会人' }}</span>
              </div>
              <span class="speaker-ratio-pill">{{ formatRatio(stat.ratio) }}</span>
            </div>

            <div class="speaker-metrics">
              <span>发言 <b>{{ stat.turnCount }}</b> 次</span>
              <span>字数 <b>{{ stat.charCount }}</b> 字</span>
              <span>估算时长 <b>{{ formatDurationSec(stat.durationSec) }}</b></span>
            </div>

            <div
              v-if="stat.keyPoints && stat.keyPoints.length > 0"
              class="speaker-keypoints"
            >
              <span
                v-for="(pt, pIdx) in stat.keyPoints"
                :key="pIdx"
                class="keypoint-chip"
              >
                {{ pt }}
              </span>
            </div>
          </div>
        </div>
      </div>
    </section>

    <!-- 4. 会议亮点 vs 风险与改进建议 -->
    <section
      v-if="highlights.length > 0 || risksAndGaps.length > 0"
      class="scene-compare-grid"
    >
      <div class="scene-list-card scene-list-card--highlights">
        <div class="list-card-head">
          <span class="list-card-icon is-good">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <circle
                cx="12"
                cy="12"
                r="9"
              />
              <path d="M8.5 12.5l2.3 2.3 4.7-5" />
            </svg>
          </span>
          <h4 class="list-card-title">会议亮点</h4>
        </div>

        <ul
          v-if="highlights.length > 0"
          class="scene-bullet-list"
        >
          <li
            v-for="(item, idx) in highlights"
            :key="idx"
          >
            <span class="bullet-mark is-good" />
            <span>{{ item }}</span>
          </li>
        </ul>
        <p
          v-else
          class="scene-empty-note"
        >
          暂无亮点摘要
        </p>
      </div>

      <div class="scene-list-card scene-list-card--risks">
        <div class="list-card-head">
          <span class="list-card-icon is-risk">
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <path d="M12 4L3.5 19h17L12 4z" />
              <line
                x1="12"
                y1="10"
                x2="12"
                y2="14"
              />
              <circle
                cx="12"
                cy="16.8"
                r="0.9"
                fill="currentColor"
                stroke="none"
              />
            </svg>
          </span>
          <h4 class="list-card-title">风险与改进建议</h4>
        </div>

        <ul
          v-if="risksAndGaps.length > 0"
          class="scene-bullet-list"
        >
          <li
            v-for="(item, idx) in risksAndGaps"
            :key="idx"
          >
            <span class="bullet-mark is-risk" />
            <span>{{ item }}</span>
          </li>
        </ul>
        <p
          v-else
          class="scene-empty-note"
        >
          未发现明显阻塞风险
        </p>
      </div>
    </section>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts'
import type { MinutesAnalysisSceneInsight } from '@/api/meeting'
import useSettingsStore from '@/store/modules/settings'

const SPEAKER_COLORS = ['#6366f1', '#4a9bae', '#3b82f6', '#8b5cf6', '#b08a5a', '#b06a5a', '#10b981']

const props = withDefaults(
  defineProps<{
    sceneInsight: MinutesAnalysisSceneInsight
    analyzing?: boolean
    fontScale?: number
  }>(),
  {
    analyzing: false,
    fontScale: 1,
  }
)

const emit = defineEmits<{
  (e: 'reanalyze'): void
}>()

const settingsStore = useSettingsStore()
const chartContainerRef = ref<HTMLElement | null>(null)
const chartType = ref<'bar' | 'pie'>('bar')
let chartInstance: echarts.ECharts | null = null
let resizeObserver: ResizeObserver | null = null
let classObserver: MutationObserver | null = null

const dimensions = computed(() =>
  Array.isArray(props.sceneInsight?.dimensions) ? props.sceneInsight.dimensions : []
)
const speakerStats = computed(() =>
  Array.isArray(props.sceneInsight?.speakerStats) ? props.sceneInsight.speakerStats : []
)
const highlights = computed(() =>
  Array.isArray(props.sceneInsight?.highlights) ? props.sceneInsight.highlights : []
)
const risksAndGaps = computed(() =>
  Array.isArray(props.sceneInsight?.risksAndGaps) ? props.sceneInsight.risksAndGaps : []
)

function clampScore(score?: number): number {
  const n = Number(score ?? 0)
  if (Number.isNaN(n)) return 0
  return Math.max(0, Math.min(100, Math.round(n)))
}

const clampedOverallScore = computed(() => clampScore(props.sceneInsight?.overallScore))

function scoreGradeLabel(score: number): string {
  if (score >= 90) return '卓越高效'
  if (score >= 80) return '质量优良'
  if (score >= 68) return '稳健达标'
  return '建议优化'
}

function scoreTierClass(score?: number): string {
  const s = clampScore(score)
  if (s >= 82) return 'is-high'
  if (s >= 65) return 'is-mid'
  return 'is-low'
}

function speakerInitial(name?: string): string {
  const clean = (name || '参').trim()
  return clean ? clean.slice(0, 1).toUpperCase() : '参'
}

function normalizePercent(ratio?: number): number {
  const raw = Number(ratio ?? 0)
  if (Number.isNaN(raw)) return 0
  // 兼容 0~1 或 0~100 两种格式
  const pct = raw <= 1 ? raw * 100 : raw
  return Math.max(0, Math.min(100, Number(pct.toFixed(1))))
}

function formatRatio(ratio?: number): string {
  return `${normalizePercent(ratio).toFixed(1)}%`
}

function formatDurationSec(sec?: number): string {
  const total = Math.max(0, Math.round(Number(sec ?? 0)))
  if (total < 60) return `${total}秒`
  const m = Math.floor(total / 60)
  const s = total % 60
  return s > 0 ? `${m}分${s}秒` : `${m}分钟`
}

function isDarkTheme(): boolean {
  if (typeof document !== 'undefined' && document.documentElement.classList.contains('dark')) {
    return true
  }
  return Boolean(settingsStore.isDark)
}

function renderChart() {
  const el = chartContainerRef.value
  if (!el || speakerStats.value.length === 0) return

  if (!chartInstance) {
    chartInstance = echarts.getInstanceByDom(el) || echarts.init(el)
  }

  const dark = isDarkTheme()
  const textPrimary = dark ? '#e2e8f0' : '#1f2329'
  const textMuted = dark ? '#94a3b8' : '#64748b'
  const splitLineColor = dark ? 'rgba(148, 163, 184, 0.16)' : 'rgba(148, 163, 184, 0.2)'
  const tooltipBg = dark ? 'rgba(15, 23, 42, 0.92)' : 'rgba(255, 255, 255, 0.96)'
  const tooltipBorder = dark ? 'rgba(129, 140, 248, 0.35)' : '#e2e8f0'

  const items = speakerStats.value.map((s, idx) => ({
    name: s.speaker || `发言人${idx + 1}`,
    pct: normalizePercent(s.ratio),
    charCount: s.charCount || 0,
    turnCount: s.turnCount || 0,
    color: SPEAKER_COLORS[idx % SPEAKER_COLORS.length],
  }))

  let option: echarts.EChartsOption
  if (chartType.value === 'pie') {
    option = {
      backgroundColor: 'transparent',
      tooltip: {
        trigger: 'item',
        backgroundColor: tooltipBg,
        borderColor: tooltipBorder,
        textStyle: { color: textPrimary, fontSize: 12 },
        formatter: (params: unknown) => {
          const p = params as { dataIndex?: number; name?: string; value?: number }
          const row = items[p.dataIndex ?? 0]
          if (!row) return `${p.name ?? ''}: ${p.value ?? 0}%`
          return `<strong>${row.name}</strong><br/>占比：${row.pct}%<br/>发言：${row.turnCount} 次 · ${row.charCount} 字`
        },
      },
      legend: {
        bottom: 4,
        icon: 'circle',
        itemWidth: 8,
        itemHeight: 8,
        textStyle: { color: textMuted, fontSize: 12 },
      },
      series: [
        {
          name: '发言占比',
          type: 'pie',
          radius: ['46%', '72%'],
          center: ['50%', '44%'],
          avoidLabelOverlap: true,
          itemStyle: {
            borderRadius: 6,
            borderColor: dark ? '#0f172a' : '#ffffff',
            borderWidth: 2,
          },
          label: {
            show: true,
            color: textPrimary,
            fontSize: 12,
            formatter: '{b}\n{d}%',
          },
          data: items.map((it) => ({
            value: it.pct,
            name: it.name,
            itemStyle: { color: it.color },
          })),
        },
      ],
    }
  } else {
    const reversed = [...items].reverse()
    option = {
      backgroundColor: 'transparent',
      grid: {
        top: 14,
        right: 52,
        bottom: 18,
        left: 10,
        containLabel: true,
      },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: tooltipBg,
        borderColor: tooltipBorder,
        textStyle: { color: textPrimary, fontSize: 12 },
        formatter: (params: unknown) => {
          const arr = Array.isArray(params) ? params : [params]
          const first = arr[0] as { dataIndex?: number } | undefined
          const row = reversed[first?.dataIndex ?? 0]
          if (!row) return ''
          return `<strong>${row.name}</strong><br/>发言占比：${row.pct}%<br/>发言次数：${row.turnCount} 次<br/>累计字数：${row.charCount} 字`
        },
      },
      xAxis: {
        type: 'value',
        max: (val: { max: number }) => Math.min(100, Math.max(25, Math.ceil(val.max / 10) * 10 + 10)),
        axisLabel: { color: textMuted, fontSize: 11, formatter: '{value}%' },
        splitLine: { lineStyle: { color: splitLineColor, type: 'dashed' } },
      },
      yAxis: {
        type: 'category',
        data: reversed.map((it) => it.name),
        axisLine: { show: false },
        axisTick: { show: false },
        axisLabel: { color: textPrimary, fontSize: 12, fontWeight: 600 },
      },
      series: [
        {
          type: 'bar',
          barMaxWidth: 20,
          data: reversed.map((it) => ({
            value: it.pct,
            itemStyle: {
              color: it.color,
              borderRadius: [0, 8, 8, 0],
            },
          })),
          label: {
            show: true,
            position: 'right',
            color: textMuted,
            fontSize: 12,
            fontWeight: 600,
            formatter: '{c}%',
          },
        },
      ],
    }
  }

  chartInstance.setOption(option, true)
  chartInstance.resize()
}

function handleResize() {
  chartInstance?.resize()
}

watch(
  [() => props.sceneInsight, chartType, () => settingsStore.isDark],
  () => {
    nextTick(() => renderChart())
  },
  { deep: true }
)

onMounted(() => {
  nextTick(() => {
    renderChart()
    if (chartContainerRef.value && typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver(() => {
        chartInstance?.resize()
      })
      resizeObserver.observe(chartContainerRef.value)
    }
  })

  if (typeof MutationObserver !== 'undefined' && typeof document !== 'undefined') {
    classObserver = new MutationObserver(() => {
      renderChart()
    })
    classObserver.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['class'],
    })
  }
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  resizeObserver?.disconnect()
  resizeObserver = null
  classObserver?.disconnect()
  classObserver = null
  chartInstance?.dispose()
  chartInstance = null
})
</script>

<style scoped lang="scss">
.scene-analysis-panel {
  --fm-font-scale: 1;
  display: flex;
  flex-direction: column;
  gap: 18px;
}

/* 1. 顶部紫蓝渐变 Hero 卡片 */
.scene-hero-card {
  position: relative;
  overflow: hidden;
  border-radius: 16px;
  padding: 26px 30px;
  background:
    radial-gradient(62% 90% at 92% 16%, rgba(99, 102, 241, 0.16) 0%, transparent 64%),
    radial-gradient(45% 70% at 8% 95%, rgba(56, 189, 248, 0.14) 0%, transparent 70%),
    linear-gradient(135deg, #f4f2ff 0%, #eef4ff 52%, #ebf7ff 100%);
  border: 1px solid rgba(99, 102, 241, 0.18);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 24px;
  box-shadow: 0 8px 26px -12px rgba(79, 110, 247, 0.18);
}

.scene-hero-orb {
  position: absolute;
  width: 240px;
  height: 240px;
  border-radius: 50%;
  right: -60px;
  top: -90px;
  background: radial-gradient(circle, rgba(129, 140, 248, 0.24) 0%, transparent 70%);
  pointer-events: none;
}

.scene-hero-left {
  position: relative;
  z-index: 1;
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.scene-hero-eyebrow {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  font-size: 13px;
  font-weight: 700;
  color: #4f46e5;
}

.spark-icon {
  width: 24px;
  height: 24px;
  border-radius: 8px;
  background: linear-gradient(135deg, #6366f1 0%, #3b82f6 100%);
  color: #ffffff;
  display: inline-flex;
  align-items: center;
  justify-content: center;

  svg {
    width: 14px;
    height: 14px;
  }
}

.scene-type-badge {
  padding: 3px 11px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.85);
  border: 1px solid rgba(99, 102, 241, 0.28);
  color: #4338ca;
  font-size: 12px;
  font-weight: 600;
}

.scene-executive-summary {
  margin: 0;
  font-size: calc(14.5px * var(--fm-font-scale));
  line-height: 1.75;
  color: #2c3440;
}

.scene-hero-right {
  position: relative;
  z-index: 1;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 12px;
}

.score-showcase {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 4px;
}

.score-number-row {
  display: flex;
  align-items: baseline;
  gap: 4px;
  line-height: 1;
}

.score-value {
  font-size: 40px;
  font-weight: 800;
  background: linear-gradient(135deg, #4f46e5 0%, #2563eb 60%, #0ea5e9 100%);
  -webkit-background-clip: text;
  background-clip: text;
  color: transparent;
  font-variant-numeric: tabular-nums;
}

.score-denom {
  font-size: 14px;
  font-weight: 600;
  color: #64748b;
}

.score-grade-pill {
  padding: 2px 10px;
  border-radius: 999px;
  background: rgba(79, 70, 229, 0.1);
  color: #4f46e5;
  font-size: 11.5px;
  font-weight: 600;
}

.reanalyze-pill-btn {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 9px 18px;
  border: none;
  border-radius: 999px;
  background: linear-gradient(135deg, #6366f1 0%, #4f6ef7 52%, #38bdf8 100%);
  color: #ffffff;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  box-shadow: 0 8px 20px -6px rgba(79, 110, 247, 0.52);
  transition: transform 0.2s ease, box-shadow 0.2s ease, opacity 0.2s ease;

  svg {
    width: 14px;
    height: 14px;

    &.is-spinning {
      animation: spin360 1s linear infinite;
    }
  }

  &:hover:not(:disabled) {
    transform: translateY(-1px);
    box-shadow: 0 12px 24px -6px rgba(79, 110, 247, 0.62);
  }

  &:disabled {
    opacity: 0.72;
    cursor: not-allowed;
  }
}

@keyframes spin360 {
  from {
    transform: rotate(0deg);
  }
  to {
    transform: rotate(360deg);
  }
}

/* 区块容器 */
.scene-section {
  background: #ffffff;
  border: 1px solid #e6ecf2;
  border-radius: 16px;
  padding: 22px 26px;
  box-shadow: 0 4px 18px -10px rgba(15, 23, 42, 0.06);
}

.scene-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  margin-bottom: 16px;
}

.scene-section-title {
  margin: 0;
  font-size: calc(16px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
}

.scene-section-sub {
  display: block;
  margin-top: 2px;
  font-size: 12px;
  color: #8a94a6;
}

/* 2. 四维评分网格 */
.scene-dimensions-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 14px;
}

.scene-dim-card {
  background: #f9fbfe;
  border: 1px solid #ebf0f6;
  border-radius: 12px;
  padding: 16px 18px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.dim-top {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.dim-name {
  font-size: calc(14px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
}

.dim-score {
  font-size: 20px;
  font-weight: 800;
  font-variant-numeric: tabular-nums;

  small {
    font-size: 12px;
    font-weight: 500;
    margin-left: 2px;
  }

  &.is-high {
    color: #4f46e5;
  }
  &.is-mid {
    color: #0284c7;
  }
  &.is-low {
    color: #d97706;
  }
}

.dim-bar-track {
  height: 7px;
  border-radius: 999px;
  background: #e9eef6;
  overflow: hidden;
}

.dim-bar-fill {
  height: 100%;
  border-radius: 999px;
  transition: width 0.55s cubic-bezier(0.22, 1, 0.36, 1);

  &.is-high {
    background: linear-gradient(90deg, #6366f1 0%, #3b82f6 100%);
  }
  &.is-mid {
    background: linear-gradient(90deg, #0ea5e9 0%, #38bdf8 100%);
  }
  &.is-low {
    background: linear-gradient(90deg, #f59e0b 0%, #fb923c 100%);
  }
}

.dim-comment {
  margin: 0;
  font-size: calc(13px * var(--fm-font-scale));
  line-height: 1.62;
  color: #5c6470;
}

/* 3. ECharts + 参会人统计卡片 */
.chart-mode-switch {
  display: inline-flex;
  padding: 3px;
  border-radius: 999px;
  background: #f1f5f9;
  gap: 2px;
}

.chart-mode-btn {
  border: none;
  background: transparent;
  padding: 5px 12px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 600;
  color: #64748b;
  cursor: pointer;
  transition: all 0.2s ease;

  &.is-active {
    background: #ffffff;
    color: #4f46e5;
    box-shadow: 0 2px 6px rgba(15, 23, 42, 0.08);
  }
}

.scene-speaker-layout {
  display: grid;
  grid-template-columns: minmax(260px, 1.05fr) minmax(280px, 1.15fr);
  gap: 16px;
  align-items: start;
}

.scene-chart-card {
  background: #f9fbfe;
  border: 1px solid #ebf0f6;
  border-radius: 12px;
  padding: 12px;
}

.speaker-echarts-box {
  width: 100%;
  height: 270px;
}

.scene-speaker-cards {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.scene-speaker-card {
  background: #f9fbfe;
  border: 1px solid #ebf0f6;
  border-radius: 12px;
  padding: 13px 15px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.speaker-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.speaker-identity {
  display: flex;
  align-items: center;
  gap: 9px;
}

.speaker-avatar {
  width: 26px;
  height: 26px;
  border-radius: 50%;
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.speaker-name {
  font-size: calc(14px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
}

.speaker-ratio-pill {
  padding: 2px 9px;
  border-radius: 999px;
  background: #eef2ff;
  color: #4f46e5;
  font-size: 12px;
  font-weight: 700;
  font-variant-numeric: tabular-nums;
}

.speaker-metrics {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: #64748b;

  b {
    color: #1f2329;
    font-weight: 700;
  }
}

.speaker-keypoints {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.keypoint-chip {
  padding: 2px 9px;
  border-radius: 6px;
  background: #ffffff;
  border: 1px solid #e2e8f0;
  font-size: 12px;
  color: #475569;
}

/* 4. 亮点 vs 风险双栏 */
.scene-compare-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
}

.scene-list-card {
  background: #ffffff;
  border: 1px solid #e6ecf2;
  border-radius: 16px;
  padding: 20px 22px;
  box-shadow: 0 4px 18px -10px rgba(15, 23, 42, 0.06);

  &--highlights {
    border-top: 3px solid #10b981;
  }

  &--risks {
    border-top: 3px solid #f59e0b;
  }
}

.list-card-head {
  display: flex;
  align-items: center;
  gap: 9px;
  margin-bottom: 14px;
}

.list-card-icon {
  width: 26px;
  height: 26px;
  border-radius: 8px;
  display: inline-flex;
  align-items: center;
  justify-content: center;

  svg {
    width: 15px;
    height: 15px;
  }

  &.is-good {
    background: #ecfdf5;
    color: #059669;
  }

  &.is-risk {
    background: #fffbeb;
    color: #d97706;
  }
}

.list-card-title {
  margin: 0;
  font-size: calc(15px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
}

.scene-bullet-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;

  li {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    font-size: calc(13.8px * var(--fm-font-scale));
    line-height: 1.68;
    color: #334155;
  }
}

.bullet-mark {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  margin-top: 0.6em;
  flex-shrink: 0;

  &.is-good {
    background: #10b981;
  }
  &.is-risk {
    background: #f59e0b;
  }
}

.scene-empty-note {
  margin: 0;
  font-size: 13px;
  color: #94a3b8;
}

@media (max-width: 860px) {
  .scene-hero-card {
    flex-direction: column;
    align-items: flex-start;
    padding: 20px;
  }

  .scene-hero-right {
    width: 100%;
    flex-direction: row;
    align-items: center;
    justify-content: space-between;
  }

  .score-showcase {
    align-items: flex-start;
  }

  .scene-dimensions-grid,
  .scene-speaker-layout,
  .scene-compare-grid {
    grid-template-columns: 1fr;
  }
}
</style>
