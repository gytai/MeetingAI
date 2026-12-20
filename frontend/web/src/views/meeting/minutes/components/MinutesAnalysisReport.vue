<template>
  <div
    ref="canvasRef"
    class="slice-report-canvas"
    :style="canvasStyle"
  >
    <!-- 1. Hero 杂志封面横幅 -->
    <header class="slice-header">
      <div class="slice-header__hero">
        <!-- 同心细白圆环几何装饰（复刻钉钉闪记封面） -->
        <svg
          class="slice-header__rings"
          viewBox="0 0 420 320"
          fill="none"
          aria-hidden="true"
        >
          <circle
            cx="332"
            cy="78"
            r="52"
            stroke="rgba(255, 255, 255, 0.72)"
            stroke-width="1.2"
          />
          <circle
            cx="332"
            cy="78"
            r="96"
            stroke="rgba(255, 255, 255, 0.56)"
            stroke-width="1.1"
          />
          <circle
            cx="332"
            cy="78"
            r="142"
            stroke="rgba(255, 255, 255, 0.42)"
            stroke-width="1"
          />
          <circle
            cx="332"
            cy="78"
            r="192"
            stroke="rgba(255, 255, 255, 0.30)"
            stroke-width="1"
          />
          <circle
            cx="332"
            cy="78"
            r="246"
            stroke="rgba(255, 255, 255, 0.18)"
            stroke-width="0.9"
          />
        </svg>

        <div class="slice-header__hero-inner">
          <div
            v-if="hero.category"
            class="slice-header__kicker"
          >
            <span class="kicker-dash" />
            <span v-html="renderRichText(hero.category)" />
          </div>

          <h1
            class="slice-header__title"
            v-html="renderRichText(hero.title || 'AI 智能会议纪要分析')"
          />

          <div
            v-if="hero.timeLabel"
            class="slice-header__time"
          >
            <svg
              class="inline-svg-icon"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="1.8"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <circle
                cx="12"
                cy="12"
                r="9"
              />
              <polyline points="12 7 12 12 15.5 14" />
            </svg>
            <span v-html="renderRichText(hero.timeLabel)" />
          </div>

          <p
            v-if="hero.subtitle"
            class="slice-header__subtitle"
            v-html="renderRichText(hero.subtitle)"
          />

          <div
            v-if="heroTags.length > 0"
            class="slice-header__tags"
          >
            <span
              v-for="(tag, idx) in heroTags"
              :key="`${tag}-${idx}`"
              class="slice-header__tag"
              v-html="renderRichText(tag)"
            />
          </div>
        </div>
      </div>

      <!-- 下半部白底元信息横条 -->
      <div
        class="slice-header__meta"
        :style="{ '--meta-cols': String(metaItems.length) }"
      >
        <div
          v-for="meta in metaItems"
          :key="meta.label"
          class="slice-header__meta-item"
        >
          <span class="meta-label">{{ meta.label }}</span>
          <span class="meta-value">{{ meta.value }}</span>
        </div>
      </div>
    </header>

    <!-- 2. 彩色时间线大纲目录 -->
    <section
      v-if="outlineItems.length > 0"
      class="slice-outline-section"
    >
      <div class="slice-outline__header">
        <span class="slice-outline__icon">
          <svg
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.9"
            stroke-linecap="round"
            stroke-linejoin="round"
          >
            <line
              x1="9"
              y1="6"
              x2="20"
              y2="6"
            />
            <line
              x1="9"
              y1="12"
              x2="20"
              y2="12"
            />
            <line
              x1="9"
              y1="18"
              x2="20"
              y2="18"
            />
            <circle
              cx="4.5"
              cy="6"
              r="1.4"
              fill="currentColor"
              stroke="none"
            />
            <circle
              cx="4.5"
              cy="12"
              r="1.4"
              fill="currentColor"
              stroke="none"
            />
            <circle
              cx="4.5"
              cy="18"
              r="1.4"
              fill="currentColor"
              stroke="none"
            />
          </svg>
        </span>
        <h2 class="slice-outline__heading">大纲</h2>
      </div>

      <ol class="slice-outline__list">
        <li
          v-for="(item, idx) in outlineItems"
          :key="item.segmentId || idx"
          class="slice-outline__item"
          :style="getOutlineItemStyle(item.accentColor, idx)"
          @click="scrollToSegment(item.segmentId)"
        >
          <span class="outline-rail">
            <span class="outline-dot" />
            <span
              v-if="idx < outlineItems.length - 1"
              class="outline-line"
            />
          </span>
          <div class="outline-main">
            <span
              class="outline-title"
              v-html="renderRichText(item.title)"
            />
            <span
              v-if="item.timeRange"
              class="outline-time"
            >
              {{ item.timeRange }}
            </span>
          </div>
          <span
            class="outline-arrow"
            aria-hidden="true"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <polyline points="9 6 15 12 9 18" />
            </svg>
          </span>
        </li>
      </ol>
    </section>

    <!-- 3. 多主题色分段章节卡片 -->
    <div class="slice-segments">
      <section
        v-for="(segment, segIdx) in segments"
        :key="segment.segmentId || segIdx"
        :id="`segment-card-${segment.segmentId}`"
        class="slice-segment"
        :class="{ 'is-collapsed': isCollapsed(segment.segmentId) }"
        :style="getSegmentStyle(segment.accentColor, segIdx)"
      >
        <!-- 可折叠章节头部 -->
        <div
          class="slice-segment__head"
          role="button"
          tabindex="0"
          :aria-expanded="!isCollapsed(segment.segmentId)"
          @click="toggleSegment(segment.segmentId)"
          @keydown.enter.prevent="toggleSegment(segment.segmentId)"
          @keydown.space.prevent="toggleSegment(segment.segmentId)"
        >
          <div class="slice-segment__head-main">
            <div
              v-if="segment.timeRange"
              class="slice-segment__time"
            >
              <svg
                class="inline-svg-icon"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="1.9"
                stroke-linecap="round"
                stroke-linejoin="round"
              >
                <circle
                  cx="12"
                  cy="12"
                  r="9"
                />
                <polyline points="12 7 12 12 15.5 14" />
              </svg>
              <span>{{ segment.timeRange }}</span>
            </div>

            <h2
              class="slice-segment__title"
              v-html="renderRichText(segment.title)"
            />

            <p
              v-if="segment.summary"
              class="slice-segment__summary"
              v-html="renderRichText(segment.summary)"
            />

            <span class="slice-segment__rule" />
          </div>

          <button
            type="button"
            class="slice-segment__toggle"
            :title="isCollapsed(segment.segmentId) ? '展开章节' : '收起章节'"
            @click.stop="toggleSegment(segment.segmentId)"
          >
            <svg
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
              stroke-linecap="round"
              stroke-linejoin="round"
            >
              <polyline points="6 9 12 15 18 9" />
            </svg>
          </button>
        </div>

        <!-- 章节正文 -->
        <div
          v-show="!isCollapsed(segment.segmentId)"
          class="slice-segment__body"
        >
          <!-- 核心导语 Callout -->
          <div
            v-if="segment.calloutParagraphs && segment.calloutParagraphs.length > 0"
            class="slice-callout"
          >
            <p
              v-for="(para, pIdx) in segment.calloutParagraphs"
              :key="pIdx"
              class="slice-callout__para"
              v-html="renderRichText(para)"
            />
          </div>

          <!-- 带编号圆角方块的子模块列表 -->
          <div
            v-for="(mod, mIdx) in segment.modules || []"
            :key="`${segment.segmentId}-mod-${mod.no}-${mIdx}`"
            class="slice-module"
          >
            <div class="slice-module__head">
              <span class="slice-module__badge">{{ mod.no ?? mIdx + 1 }}</span>
              <h3
                class="slice-module__title"
                v-html="renderRichText(mod.title)"
              />
            </div>

            <!-- kind === 'list_watermark'（对应钉钉 type3：统一大白卡 + 右上角 56px 淡色水印） -->
            <div
              v-if="mod.kind === 'list_watermark' && mod.groups && mod.groups.length > 0"
              class="slice-card slice-card--watermark"
            >
              <svg
                class="slice-card__watermark"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="1.5"
                stroke-linecap="round"
                stroke-linejoin="round"
                aria-hidden="true"
                v-html="getIconInnerSvg(mod.groups[0]?.icon || 'layers')"
              />
              <div
                v-for="(grp, gIdx) in mod.groups"
                :key="gIdx"
                class="slice-watermark-group"
              >
                <div
                  v-if="grp.title"
                  class="slice-group-title"
                  v-html="renderRichText(grp.title)"
                />
                <ul class="slice-bullet-list">
                  <li
                    v-for="(bullet, bIdx) in grp.bullets || []"
                    :key="bIdx"
                    class="slice-bullet-item"
                  >
                    <span class="slice-bullet-dot" />
                    <span
                      class="slice-bullet-text"
                      v-html="renderRichText(bullet)"
                    />
                  </li>
                </ul>
              </div>
            </div>

            <!-- kind === 'list_cards'（对应钉钉 type2：独立带 1px 细边框白卡 + 左侧语义小图标） -->
            <div
              v-else-if="mod.kind === 'list_cards' && mod.groups && mod.groups.length > 0"
              class="slice-cards-stack"
            >
              <div
                v-for="(grp, gIdx) in mod.groups"
                :key="gIdx"
                class="slice-card slice-card--bordered"
              >
                <div
                  v-if="grp.title"
                  class="slice-card-head"
                >
                  <span class="slice-card-icon">
                    <svg
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="1.85"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                      v-html="getIconInnerSvg(grp.icon || 'target')"
                    />
                  </span>
                  <span
                    class="slice-group-title"
                    v-html="renderRichText(grp.title)"
                  />
                </div>
                <ul class="slice-bullet-list">
                  <li
                    v-for="(bullet, bIdx) in grp.bullets || []"
                    :key="bIdx"
                    class="slice-bullet-item"
                  >
                    <span class="slice-bullet-dot" />
                    <span
                      class="slice-bullet-text"
                      v-html="renderRichText(bullet)"
                    />
                  </li>
                </ul>
              </div>
            </div>

            <!-- kind === 'compare'（左右等宽双栏对比卡片） -->
            <div
              v-else-if="mod.kind === 'compare' && mod.compare"
              class="slice-compare"
            >
              <div class="slice-card slice-compare__col slice-compare__col--left">
                <div class="slice-compare__head">
                  <span class="compare-indicator compare-indicator--neutral" />
                  <span
                    class="slice-compare__title"
                    v-html="renderRichText(mod.compare.left?.title || '对比项 A')"
                  />
                </div>
                <ul class="slice-bullet-list">
                  <li
                    v-for="(bullet, bIdx) in mod.compare.left?.bullets || []"
                    :key="bIdx"
                    class="slice-bullet-item"
                  >
                    <span class="slice-bullet-dot" />
                    <span
                      class="slice-bullet-text"
                      v-html="renderRichText(bullet)"
                    />
                  </li>
                </ul>
              </div>

              <div class="slice-card slice-compare__col slice-compare__col--right">
                <div class="slice-compare__head">
                  <span class="compare-indicator compare-indicator--accent" />
                  <span
                    class="slice-compare__title"
                    v-html="renderRichText(mod.compare.right?.title || '对比项 B')"
                  />
                </div>
                <ul class="slice-bullet-list">
                  <li
                    v-for="(bullet, bIdx) in mod.compare.right?.bullets || []"
                    :key="bIdx"
                    class="slice-bullet-item"
                  >
                    <span class="slice-bullet-dot" />
                    <span
                      class="slice-bullet-text"
                      v-html="renderRichText(bullet)"
                    />
                  </li>
                </ul>
              </div>
            </div>

            <!-- kind === 'speakers'（核心发言提炼 + 两种钉钉原话金句卡） -->
            <div
              v-else-if="mod.kind === 'speakers'"
              class="slice-speakers-block"
            >
              <div
                v-if="mod.groups && mod.groups.length > 0"
                class="slice-cards-stack"
              >
                <div
                  v-for="(grp, gIdx) in mod.groups"
                  :key="gIdx"
                  class="slice-card slice-card--speaker-group"
                >
                  <svg
                    class="slice-card__watermark slice-card__watermark--sm"
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.5"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                    aria-hidden="true"
                    v-html="getIconInnerSvg(grp.icon || 'chat')"
                  />
                  <div
                    v-if="grp.title"
                    class="slice-card-head"
                  >
                    <span class="slice-card-icon">
                      <svg
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="1.85"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        v-html="getIconInnerSvg(grp.icon || 'user')"
                      />
                    </span>
                    <span
                      class="slice-group-title"
                      v-html="renderRichText(grp.title)"
                    />
                  </div>
                  <ul class="slice-bullet-list">
                    <li
                      v-for="(bullet, bIdx) in grp.bullets || []"
                      :key="bIdx"
                      class="slice-bullet-item"
                    >
                      <span class="slice-bullet-dot" />
                      <span
                        class="slice-bullet-text"
                        v-html="renderRichText(bullet)"
                      />
                    </li>
                  </ul>
                </div>
              </div>

              <div
                v-if="mod.quotes && mod.quotes.length > 0"
                class="slice-quotes-grid"
              >
                <div
                  v-for="(q, qIdx) in mod.quotes"
                  :key="qIdx"
                  class="slice-quote"
                  :class="
                    q.style === 'speaker_badge' ? 'slice-quote--badge' : 'slice-quote--mark'
                  "
                >
                  <template v-if="q.style === 'speaker_badge'">
                    <div class="slice-quote__speaker-top">
                      <span class="slice-quote__mic">
                        <svg
                          viewBox="0 0 24 24"
                          fill="none"
                          stroke="currentColor"
                          stroke-width="1.9"
                          stroke-linecap="round"
                          stroke-linejoin="round"
                          v-html="getIconInnerSvg('mic')"
                        />
                      </span>
                      <span
                        class="slice-quote__speaker-name"
                        v-html="renderRichText(q.speaker || '发言人')"
                      />
                    </div>
                    <blockquote
                      class="slice-quote__body slice-quote__body--bar"
                      v-html="renderRichText(q.quote)"
                    />
                  </template>
                  <template v-else>
                    <span
                      class="slice-quote__deco-mark"
                      aria-hidden="true"
                    >
                      ”
                    </span>
                    <p
                      class="slice-quote__body"
                      v-html="renderRichText(q.quote)"
                    />
                    <div
                      v-if="q.speaker"
                      class="slice-quote__attrib"
                    >
                      —— <span v-html="renderRichText(q.speaker)" />
                    </div>
                  </template>
                </div>
              </div>
            </div>

            <!-- kind === 'insights'（AI 洞察灯泡卡 .slice-conclusion） -->
            <div
              v-else-if="mod.kind === 'insights' && mod.insights && mod.insights.length > 0"
              class="slice-conclusion"
            >
              <div class="slice-conclusion__head">
                <span class="slice-conclusion__bulb">
                  <svg
                    viewBox="0 0 24 24"
                    fill="none"
                    stroke="currentColor"
                    stroke-width="1.9"
                    stroke-linecap="round"
                    stroke-linejoin="round"
                    v-html="getIconInnerSvg('bulb')"
                  />
                </span>
                <span class="slice-conclusion__label">AI 深度洞察</span>
              </div>
              <div class="slice-conclusion__list">
                <p
                  v-for="(insight, iIdx) in mod.insights"
                  :key="iIdx"
                  class="slice-conclusion__item"
                  v-html="renderRichText(insight)"
                />
              </div>
            </div>

            <!-- 兜底渲染（兼容未知 kind 字段） -->
            <div
              v-else
              class="slice-fallback-block"
            >
              <div
                v-if="mod.groups && mod.groups.length > 0"
                class="slice-cards-stack"
              >
                <div
                  v-for="(grp, gIdx) in mod.groups"
                  :key="gIdx"
                  class="slice-card slice-card--bordered"
                >
                  <div
                    v-if="grp.title"
                    class="slice-group-title"
                    v-html="renderRichText(grp.title)"
                  />
                  <ul class="slice-bullet-list">
                    <li
                      v-for="(bullet, bIdx) in grp.bullets || []"
                      :key="bIdx"
                      class="slice-bullet-item"
                    >
                      <span class="slice-bullet-dot" />
                      <span
                        class="slice-bullet-text"
                        v-html="renderRichText(bullet)"
                      />
                    </li>
                  </ul>
                </div>
              </div>
              <div
                v-if="mod.insights && mod.insights.length > 0"
                class="slice-conclusion"
              >
                <p
                  v-for="(insight, iIdx) in mod.insights"
                  :key="iIdx"
                  class="slice-conclusion__item"
                  v-html="renderRichText(insight)"
                />
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>

    <!-- 4. 底部免责声明 -->
    <footer class="slice-footer">
      <span>{{ report.disclaimer || 'AI生成可能有误，请注意核实细节' }}</span>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import DOMPurify from 'dompurify'
