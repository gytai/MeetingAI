/**
 * 逐字稿自然段合并纯函数工具（不依赖 Vue / Element Plus，便于 Node 原生执行单测）。
 */

export interface TranscriptLike {
  transcriptId?: number
  seqNo?: number
  speakerLabel?: string
  content: string
  /** 相对会议开始的偏移毫秒；缺时间时为 null/undefined，显示层不得伪造 */
  startMs?: number | null
  endMs?: number | null
  sourceType?: string
}

export interface TranscriptParagraph {
  key: string
  speakerLabel: string
  startMs: number
  endMs: number
  content: string
  sourceType?: string
  itemCount: number
  transcriptIds: number[]
  /** 段内每条原始转写的开口偏移（顺序与 content 拼接顺序一致）；缺时间为 null，供逐条显示真实时刻 */
  entryStartMsList: (number | null)[]
}

export interface TranscriptSpeakerParagraphGroup {
  key: string
  speakerLabel: string
  startMs: number
  /** 组内首条转写的原始开口偏移；缺时间为 null（startMs 为参与计算的兜底值） */
  startMsRaw: number | null
  sourceType?: string
  paragraphs: TranscriptParagraph[]
}

export interface TranscriptParagraphOptions {
  maxGapMs?: number
  maxParagraphChars?: number
  maxParagraphDurationMs?: number
}

const PUNCTUATION_RE = /[\s，。！？；：、,.!?;:…—\-"'“”‘’（）()【】\[\]]/g
const NEXT_START_PUNCTUATION_RE = /^[，。！？；：、,.!?;:…]/
const ASCII_ALNUM_END_RE = /[A-Za-z0-9]$/
const ASCII_ALNUM_START_RE = /^[A-Za-z0-9]/

/** 将同一说话人相邻的碎片文本平滑拼接为一个自然段。 */
export function joinParagraphText(prev: string, next: string): string {
  const left = (prev || '').trim()
  const right = (next || '').trim()
  if (!left) return right
  if (!right) return left

  // 口语短句（如“嗯。”“然后。”“那个。”）后接后续内容时，句号转为逗号衔接。
  if (left.endsWith('。')) {
    const body = left.replace(PUNCTUATION_RE, '')
    if (body.length <= 6) {
      if (NEXT_START_PUNCTUATION_RE.test(right)) {
        return left.slice(0, -1) + right
      }
      return `${left.slice(0, -1)}，${right}`
    }
  }

  // 英文单词/数字边界自动补一个空格。
  if (ASCII_ALNUM_END_RE.test(left) && ASCII_ALNUM_START_RE.test(right)) {
    return `${left} ${right}`
  }

  return left + right
}

/** 将逐字稿条目按说话人、停顿、字符数与时长阈值合并为自然段落。 */
export function mergeTranscriptParagraphs<T extends TranscriptLike>(
  items: T[],
  options?: TranscriptParagraphOptions
): TranscriptParagraph[] {
  const maxGapMs = options?.maxGapMs ?? 5000
  const maxParagraphChars = options?.maxParagraphChars ?? 180
  const maxParagraphDurationMs = options?.maxParagraphDurationMs ?? 45000

  const paragraphs: TranscriptParagraph[] = []
  if (!Array.isArray(items)) return paragraphs

  for (const item of items) {
    const content = (item?.content || '').trim()
    if (!content) continue

    const speakerLabel = item.speakerLabel || '说话人 1'
    // 原始偏移可能缺失（null/非有限数），仅用于显示；计算仍用兜底值，缺时间不伪造。
    const rawStartMs =
      typeof item.startMs === 'number' && Number.isFinite(item.startMs) ? item.startMs : null
    const startMs = rawStartMs ?? 0
    const endMs =
      typeof item.endMs === 'number' && Number.isFinite(item.endMs) ? item.endMs : startMs
    const transcriptId = typeof item.transcriptId === 'number' ? item.transcriptId : undefined

    const last = paragraphs[paragraphs.length - 1]
    if (last && last.speakerLabel === speakerLabel) {
      const gapMs = Math.max(0, startMs - last.endMs)
      const mergedContent = joinParagraphText(last.content, content)
      const nextEndMs = Math.max(last.endMs, endMs)
      const totalSpanMs = nextEndMs - last.startMs

      if (
        gapMs <= maxGapMs &&
        mergedContent.length <= maxParagraphChars &&
        totalSpanMs <= maxParagraphDurationMs
      ) {
        last.content = mergedContent
        last.endMs = nextEndMs
        last.itemCount += 1
        last.entryStartMsList.push(rawStartMs)
        if (transcriptId !== undefined) last.transcriptIds.push(transcriptId)
        if (!last.sourceType && item.sourceType) last.sourceType = item.sourceType
        continue
      }
    }

    const anchor = transcriptId ?? item.seqNo ?? paragraphs.length
    paragraphs.push({
      key: `para-${anchor}-${startMs}-${speakerLabel}-${paragraphs.length}`,
      speakerLabel,
      startMs,
      endMs,
      content,
      sourceType: item.sourceType,
      itemCount: 1,
      transcriptIds: transcriptId !== undefined ? [transcriptId] : [],
      entryStartMsList: [rawStartMs],
    })
  }

  return paragraphs
}

/** 先按连续说话人分卡片，再在卡片内把连续碎句合并为自然段落。 */
export function buildSpeakerParagraphGroups<T extends TranscriptLike>(
  items: T[],
  options?: TranscriptParagraphOptions
): TranscriptSpeakerParagraphGroup[] {
  const groups: TranscriptSpeakerParagraphGroup[] = []
  if (!Array.isArray(items)) return groups

  let current:
    | {
        speakerLabel: string
        startMs: number
        startMsRaw: number | null
        sourceType?: string
        key: string
        items: T[]
      }
    | null = null

  const flush = () => {
    if (!current) return
    groups.push({
      key: current.key,
      speakerLabel: current.speakerLabel,
      startMs: current.startMs,
      startMsRaw: current.startMsRaw,
      sourceType: current.sourceType,
      paragraphs: mergeTranscriptParagraphs(current.items, options),
    })
    current = null
  }

  for (const item of items) {
    const content = (item?.content || '').trim()
    if (!content) continue
    const speakerLabel = item.speakerLabel || '说话人 1'
    const rawStartMs =
      typeof item.startMs === 'number' && Number.isFinite(item.startMs) ? item.startMs : null
    const startMs = rawStartMs ?? 0
    const anchor = item.transcriptId ?? item.seqNo ?? groups.length

    if (current && current.speakerLabel === speakerLabel) {
      current.items.push(item)
      continue
    }

    flush()
    current = {
      speakerLabel,
      startMs,
      startMsRaw: rawStartMs,
      sourceType: item.sourceType,
      key: `group-${anchor}-${startMs}-${speakerLabel}-${groups.length}`,
      items: [item],
    }
  }
  flush()

  return groups
}
