import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { compileFunction } from 'node:vm'
import { computed, nextTick, ref } from 'vue'
import { compileScript, parse } from 'vue/compiler-sfc'
import { mergeTranscriptParagraphs } from '../../src/utils/transcriptParagraphs.ts'

// 与桌面会议室相同的方式，只运行手机会议室的实际脚本逻辑，避开挂载时的网络与麦克风。
const source = readFileSync(
  new URL('../../src/views/meeting/mobile/room/index.vue', import.meta.url),
  'utf8'
)
const { descriptor } = parse(source)
const { scriptSetupAst } = compileScript(descriptor, { id: 'mobile-room-time' })
const body = scriptSetupAst
  .filter((node) => node.type !== 'ImportDeclaration')
  .map((node) => descriptor.scriptSetup.content.slice(node.start, node.end))
  .join('\n')
const bindings = {
  computed,
  nextTick,
  ref,
  useRoute: () => ({ params: { meetingId: 1 }, fullPath: '/m/room/1' }),
  useRouter: () => ({}),
  onMounted() {},
  onBeforeUnmount() {},
  ElMessage: { warning() {}, error() {}, success() {} },
  modal: { confirm: async () => {} },
  buildMeetingWsUrl: () => 'ws://localhost/meeting/1',
  endMeeting: async () => ({ data: null }),
  getMeeting: async () => ({ data: null }),
  getMeetingMinutes: async () => ({ data: null }),
  listMeetingTranscripts: async () => ({ data: [] }),
  unwrapListResponse: (res) => (Array.isArray(res?.data) ? res.data : []),
  isRealSpeakerLabel: () => false,
  mergeTranscriptParagraphs,
}
const room = compileFunction(
  `${stripTypeScriptTypes(body)}\nreturn { handleServerMessage, transcripts, meetingStartEpochMs, interimStartMs, formatUtteranceTime, displayParagraphs }`,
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
  transcriptId: 21,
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
  transcriptId: 22,
  seqNo: 2,
  speakerLabel: '张三',
  content: '今天讨论预算',
  startMs: 4000,
  endMs: 5000,
  isFinal: true,
})
const paras = room.displayParagraphs.value
assert.equal(paras.length, 1)
assert.deepEqual(paras[0].entryStartMsList, [3000, 4000])

// 缺 startMs 的定稿：存 null，显示为空，不伪造。
receive('TRANSCRIPT_UPDATE', {
  transcriptId: 23,
  seqNo: 3,
  speakerLabel: '张三',
  content: '没有时间戳的句子',
  isFinal: true,
})
assert.equal(room.transcripts.value[2].startMs, null)
assert.equal(room.formatUtteranceTime(room.transcripts.value[2].startMs), '')

// 同 ID 定稿更新：时刻与内容同步刷新。
receive('TRANSCRIPT_UPDATE', {
  transcriptId: 21,
  seqNo: 1,
  speakerLabel: '张三',
  content: '大家好（定稿修订）',
  startMs: 3000,
  endMs: 3900,
  isFinal: true,
})
assert.equal(room.transcripts.value[0].content, '大家好（定稿修订）')
assert.equal(room.formatUtteranceTime(room.transcripts.value[0].startMs), '23:30:03')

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

// 模板：每句时刻与段内其余各句时刻均可见，临时字幕无时刻时仍显示“实时”。
assert.ok(source.includes('formatUtteranceTime(para.entryStartMsList[0])'), '每句应显示开口时刻')
assert.ok(source.includes('class="ts-subtimes"'), '段内其余各句时刻应独立可见')
assert.ok(
  source.includes("interimStartMs !== null ? formatUtteranceTime(interimStartMs) : '实时'"),
  '临时字幕缺时刻时显示实时'
)
assert.ok(
  !source.includes('elapsedSeconds.value * 1000'),
  '不得用计时器秒数伪造说话时间'
)

console.log('mobileRoomTranscriptTime tests passed')