import type { MinutesAnalysisReport } from '@/api/meeting'

const MORANDI_PALETTE = ['#4a9bae', '#5a7fb0', '#b08a5a', '#b06a5a'] as const

const ICON_SVG_MAP: Record<string, string> = {
  target:
    '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.6" fill="currentColor" stroke="none"/>',
  shield: '<path d="M12 3l7 3v5c0 4.8-3 8.6-7 10-4-1.4-7-5.2-7-10V6l7-3z"/><path d="M9.5 12.2l1.8 1.8 3.6-3.8"/>',
  boxes:
    '<path d="M12 3l7 4v5l-7 4-7-4V7l7-4z"/><path d="M5 7l7 4 7-4"/><path d="M12 11v9"/>',
  gavel:
    '<path d="M14 4l6 6-2.5 2.5-6-6L14 4z"/><path d="M8.5 9.5l6 6-2 2-6-6 2-2z"/><path d="M11 14l-6.5 6.5"/><path d="M4 21h9"/>',
  database:
    '<ellipse cx="12" cy="6" rx="7" ry="3"/><path d="M5 6v6c0 1.7 3.1 3 7 3s7-1.3 7-3V6"/><path d="M5 12v6c0 1.7 3.1 3 7 3s7-1.3 7-3v-6"/>',
  robot:
    '<rect x="5" y="8" width="14" height="11" rx="3"/><path d="M12 4v4"/><circle cx="12" cy="3.5" r="1"/><circle cx="9.5" cy="13" r="1" fill="currentColor" stroke="none"/><circle cx="14.5" cy="13" r="1" fill="currentColor" stroke="none"/><path d="M9.5 16.5h5"/>',
  handshake:
    '<path d="M4 12l4-4 3 2 3-2 6 4"/><path d="M4 12l4 4c1.2 1.2 3 1.2 4.2 0L16 12"/><path d="M8 16l2 2c1 1 2.5 1 3.5 0l5.5-5"/>',
  alert:
    '<path d="M12 4L3.5 19h17L12 4z"/><line x1="12" y1="10" x2="12" y2="14"/><circle cx="12" cy="16.8" r="0.9" fill="currentColor" stroke="none"/>',
  calendar:
    '<rect x="4" y="5" width="16" height="15" rx="2"/><line x1="8" y1="3" x2="8" y2="7"/><line x1="16" y1="3" x2="16" y2="7"/><line x1="4" y1="10" x2="20" y2="10"/>',
  flag: '<path d="M5 21V4"/><path d="M5 5h11l-2 4 2 4H5"/>',
  chat: '<path d="M20 11.5c0 4-3.6 7-8 7-1.2 0-2.4-.2-3.4-.7L4 19l1.2-3.3C4.4 14.5 4 13 4 11.5 4 7.5 7.6 4.5 12 4.5s8 3 8 7z"/>',
  globe:
    '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><line x1="3.5" y1="9" x2="20.5" y2="9"/><line x1="3.5" y1="15" x2="20.5" y2="15"/>',
  chart:
    '<line x1="4" y1="19" x2="20" y2="19"/><rect x="6" y="12" width="3" height="7" rx="0.8"/><rect x="10.5" y="8" width="3" height="11" rx="0.8"/><rect x="15" y="5" width="3" height="14" rx="0.8"/>',
  layers:
    '<polygon points="12 3 3 8 12 13 21 8 12 3"/><polyline points="3 12.5 12 17.5 21 12.5"/><polyline points="3 17 12 22 21 17"/>',
  clock: '<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/>',
  bulb: '<path d="M9 18h6"/><path d="M10 21h4"/><path d="M12 3a6 6 0 0 0-3.8 10.6c.7.6 1.3 1.5 1.5 2.4h4.6c.2-.9.8-1.8 1.5-2.4A6 6 0 0 0 12 3z"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M6 11a6 6 0 0 0 12 0"/><line x1="12" y1="17" x2="12" y2="21"/><line x1="9" y1="21" x2="15" y2="21"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4.5 20a7.5 7.5 0 0 1 15 0"/>',
  list: '<line x1="9" y1="6" x2="20" y2="6"/><line x1="9" y1="12" x2="20" y2="12"/><line x1="9" y1="18" x2="20" y2="18"/><circle cx="4.5" cy="6" r="1.2" fill="currentColor" stroke="none"/><circle cx="4.5" cy="12" r="1.2" fill="currentColor" stroke="none"/><circle cx="4.5" cy="18" r="1.2" fill="currentColor" stroke="none"/>',
  check: '<circle cx="12" cy="12" r="9"/><path d="M8.5 12.5l2.3 2.3 4.7-5"/>',
}

