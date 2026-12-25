import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'
import { compileFunction } from 'node:vm'
import { computed, nextTick, ref } from 'vue'
import { compileScript, parse } from 'vue/compiler-sfc'

// 只运行会议室的实际消息处理逻辑，避开挂载时的麦克风授权和网络连接。
const source = readFileSync(
  new URL('../../src/views/meeting/room/index.vue', import.meta.url),
  'utf8'
)
const { descriptor } = parse(source)
const { scriptSetupAst } = compileScript(descriptor, { id: 'meeting-room-qa' })
const body = scriptSetupAst
  .filter((node) => node.type !== 'ImportDeclaration')
  .map((node) => descriptor.scriptSetup.content.slice(node.start, node.end))
  .join('\n')
const notifications = []
const timings = []
const bindings = {
  computed,
  nextTick,
  ref,
  useRoute: () => ({ params: { meetingId: 1 } }),
  useRouter: () => ({}),
  useTemplateRef: () => ref(null),
  onMounted() {},
  onBeforeUnmount() {},
  ElMessage: { warning() {} },
  ElNotification: (alert) => notifications.push(alert),
  performance: { now: () => 100, measure: (...args) => timings.push(args) },
}
const room = compileFunction(
  `${stripTypeScriptTypes(body)}\nreturn { handleServerMessage, qaMessages, activeRightTab, showQaTab, insights, isPlayingAudio, avatarState }`,
  Object.keys(bindings)
)(...Object.values(bindings))
const receive = (type, payload) => room.handleServerMessage({ type, payload })
const start = (turnId) =>
  receive('QA_STARTED', { turnId, question: '谁负责？', askerLabel: '小李', inputType: 'voice' })
const delta = (turnId, text) =>
  receive('QA_DELTA', { turnId, delta: text, accumulatedText: text, isFinal: false })
const messages = room.qaMessages.value

// 首字到达前已能看见问题，重复开始事件不应重复建气泡。
start('a')
start('a')
assert.equal(room.activeRightTab.value, 'qa')
assert.equal(messages.length, 1)
assert.equal(messages[0].askerLabel, '小李')
assert.equal(messages[0].question, '谁负责？')
assert.equal(messages[0].streaming, true)
assert.equal(messages[0].displayAnswer, '')

// 提醒先展示，后续的逐字回复不抢走当前提醒卡。
receive('PROACTIVE_INSIGHT', { insightId: 12, severity: 9, notifyType: '1', title: '排期冲突' })
delta('a', '小')
delta('a', '小王')
await nextTick()
assert.equal(room.activeRightTab.value, 'insights')
assert.equal(messages.length, 1)
assert.equal(messages[0].displayAnswer, '小王')
assert.deepEqual(timings, [['meeting.qa.started-to-first-text', { start: 100 }]])
receive('QA_DONE', { turnId: 'a', fullAnswer: '小王。', firstTokenMs: 350 })
assert.equal(messages[0].streaming, false)
assert.equal(messages[0].displayAnswer, '小王。')
assert.equal(messages[0].firstTokenMs, 350)

room.showQaTab()
receive('INSIGHT_VOICE_CONFIRMED', { insightId: 12, notifyType: '2' })
receive('INSIGHT_VOICE_CONFIRMED', { insightId: 99, notifyType: '2' })
assert.equal(room.insights.value.length, 1)
assert.equal(room.insights.value[0].notifyType, '2')
assert.equal(room.activeRightTab.value, 'qa')
assert.equal(notifications.length, 1)

// 新问题替代旧问题，旧事件不得误伤新轮。切换备用模型仍需等待首字。
start('b')
start('c')
assert.equal(messages[1].streaming, false)
assert.ok(messages[1].stopReason)
delta('b', '已过期')
assert.equal(messages[1].displayAnswer, '')
receive('ERROR', { code: 'FAST_BRAIN_ERROR', turnId: 'b' })
receive('ERROR', { code: 'PROVIDER_FALLBACK' })
assert.equal(messages[2].streaming, true)
receive('ERROR', { code: 'FAST_BRAIN_ERROR', turnId: 'c' })
assert.equal(messages[2].streaming, false)
assert.ok(messages[2].stopReason)

start('d')
receive('INTERRUPTED_ACK', { turnId: 'd', spokenAnswer: '', discardedChars: 0 })
delta('d', '过期回复')
assert.equal(messages[3].wasInterrupted, true)
assert.equal(messages[3].streaming, false)
assert.equal(messages[3].displayAnswer, '')

// 旧服务端没有 QA_STARTED 时，首条增量依然能创建气泡。
delta('e', '旧版回复')
assert.equal(messages[4].displayAnswer, '旧版回复')
receive('AVATAR_STATE', { state: 'listening', reason: 'muted_by_user' })
assert.equal(messages[4].streaming, false)

// 收到服务端语义打断 TTS_STOP 后，立刻停止播放并丢弃同一轮次迟到的旧 TTS_AUDIO。
receive('TTS_STOP', { turnId: 'stopped_turn', reason: 'semantic_command_barge_in' })
receive('TTS_AUDIO', {
  turnId: 'stopped_turn',
  seq: 2,
  text: '迟到的残余音频',
  audioFormat: 'mp3',
  audioBase64: 'UklGRg==',
  durationMs: 1200,
  charStart: 0,
  charEnd: 7,
  isEnd: true,
})
assert.equal(room.isPlayingAudio.value, false)
