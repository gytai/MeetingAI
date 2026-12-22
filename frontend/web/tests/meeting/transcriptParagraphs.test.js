import assert from 'node:assert/strict'
import {
  buildSpeakerParagraphGroups,
  joinParagraphText,
  mergeTranscriptParagraphs,
} from '../../src/utils/transcriptParagraphs.ts'

// 1. 同一说话人短停顿合并为一段
const merged = mergeTranscriptParagraphs([
  { transcriptId: 1, speakerLabel: '张三', content: '大家好', startMs: 0, endMs: 1000 },
  { transcriptId: 2, speakerLabel: '张三', content: '今天讨论预算', startMs: 1500, endMs: 2500 },
])
assert.equal(merged.length, 1)
assert.equal(merged[0].content, '大家好今天讨论预算')
assert.equal(merged[0].startMs, 0)
assert.equal(merged[0].endMs, 2500)
assert.equal(merged[0].itemCount, 2)
assert.deepEqual(merged[0].transcriptIds, [1, 2])

// 2. 停顿超过 5 秒拆分为两段
const longGap = mergeTranscriptParagraphs([
  { transcriptId: 1, speakerLabel: '张三', content: '第一句', startMs: 0, endMs: 1000 },
  { transcriptId: 2, speakerLabel: '张三', content: '第二句', startMs: 6001, endMs: 7000 },
])
assert.equal(longGap.length, 2)
assert.equal(longGap[0].content, '第一句')
assert.equal(longGap[1].content, '第二句')
assert.equal(longGap[1].startMs, 6001)

// 3. 不同说话人分段
const differentSpeaker = mergeTranscriptParagraphs([
  { transcriptId: 1, speakerLabel: '张三', content: '你好', startMs: 0, endMs: 1000 },
  { transcriptId: 2, speakerLabel: '李四', content: '你好', startMs: 1000, endMs: 2000 },
])
assert.equal(differentSpeaker.length, 2)
assert.equal(differentSpeaker[0].speakerLabel, '张三')
assert.equal(differentSpeaker[1].speakerLabel, '李四')

// 4. 超过字符上限分段
const overChars = mergeTranscriptParagraphs(
  [
    { transcriptId: 1, speakerLabel: '张三', content: '一二三四五六', startMs: 0, endMs: 1000 },
    { transcriptId: 2, speakerLabel: '张三', content: '七八九十甲乙', startMs: 1200, endMs: 2200 },
  ],
  { maxParagraphChars: 10 }
)
assert.equal(overChars.length, 2)
assert.equal(overChars[0].content, '一二三四五六')
assert.equal(overChars[1].content, '七八九十甲乙')

// 5. 短句句号转逗号
assert.equal(joinParagraphText('嗯。', '我们开始吧'), '嗯，我们开始吧')
assert.equal(joinParagraphText('然后。', '那个。'), '然后，那个。')
assert.equal(joinParagraphText('那个。', '，先看方案'), '那个，先看方案')
assert.equal(joinParagraphText('这是一个完整的长句子。', '下一句'), '这是一个完整的长句子。下一句')

// 6. 英文单词与数字间自动补空格
assert.equal(joinParagraphText('hello', 'world'), 'hello world')
assert.equal(joinParagraphText('meeting', '2026'), 'meeting 2026')
assert.equal(joinParagraphText('10', '20'), '10 20')
assert.equal(joinParagraphText('中文', 'English'), '中文English')

// 7. 说话人卡片分组 + 卡片内自然段合并
const groups = buildSpeakerParagraphGroups([
  { transcriptId: 1, speakerLabel: '张三', content: '大家好', startMs: 0, endMs: 1000 },
  { transcriptId: 2, speakerLabel: '张三', content: '今天开会', startMs: 1200, endMs: 2000 },
  { transcriptId: 3, speakerLabel: '李四', content: '好的', startMs: 2500, endMs: 3000 },
  { transcriptId: 4, speakerLabel: '张三', content: '收到', startMs: 4000, endMs: 4500 },
  { transcriptId: 5, speakerLabel: '张三', content: '继续', startMs: 11000, endMs: 11500 },
  { transcriptId: 6, speakerLabel: '张三', content: '   ', startMs: 11600, endMs: 11700 },
])
assert.equal(groups.length, 3)
assert.deepEqual(
  groups.map((g) => g.speakerLabel),
  ['张三', '李四', '张三']
)
assert.equal(groups[0].paragraphs.length, 1)
assert.equal(groups[0].paragraphs[0].content, '大家好今天开会')
assert.equal(groups[0].paragraphs[0].itemCount, 2)
assert.equal(groups[1].paragraphs.length, 1)
assert.equal(groups[1].paragraphs[0].content, '好的')
assert.equal(groups[2].paragraphs.length, 2)
assert.equal(groups[2].paragraphs[0].content, '收到')
assert.equal(groups[2].paragraphs[1].content, '继续')

console.log('transcriptParagraphs tests passed')