const props = withDefaults(
  defineProps<{
    report: MinutesAnalysisReport
    fontScale?: number
    searchKeyword?: string
    activeMatchIndex?: number
  }>(),
  {
    fontScale: 1,
    searchKeyword: '',
    activeMatchIndex: 0,
  }
)

const emit = defineEmits<{
  (e: 'match-count-change', count: number): void
}>()

const canvasRef = ref<HTMLElement | null>(null)
const collapsedMap = ref<Record<string, boolean>>({})
const matchCount = ref(0)

const canvasStyle = computed(() => ({
  '--fm-font-scale': String(props.fontScale || 1),
}))

const hero = computed(
  () =>
    props.report?.hero ?? {
      category: '',
      title: '',
      timeLabel: '',
      subtitle: '',
      tags: [],
      meta: { meetingDate: '', topicCount: 0, durationLabel: '' },
    }
)

const heroTags = computed(() => (Array.isArray(hero.value.tags) ? hero.value.tags.filter(Boolean) : []))

const metaItems = computed(() => {
  const m = hero.value.meta
  const list: Array<{ label: string; value: string }> = [
    { label: '会议日期', value: m?.meetingDate || '-' },
    { label: '议题数', value: m?.topicCount != null ? `${m.topicCount} 个议题` : '-' },
    { label: '听记时长', value: m?.durationLabel || '-' },
  ]
  if (typeof m?.participantCount === 'number' && m.participantCount > 0) {
    list.push({ label: '参会人数', value: `${m.participantCount} 人` })
  }
  return list
})

