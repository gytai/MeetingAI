import assert from 'node:assert/strict'
import {
  buildWecomOauthRedirectUri,
  encodeWav,
  extractWecomToken,
  floatToPcm16,
  groupTranscriptSpeakers,
  isRealSpeakerLabel,
  isTodoOverdue,
  isWecomUserAgent,
  normalizeDispatchReceipt,
  normalizeWecomDeliveryMode,
  normalizeWecomUserList,
  parseSelectedWecomContacts,
  renderSimpleMarkdown,
  resolveWecomRedirect,
} from '../../src/utils/wecomMobile.ts'

assert.equal(normalizeWecomDeliveryMode('APP'), 'app')
assert.equal(normalizeWecomDeliveryMode('both'), 'both')
assert.equal(normalizeWecomDeliveryMode('unknown'), 'webhook')

const users = normalizeWecomUserList({
  data: [
    { bind_id: 1, user_id: 2, wecom_userid: 'zhangsan', wecom_name: '张三', dept_name: '研发部' },
    { wecomUserid: 'lisi', wecomName: '李四', avatarUrl: 'https://a/b.png' },
    { wecom_userid: 'zhangsan', wecom_name: '重复项' },
    { wecom_name: '缺失 userid' },
  ],
})
assert.equal(users.length, 2)
assert.deepEqual(users[0], {
  bindId: 1,
  userId: 2,
  wecomUserid: 'zhangsan',
  wecomName: '张三',
  avatarUrl: '',
  deptName: '研发部',
})
assert.equal(users[1].avatarUrl, 'https://a/b.png')
assert.equal(normalizeWecomUserList([{ wecom_userid: 'a', wecom_name: 'A' }])[0].wecomName, 'A')
assert.deepEqual(normalizeWecomUserList(null), [])

assert.equal(extractWecomToken({ token: 'abc' }), 'abc')
assert.equal(extractWecomToken({ data: { access_token: 'xyz' } }), 'xyz')
assert.equal(extractWecomToken({}), '')

assert.equal(resolveWecomRedirect('/m/todos?x=1'), '/m/todos?x=1')
assert.equal(resolveWecomRedirect('https://evil.example.com'), '/m/home')
assert.equal(resolveWecomRedirect('//evil.example.com'), '/m/home')
assert.equal(resolveWecomRedirect('/m\\evil'), '/m/home')
assert.equal(resolveWecomRedirect('', '/m/book'), '/m/book')
assert.equal(isWecomUserAgent('Mozilla/5.0 wxwork/4.1.20 Mobile'), true)
assert.equal(isWecomUserAgent('Mozilla/5.0 Safari/605.1.15'), false)
assert.equal(
  buildWecomOauthRedirectUri('https://meet.example.com/m/auth?redirect=%2Fm%2Fvoiceprint&code=old&state=wecom_login#wechat_redirect'),
  'https://meet.example.com/m/auth?redirect=%2Fm%2Fvoiceprint'
)

const pcm = new Int16Array([0, 100, -100])
const wav = encodeWav(pcm, 16000)
assert.equal(wav.type, 'audio/wav')
const wavBuffer = await wav.arrayBuffer()
const wavView = new DataView(wavBuffer)
const ascii = (offset, len) =>
  Array.from({ length: len }, (_, i) => String.fromCharCode(wavView.getUint8(offset + i))).join('')
assert.equal(ascii(0, 4), 'RIFF')
assert.equal(ascii(8, 4), 'WAVE')
assert.equal(wavView.getUint16(22, true), 1)
assert.equal(wavView.getUint32(24, true), 16000)
assert.equal(wavView.getUint16(34, true), 16)
assert.equal(wavView.getUint32(40, true), 6)
assert.equal(wavView.getInt16(46, true), 100)

assert.deepEqual(Array.from(floatToPcm16(new Float32Array([0, 1, -1]), 16000, 16000)), [
  0, 32767, -32768,
])

const grouped = groupTranscriptSpeakers([
  { speakerLabel: '张三' },
  { speakerLabel: '说话人 2' },
  { speakerLabel: '张三' },
  { speakerLabel: '' },
])
assert.deepEqual(grouped, [
  { speakerLabel: '张三', count: 2 },
  { speakerLabel: '说话人 2', count: 1 },
])
assert.equal(isRealSpeakerLabel('张三'), true)
assert.equal(isRealSpeakerLabel('说话人 2'), false)
assert.equal(isRealSpeakerLabel('Speaker_1'), false)
assert.equal(isRealSpeakerLabel(''), false)

const fixedNow = new Date(2026, 11, 22, 10, 0, 0)
assert.equal(isTodoOverdue('2026-12-21', '0', fixedNow), true)
assert.equal(isTodoOverdue('2026-12-22', '0', fixedNow), false)
assert.equal(isTodoOverdue('2026-12-21', '2', fixedNow), false)
assert.equal(isTodoOverdue('', '0', fixedNow), false)

const receipt = normalizeDispatchReceipt({
  ok: true,
  deliveryMode: 'app',
  attendeeCount: '3',
  sent_minutes_count: 2,
  sentActionCardCount: 1,
  unassignedActionCount: 4,
  pushStatus: '1',
  message: 'done',
})
assert.equal(receipt.deliveryMode, 'app')
assert.equal(receipt.attendeeCount, 3)
assert.equal(receipt.sentMinutesCount, 2)
assert.equal(receipt.sentActionCardCount, 1)
assert.equal(receipt.unassignedActionCount, 4)
assert.equal(receipt.ok, true)

const rendered = renderSimpleMarkdown('# 标题\n\n- **重点** <script>alert(1)</script>\n- 第二项')
assert.ok(rendered.includes('<h3>标题</h3>'))
assert.ok(rendered.includes('<strong>重点</strong>'))
assert.ok(rendered.includes('&lt;script&gt;'))
assert.ok(!rendered.includes('<script>'))
assert.ok(rendered.includes('<ul><li>'))

const contacts = parseSelectedWecomContacts({
  err_msg: 'selectEnterpriseContact:ok',
  result: {
    userList: [
      { userid: 'zhangsan', name: '张三', avatar: 'https://a/1.png' },
      { userid: 'zhangsan', name: '重复' },
      { userId: 'lisi', userName: '李四' },
    ],
  },
})
assert.deepEqual(contacts, [
  { wecomUserid: 'zhangsan', name: '张三', avatar: 'https://a/1.png' },
  { wecomUserid: 'lisi', name: '李四', avatar: '' },
])
