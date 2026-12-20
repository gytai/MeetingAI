<template>
  <div
    class="chapter-list-panel"
    :style="{ '--fm-font-scale': String(fontScale || 1) }"
  >
    <div class="chapter-toolbar">
      <button
        type="button"
        class="chapter-detail-toggle"
        @click="showDetails = !showDetails"
      >
        <svg
          v-if="showDetails"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.9"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M17.94 17.94A10.94 10.94 0 0 1 12 20c-5 0-9.27-3.11-11-8a11.4 11.4 0 0 1 4.22-5.48" />
          <path d="M9.9 4.24A10.7 10.7 0 0 1 12 4c5 0 9.27 3.11 11 8a11.35 11.35 0 0 1-2.58 4.02" />
          <line
            x1="2"
            y1="2"
            x2="22"
            y2="22"
          />
        </svg>
        <svg
          v-else
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="1.9"
          stroke-linecap="round"
          stroke-linejoin="round"
        >
          <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
          <circle
            cx="12"
            cy="12"
            r="3"
          />
        </svg>
        <span>{{ showDetails ? '隐藏章节详情' : '显示章节详情' }}</span>
      </button>

      <span class="chapter-count-meta">共 {{ chapters.length }} 个章节 · 点击可跳转至 AI 纪要正文</span>
    </div>

    <div
      v-if="chapters.length === 0"
      class="chapter-empty"
    >
      暂无章节速览数据，请先生成 AI 纪要分析。
    </div>

    <div
      v-else
      class="chapter-items"
    >
      <div
        v-for="(chapter, idx) in chapters"
        :key="chapter.segmentId || idx"
        class="chapter-row"
        role="button"
        tabindex="0"
        @click="emit('jump-segment', chapter.segmentId)"
        @keydown.enter.prevent="emit('jump-segment', chapter.segmentId)"
      >
        <div class="chapter-time-col">
          <span class="chapter-time-pill">{{ chapter.timestamp || `00:0${idx}:00` }}</span>
        </div>

        <div class="chapter-content-col">
          <div class="chapter-title-row">
            <h3
              class="chapter-title"
              v-html="renderText(chapter.title)"
            />
            <span class="chapter-jump-hint">
              查看详情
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
          </div>

          <p
            v-if="showDetails && chapter.summary"
            class="chapter-summary"
            v-html="renderText(chapter.summary)"
          />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue'
import DOMPurify from 'dompurify'
import type { MinutesAnalysisChapterOverview } from '@/api/meeting'

const props = withDefaults(
  defineProps<{
    chapters: MinutesAnalysisChapterOverview[]
    fontScale?: number
    searchKeyword?: string
  }>(),
  {
    fontScale: 1,
    searchKeyword: '',
  }
)

const emit = defineEmits<{
  (e: 'jump-segment', segmentId: string): void
}>()

const showDetails = ref(true)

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

function renderText(raw?: string): string {
  const escaped = escapeHtml(String(raw ?? ''))
  const kw = props.searchKeyword?.trim()
  if (!kw) return escaped
  const escapedKw = escapeHtml(kw)
  const regex = new RegExp(escapeRegExp(escapedKw), 'gi')
  const html = escaped.replace(regex, (m) => `<mark class="search-hit">${m}</mark>`)
  return DOMPurify.sanitize(html, {
    ALLOWED_TAGS: ['mark'],
    ALLOWED_ATTR: ['class'],
  })
}
</script>

<style scoped lang="scss">
.chapter-list-panel {
  --fm-font-scale: 1;
  background: #ffffff;
  border: 1px solid #e6ecf2;
  border-radius: 16px;
  padding: 24px 32px;
  box-shadow: 0 6px 24px -10px rgba(15, 23, 42, 0.08);
}

.chapter-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 12px;
  padding-bottom: 18px;
  margin-bottom: 10px;
  border-bottom: 1px solid #eff3f7;
}

.chapter-detail-toggle {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 7px 14px;
  border-radius: 999px;
  border: 1px solid #dde4ee;
  background: #f8fafd;
  color: #374151;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s ease;

  svg {
    width: 15px;
    height: 15px;
    color: #4f6ef7;
  }

  &:hover {
    background: #eef2ff;
    border-color: #c7d2fe;
    color: #3b52d6;
  }
}

.chapter-count-meta {
  font-size: 12px;
  color: #8a94a6;
}

.chapter-empty {
  padding: 48px 16px;
  text-align: center;
  font-size: 13.5px;
  color: #8a94a6;
}

.chapter-items {
  display: flex;
  flex-direction: column;
}

.chapter-row {
  display: flex;
  align-items: flex-start;
  gap: 16px;
  padding: 16px 14px;
  margin: 0 -14px;
  border-radius: 12px;
  cursor: pointer;
  transition: background-color 0.2s ease;

  &:not(:last-child) {
    border-bottom: 1px solid #f2f5f9;
  }

  &:hover {
    background: #f6f8ff;

    .chapter-title {
      color: #4f6ef7;
    }

    .chapter-jump-hint {
      opacity: 1;
      transform: translateX(0);
    }
  }
}

.chapter-time-col {
  flex-shrink: 0;
  padding-top: 2px;
}

.chapter-time-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 78px;
  padding: 4px 11px;
  border-radius: 999px;
  background: #eef2ff;
  color: #4f6ef7;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 12.5px;
  font-weight: 600;
  letter-spacing: 0.02em;
}

.chapter-content-col {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.chapter-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.chapter-title {
  margin: 0;
  font-size: calc(15.5px * var(--fm-font-scale));
  font-weight: 700;
  color: #1f2329;
  line-height: 1.45;
  transition: color 0.2s ease;
}

.chapter-jump-hint {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: 12px;
  font-weight: 500;
  color: #4f6ef7;
  flex-shrink: 0;
  opacity: 0;
  transform: translateX(-4px);
  transition: opacity 0.2s ease, transform 0.2s ease;

  svg {
    width: 14px;
    height: 14px;
  }
}

.chapter-summary {
  margin: 0;
  font-size: calc(13.8px * var(--fm-font-scale));
  line-height: 1.72;
  color: #646a73;
}

:deep(mark.search-hit) {
  background: #fde047;
  color: #1f2329;
  border-radius: 3px;
  padding: 0 2px;
}

@media (max-width: 680px) {
  .chapter-list-panel {
    padding: 18px 18px;
  }

  .chapter-row {
    flex-direction: column;
    gap: 8px;
  }

  .chapter-jump-hint {
    opacity: 1;
    transform: none;
  }
}
</style>