const outlineItems = computed(() => (Array.isArray(props.report?.outline) ? props.report.outline : []))
const segments = computed(() => (Array.isArray(props.report?.segments) ? props.report.segments : []))

function normalizeHexColor(color: string | undefined, index: number): string {
  const fallback = MORANDI_PALETTE[index % MORANDI_PALETTE.length]
  if (!color) return fallback
  const trimmed = color.trim()
  if (/^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/.test(trimmed)) {
    return trimmed
  }
  return fallback
}

function hexToRgb(hex: string): [number, number, number] {
  let clean = hex.replace('#', '')
  if (clean.length === 3) {
    clean = clean
      .split('')
      .map((c) => c + c)
      .join('')
  }
  const num = Number.parseInt(clean, 16)
  if (Number.isNaN(num)) return [74, 155, 174]
  return [(num >> 16) & 255, (num >> 8) & 255, num & 255]
}

function rgba(hex: string, alpha: number): string {
  const [r, g, b] = hexToRgb(hex)
  return `rgba(${r}, ${g}, ${b}, ${alpha})`
}

function getSegmentStyle(accentColor: string | undefined, idx: number): Record<string, string> {
  const base = normalizeHexColor(accentColor, idx)
  return {
    '--level1-color': base,
    '--level2-color': rgba(base, 0.36),
    '--level3-color': rgba(base, 0.12),
    '--level4-color': rgba(base, 0.06),
  }
}

