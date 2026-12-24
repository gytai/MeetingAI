import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { compileFunction } from 'node:vm'
import { computed, nextTick, ref } from 'vue'
import { compileScript, parse } from 'vue/compiler-sfc'
import { buildSpeakerParagraphGroups } from '../../src/utils/transcriptParagraphs.ts'

/* ==================== 1. 共享合并工具：逐条开口时间不丢失 ==================== */

// 同一说话人相邻两条（停顿 < 5s）仍合并为一段，但每条的开口时间独立保留，0 是有效偏移。
const merged = buildSpeakerParagraphGroups([
  { transcriptId: 1, speakerLabel: '张三', content: '大家好', startMs: 0, endMs: 900 },
  { transcriptId: 2, speakerLabel: '张三', content: '今天讨论预算', startMs: 1500, endMs: 2500 },
])
assert.equal(merged.length, 1)
assert.equal(merged[0].paragraphs.length, 1)
assert.deepEqual(merged[0].paragraphs[0].entryStartMsList, [0, 1500])
assert.equal(merged[0].startMsRaw, 0)

// 缺时间的条目不伪造：entryStartMsList 记录 null，组基准同样为 null。
const missing = buildSpeakerParagraphGroups([
  { transcriptId: 3, speakerLabel: '李四', content: '离线导入的句子' },
])
assert.deepEqual(missing[0].paragraphs[0].entryStartMsList, [null])
assert.equal(missing[0].startMsRaw, null)

/* ==================== 2. 会议室视图：绝对时刻显示逻辑 ==================== */

// 与 roomQa 相同的方式，只运行会议室实际脚本逻辑，避开挂载时的网络与麦克风。
const source = readFileSync(
  new URL('../../src/views/meeting/room/index.vue', import.meta.url),
  'utf8'
)
const { descriptor } = parse(source)
const { scriptSetupAst } = compileScript(descriptor, { id: 'meeting-room-time' })
const body = scriptSetupAst
  .filter((node) => node.type !== 'ImportDeclaration')
  .map((node) => descriptor.scriptSetup.content.slice(node.start, node.end))
  .join('\n')
const bindings = {
  computed,
  nextTick,
  ref,
  buildSpeakerParagraphGroups,
  useRoute: () => ({ params: { meetingId: 1 } }),
  useRouter: () => ({}),
  useTemplateRef: () => ref(null),
  onMounted() {},
  onBeforeUnmount() {},
  ElMessage: { warning() {} },
  ElNotification: () => {},
  performance: { now: () => 100, measure: () => {} },
}
const room = compileFunction(
  `${stripTypeScriptTypes(body)}\nreturn { handleServerMessage, transcripts, meetingStartEpochMs, interimStartMs, formatUtteranceTime, groupedTranscripts }`,
  Object.keys(bindings)
)(...Object.values(bindings))
const receive = (type, payload) => room.handleServerMessage({ type, payload })

// 会议真实开始时间：本地 23:30:00，便于验证跨天。
const startEpoch = new Date(2026, 0, 2, 23, 30, 0).getTime()
receive('SESSION_READY', { meetingId: 1, startTime: new Date(startEpoch).toISOString() })
assert.equal(room.meetingStartEpochMs.value, startEpoch)

// 零偏移是有效时刻，不显示为空。
assert.equal(room.formatUtteranceTime(0), '23:30:00')
// 超过一小时不截断。
assert.equal(room.formatUtteranceTime(2 * 3600 * 1000), '01:30:00')
// 跨天：23:30 + 45 分钟 → 次日 00:15。
assert.equal(room.formatUtteranceTime(45 * 60 * 1000), '00:15:00')
// 缺偏移不伪造。
assert.equal(room.formatUtteranceTime(null), '')
assert.equal(room.formatUtteranceTime(undefined), '')

// 实时定稿：保留服务端相对偏移，不用计时器冒充。
receive('TRANSCRIPT_UPDATE', {
  transcriptId: 11,
  seqNo: 1,
  speakerLabel: '张三',
  content: '大家好',
  startMs: 3000,
  endMs: 3900,
  isFinal: true,
})
assert.equal(room.transcripts.value[0].startMs, 3000)
assert.equal(room.formatUtteranceTime(3000), '23:30:03')

// 同人相邻两条：合并为一段但两句时间都独立保留。
receive('TRANSCRIPT_UPDATE', {
  transcriptId: 12,
  seqNo: 2,
  speakerLabel: '张三',
  content: '今天讨论预算',
  startMs: 4000,
  endMs: 5000,
  isFinal: true,
})
const paras = room.groupedTranscripts.value[0].paragraphs
assert.equal(paras.length, 1)
assert.deepEqual(paras[0].entryStartMsList, [3000, 4000])

// 缺 startMs 的定稿：存 null，显示为空，不伪造。
receive('TRANSCRIPT_UPDATE', {
  transcriptId: 13,
  seqNo: 3,
  speakerLabel: '张三',
  content: '没有时间戳的句子',
  isFinal: true,
})
assert.equal(room.transcripts.value[2].startMs, null)
assert.equal(room.formatUtteranceTime(room.transcripts.value[2].startMs), '')

// 刷新一致：同 ID 定稿更新与刷新后 REST 加载的同一条，显示时刻一致。
receive('TRANSCRIPT_UPDATE', {
  transcriptId: 11,
  seqNo: 1,
  speakerLabel: '张三',
  content: '大家好（定稿修订）',
  startMs: 3000,
  endMs: 3900,
  isFinal: true,
})
assert.equal(room.transcripts.value[0].content, '大家好（定稿修订）')
assert.equal(room.formatUtteranceTime(room.transcripts.value[0].startMs), '23:30:03')
// 模拟刷新后 REST 直接加载的条目：同一基准下时刻显示与 WS 实时一致。
const restItem = {
  transcriptId: 11,
  meetingId: 1,
  seqNo: 1,
  speakerLabel: '张三',
  content: '大家好（定稿修订）',
  startMs: 3000,
  endMs: 3900,
  isFinal: 1,
}
assert.equal(room.formatUtteranceTime(restItem.startMs), room.formatUtteranceTime(3000))

// 临时字幕：有有效 startMs 记录开口偏移，定稿后清空。
receive('TRANSCRIPT_UPDATE', {
  seqNo: 4,
  speakerLabel: '李四',
  content: '临时识别中',
  startMs: 6000,
  isFinal: false,
})
assert.equal(room.interimStartMs.value, 6000)
receive('TRANSCRIPT_UPDATE', {
  seqNo: 4,
  speakerLabel: '李四',
  content: '临时识别中',
  startMs: 6000,
  isFinal: true,
})
assert.equal(room.interimStartMs.value, null)

// 缺会议开始时间（离线导入）：回退相对进度时间，不显示绝对时刻。
room.meetingStartEpochMs.value = null
assert.equal(room.formatUtteranceTime(65000), '01:05')
assert.equal(room.formatUtteranceTime(null), '')

console.log('roomTranscriptTime tests passed')