function getOutlineItemStyle(accentColor: string | undefined, idx: number): Record<string, string> {
  const base = normalizeHexColor(accentColor, idx)
  return {
    '--outline-accent': base,
    '--outline-line': rgba(base, 0.24),
    '--outline-halo': rgba(base, 0.16),
  }
}

function getIconInnerSvg(name?: string): string {
  const key = (name || '').trim().toLowerCase()
  return ICON_SVG_MAP[key] || ICON_SVG_MAP.layers
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
}

function highlightEscapedText(escaped: string, keyword: string): string {
  const trimmed = keyword.trim()
  if (!trimmed) return escaped
  const escapedKey = escapeHtml(trimmed)
  const regex = new RegExp(escapeRegExp(escapedKey), 'gi')
  return escaped.replace(regex, (matched) => `<mark class="search-hit">${matched}</mark>`)
}

function renderRichText(raw?: string): string {
  const text = String(raw ?? '')
  if (!text) return ''
  const keyword = props.searchKeyword || ''
  const parts = text.split(/(\*\*[^*]+\*\*)/g)
  const html = parts
    .map((part) => {
      if (part.startsWith('**') && part.endsWith('**') && part.length > 4) {
        const inner = escapeHtml(part.slice(2, -2))
        return `<strong class="hl-accent">${highlightEscapedText(inner, keyword)}</strong>`
      }
      return highlightEscapedText(escapeHtml(part), keyword)
    })
    .join('')

  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS: ['strong', 'mark'],
    ALLOWED_ATTR: ['class'],
  })
}

function isCollapsed(segmentId: string): boolean {
  return Boolean(collapsedMap.value[segmentId])
}

function toggleSegment(segmentId: string) {
  collapsedMap.value = {
    ...collapsedMap.value,
    [segmentId]: !collapsedMap.value[segmentId],
  }
}

function scrollToSegment(segmentId: string) {
  if (!segmentId) return
  if (collapsedMap.value[segmentId]) {
    collapsedMap.value = {
      ...collapsedMap.value,
      [segmentId]: false,
    }
  }
  nextTick(() => {
    const container = canvasRef.value
    if (!container) return
    const target = container.querySelector<HTMLElement>(
      `#segment-card-${CSS.escape(segmentId)}`
    )
    if (target) {
      target.scrollIntoView({ behavior: 'smooth', block: 'start' })
      target.classList.add('is-flash-focus')
      window.setTimeout(() => {
        target.classList.remove('is-flash-focus')
      }, 1100)
    }
  })
}

function syncSearchHits(scrollActive = false) {
  const container = canvasRef.value
  if (!container) {
    matchCount.value = 0
    emit('match-count-change', 0)
    return
  }

  const hits = Array.from(container.querySelectorAll<HTMLElement>('mark.search-hit'))
  matchCount.value = hits.length
  emit('match-count-change', hits.length)

  hits.forEach((el) => el.classList.remove('is-active-hit'))
  if (hits.length === 0) return

  const safeIdx = ((props.activeMatchIndex % hits.length) + hits.length) % hits.length
  const activeEl = hits[safeIdx]
  if (activeEl) {
    activeEl.classList.add('is-active-hit')
    if (scrollActive) {
      activeEl.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  }
}

function scrollToMatch(index: number) {
  const container = canvasRef.value
  if (!container) return
  const hits = Array.from(container.querySelectorAll<HTMLElement>('mark.search-hit'))
  if (hits.length === 0) return
  hits.forEach((el) => el.classList.remove('is-active-hit'))
  const safeIdx = ((index % hits.length) + hits.length) % hits.length
  const target = hits[safeIdx]
  if (target) {
    target.classList.add('is-active-hit')
    target.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }
}

function getMatchCount(): number {
  return matchCount.value
}

watch(
  () => props.searchKeyword,
  (kw) => {
    // 若开始查找，自动展开全部折叠章节以免遗漏命中
    if (kw && kw.trim()) {
      collapsedMap.value = {}
    }
    nextTick(() => {
      syncSearchHits(Boolean(kw && kw.trim()))
    })
  }
)

watch(
  () => props.activeMatchIndex,
  () => {
    if (props.searchKeyword && props.searchKeyword.trim()) {
      nextTick(() => syncSearchHits(true))
    }
  }
)

watch(
  () => props.report,
  () => {
    collapsedMap.value = {}
    nextTick(() => syncSearchHits(false))
  },
  { flush: 'post' }
)

defineExpose({
  scrollToSegment,
  scrollToMatch,
  getMatchCount,
})
</script>

<style scoped lang="scss">
.slice-report-canvas {
  --hero-accent: #4a9bae;
  --fm-font-scale: 1;
  background: #ffffff;
  border: 1px solid #e6ecf2;
  border-radius: 16px;
  overflow: hidden;
  box-shadow: 0 6px 24px -10px rgba(15, 23, 42, 0.08);
  color: #1f2329;
  font-size: calc(14px * var(--fm-font-scale));
  line-height: 1.72;
}

/* ==================== 1. Hero 封面横幅 ==================== */
.slice-header {
  border-bottom: 1px solid #edf1f5;
}

.slice-header__hero {
  position: relative;
  overflow: hidden;
  padding: 36px 36px 28px;
  background:
    radial-gradient(64% 85% at 88% 14%, rgba(74, 155, 174, 0.16) 0%, transparent 66%),
    radial-gradient(50% 65% at 14% 92%, rgba(90, 127, 176, 0.1) 0%, transparent 72%),
    linear-gradient(135deg, #e7f4f7 0%, #eff7fa 48%, #f6fbfc 100%);
  background-size: 140% 140%;
  animation: heroGradientShift 14s ease-in-out infinite alternate;
}

@keyframes heroGradientShift {
  0% {
    background-position: 0% 40%;
  }
  100% {
    background-position: 100% 60%;
  }
}

.slice-header__rings {
  position: absolute;
  top: -12px;
  right: -12px;
  width: 420px;
  height: 320px;
  pointer-events: none;
  opacity: 0.92;
  animation: heroRingBreath 9s ease-in-out infinite alternate;
}

@keyframes heroRingBreath {
  0% {
    transform: translate3d(0, 0, 0) scale(1);
    opacity: 0.86;
  }
  100% {
    transform: translate3d(-4px, 4px, 0) scale(1.03);
    opacity: 1;
  }
}

.slice-header__hero-inner {
  position: relative;
  z-index: 1;
  max-width: 720px;
}

.slice-header__kicker {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  color: var(--hero-accent);
  font-size: calc(13px * var(--fm-font-scale));
  font-weight: 600;
  letter-spacing: 0.04em;
  margin-bottom: 12px;

  .kicker-dash {
    width: 18px;
    height: 2px;
    border-radius: 2px;
    background: var(--hero-accent);
  }
}

.slice-header__title {
  margin: 0 0 12px;
  font-family: 'Noto Serif SC', 'Songti SC', 'STSong', 'SimSun', Georgia, serif;
  font-size: calc(28px * var(--fm-font-scale));
  font-weight: 700;
  line-height: 1.32;
  color: #1f2329;
  letter-spacing: 0.01em;
}

.slice-header__time {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: calc(13px * var(--fm-font-scale));
  color: #646a73;
  margin-bottom: 10px;

  .inline-svg-icon {
    width: 15px;
    height: 15px;
    color: var(--hero-accent);
    flex-shrink: 0;
  }
}

.slice-header__subtitle {
  margin: 0 0 18px;
  font-size: calc(14px * var(--fm-font-scale));
  color: #555e6b;
  line-height: 1.65;
}

.slice-header__tags {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.slice-header__tag {
  display: inline-flex;
  align-items: center;
  padding: 4px 12px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.78);
  border: 1px solid rgba(74, 155, 174, 0.24);
  color: #2f6c7a;
  font-size: calc(12px * var(--fm-font-scale));
  font-weight: 500;
  backdrop-filter: blur(8px);
}

.slice-header__meta {
  display: grid;
  grid-template-columns: repeat(var(--meta-cols, 3), minmax(0, 1fr));
  background: #ffffff;
  border-top: 1px solid #e9eff4;
  padding: 16px 36px;
  gap: 16px;
}

.slice-header__meta-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  position: relative;

  &:not(:last-child)::after {
    content: '';
    position: absolute;
    right: -8px;
    top: 4px;
    bottom: 4px;
    width: 1px;
    background: #eef2f6;
  }

  .meta-label {
    font-size: calc(12px * var(--fm-font-scale));
    font-weight: 600;
    color: var(--hero-accent);
  }

  .meta-value {
    font-size: calc(15px * var(--fm-font-scale));
    font-weight: 700;
    color: #1f2329;
  }
}

/* ==================== 2. 彩色时间线大纲 ==================== */
.slice-outline-section {
  padding: 24px 36px 20px;
  border-bottom: 1px solid #f0f3f7;
}

.slice-outline__header {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}

.slice-outline__icon {
  width: 28px;
  height: 28px;
  border-radius: 8px;
  background: #eff7fa;
  color: var(--hero-accent);
  display: inline-flex;
  align-items: center;
  justify-content: center;

  svg {
    width: 16px;
    height: 16px;
  }
}

.slice-outline__heading {
  margin: 0;
  font-size: calc(16px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
}

.slice-outline__list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}

.slice-outline__item {
  display: flex;
  align-items: stretch;
  gap: 14px;
  padding: 9px 12px;
  margin: 0 -12px;
  border-radius: 10px;
  cursor: pointer;
  transition: background-color 0.2s ease, transform 0.2s ease;

  &:hover {
    background: #f7fafc;

    .outline-arrow {
      transform: translateX(3px);
      color: var(--outline-accent);
    }
  }
}

.outline-rail {
  width: 16px;
  flex-shrink: 0;
  display: flex;
  flex-direction: column;
  align-items: center;
  padding-top: 6px;
  position: relative;
}

.outline-dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  background: var(--outline-accent);
  box-shadow: 0 0 0 4px var(--outline-halo);
  flex-shrink: 0;
  z-index: 1;
}

.outline-line {
  width: 2px;
  flex: 1;
  min-height: 22px;
  margin-top: 6px;
  margin-bottom: -15px;
  background: var(--outline-line);
  border-radius: 2px;
}

.outline-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.outline-title {
  font-size: calc(14.5px * var(--fm-font-scale));
  font-weight: 600;
  color: var(--outline-accent);
  line-height: 1.45;
}

.outline-time {
  font-size: calc(12px * var(--fm-font-scale));
  color: #8a94a6;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}

.outline-arrow {
  align-self: center;
  color: #b8c2d1;
  display: inline-flex;
  transition: transform 0.2s ease, color 0.2s ease;

  svg {
    width: 16px;
    height: 16px;
  }
}

/* ==================== 3. 多主题色分段章节 ==================== */
.slice-segments {
  padding: 24px 36px 28px;
  display: flex;
  flex-direction: column;
  gap: 24px;
}

.slice-segment {
  background: var(--level4-color);
  border: 1px solid var(--level3-color);
  border-radius: 14px;
  padding: 24px 28px;
  transition: box-shadow 0.28s ease, border-color 0.28s ease;
  scroll-margin-top: 20px;

  &.is-flash-focus {
    box-shadow: 0 0 0 3px var(--level2-color);
  }
}

.slice-segment__head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  cursor: pointer;
  user-select: none;
}

.slice-segment__head-main {
  flex: 1;
  min-width: 0;
}

.slice-segment__time {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: calc(12.5px * var(--fm-font-scale));
  font-weight: 600;
  color: var(--level1-color);
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  margin-bottom: 6px;

  .inline-svg-icon {
    width: 14px;
    height: 14px;
  }
}

.slice-segment__title {
  margin: 0 0 6px;
  font-size: calc(20px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
  line-height: 1.38;
}

.slice-segment__summary {
  margin: 0 0 12px;
  font-size: calc(13.5px * var(--fm-font-scale));
  color: #646a73;
  line-height: 1.62;
}

.slice-segment__rule {
  display: block;
  width: 36px;
  height: 2.5px;
  border-radius: 99px;
  background: var(--level1-color);
}

.slice-segment__toggle {
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 1px solid transparent;
  background: transparent;
  color: #7b8494;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  flex-shrink: 0;
  transition: transform 0.24s ease, background-color 0.2s ease, color 0.2s ease;

  svg {
    width: 18px;
    height: 18px;
  }

  &:hover {
    background: var(--level3-color);
    color: var(--level1-color);
  }
}

.slice-segment.is-collapsed .slice-segment__toggle {
  transform: rotate(-90deg);
}

.slice-segment__body {
  margin-top: 18px;
  display: flex;
  flex-direction: column;
  gap: 20px;
}

/* 核心导语 Callout */
.slice-callout {
  background: var(--level3-color);
  border-radius: 12px;
  padding: 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.slice-callout__para {
  margin: 0;
  font-size: calc(14px * var(--fm-font-scale));
  line-height: 1.75;
  color: #2c3440;
}

/* 子模块标题与编号方块 */
.slice-module {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.slice-module__head {
  display: flex;
  align-items: center;
  gap: 10px;
}

.slice-module__badge {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: var(--level1-color);
  color: #ffffff;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  font-variant-numeric: tabular-nums;
}

.slice-module__title {
  margin: 0;
  font-size: calc(15.5px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
  line-height: 1.4;
}

/* 通用白卡体系 */
.slice-card {
  position: relative;
  background: #ffffff;
  border-radius: 12px;
  padding: 18px 20px;
  overflow: hidden;
}

.slice-card--watermark {
  border: 1px solid rgba(15, 23, 42, 0.05);
  box-shadow: 0 2px 10px -4px rgba(15, 23, 42, 0.06);
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.slice-card__watermark {
  position: absolute;
  top: 12px;
  right: 16px;
  width: 56px;
  height: 56px;
  color: var(--level1-color);
  opacity: 0.08;
  pointer-events: none;

  &.slice-card__watermark--sm {
    width: 44px;
    height: 44px;
    top: 10px;
    right: 14px;
  }
}

.slice-watermark-group {
  position: relative;
  z-index: 1;

  &:not(:last-child) {
    padding-bottom: 14px;
    border-bottom: 1px dashed #ebeef3;
  }
}

.slice-cards-stack {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.slice-card--bordered,
.slice-card--speaker-group {
  border: 1px solid rgba(15, 23, 42, 0.09);
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.03);
}

.slice-card-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
}

.slice-card-icon {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  background: var(--level3-color);
  color: var(--level1-color);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;

  svg {
    width: 14px;
    height: 14px;
  }
}

.slice-group-title {
  font-size: calc(14.5px * var(--fm-font-scale));
  font-weight: 700;
  color: var(--level1-color);
  margin-bottom: 8px;
  line-height: 1.45;
}

.slice-card-head .slice-group-title {
  margin-bottom: 0;
}

/* 空心小圆点 ○ 列表 */
.slice-bullet-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.slice-bullet-item {
  display: flex;
  align-items: flex-start;
  gap: 10px;
  font-size: calc(14px * var(--fm-font-scale));
  line-height: 1.72;
  color: #303742;
}

.slice-bullet-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  border: 1.5px solid #94a3b8;
  background: transparent;
  margin-top: calc(0.65em);
  flex-shrink: 0;
}

.slice-bullet-text {
  flex: 1;
  min-width: 0;
}

/* 左右对比卡片 */
.slice-compare {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.slice-compare__col {
  border: 1px solid rgba(15, 23, 42, 0.08);
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.slice-compare__col--left {
  background: #fbfcfd;
  border-top: 3px solid #cbd5e1;
}

.slice-compare__col--right {
  background: #ffffff;
  border-color: var(--level2-color);
  border-top: 3px solid var(--level1-color);
}

.slice-compare__head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.compare-indicator {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;

  &--neutral {
    background: #94a3b8;
  }

  &--accent {
    background: var(--level1-color);
  }
}

.slice-compare__title {
  font-size: calc(14.5px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
}

.slice-compare__col--right .slice-compare__title {
  color: var(--level1-color);
}

/* 核心发言 & 两种原话金句卡 */
.slice-speakers-block {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.slice-quotes-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 12px;
}

.slice-quote {
  position: relative;
  background: #ffffff;
  border: 1px solid rgba(15, 23, 42, 0.08);
  border-radius: 12px;
  padding: 18px 20px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 12px;
  overflow: hidden;
}

.slice-quote__deco-mark {
  position: absolute;
  top: -6px;
  right: 16px;
  font-family: Georgia, 'Times New Roman', serif;
  font-size: 64px;
  line-height: 1;
  color: var(--level1-color);
  opacity: 0.16;
  pointer-events: none;
  user-select: none;
}

.slice-quote__body {
  position: relative;
  z-index: 1;
  margin: 0;
  font-size: calc(13.8px * var(--fm-font-scale));
  line-height: 1.75;
  color: #374151;
}

.slice-quote__attrib {
  text-align: right;
  font-size: calc(12.5px * var(--fm-font-scale));
  font-weight: 600;
  color: #6b7280;
}

.slice-quote__speaker-top {
  display: inline-flex;
  align-items: center;
  gap: 7px;
}

.slice-quote__mic {
  width: 22px;
  height: 22px;
  border-radius: 999px;
  background: var(--level3-color);
  color: var(--level1-color);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;

  svg {
    width: 13px;
    height: 13px;
  }
}

.slice-quote__speaker-name {
  font-size: calc(13.5px * var(--fm-font-scale));
  font-weight: 700;
  color: var(--level1-color);
}

.slice-quote__body--bar {
  padding-left: 12px;
  border-left: 3px solid var(--level2-color);
  color: #374151;
}

/* AI 洞察灯泡卡 */
.slice-conclusion {
  background: var(--level3-color);
  border: 1px solid var(--level2-color);
  border-radius: 12px;
  padding: 16px 20px;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.slice-conclusion__head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.slice-conclusion__bulb {
  width: 24px;
  height: 24px;
  border-radius: 7px;
  background: #ffffff;
  color: var(--level1-color);
  display: inline-flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 2px 6px rgba(15, 23, 42, 0.06);

  svg {
    width: 15px;
    height: 15px;
  }
}

.slice-conclusion__label {
  font-size: calc(13px * var(--fm-font-scale));
  font-weight: 700;
  color: var(--level1-color);
}

.slice-conclusion__list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.slice-conclusion__item {
  margin: 0;
  font-size: calc(13.8px * var(--fm-font-scale));
  line-height: 1.75;
  color: #2c3440;
}

/* 富文本关键词高亮 & 搜索命中高亮 */
:deep(.hl-accent) {
  color: var(--level1-color, #4a9bae);
  font-weight: 700;
}

:deep(mark.search-hit) {
  background: #fde047;
  color: #1f2329;
  border-radius: 3px;
  padding: 0 2px;
  box-shadow: 0 0 0 1px rgba(202, 138, 4, 0.25);

  &.is-active-hit {
    background: #f97316;
    color: #ffffff;
    box-shadow: 0 0 0 2px rgba(249, 115, 22, 0.35);
  }
}

/* 底部免责声明 */
.slice-footer {
  border-top: 1px solid #eef2f6;
  padding: 16px 36px 22px;
  text-align: center;
  font-size: 12px;
  color: #9aa3b2;
}

@media (max-width: 760px) {
  .slice-header__hero {
    padding: 24px 20px 20px;
  }

  .slice-header__meta {
    padding: 14px 20px;
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }

  .slice-header__meta-item:not(:last-child)::after {
    display: none;
  }

  .slice-outline-section,
  .slice-segments {
    padding: 18px 20px;
  }

  .slice-segment {
    padding: 18px 16px;
  }

  .slice-compare {
    grid-template-columns: 1fr;
  }
}
</style>
