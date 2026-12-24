import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

// 会议列表“创建人”列回归：两行同时展示姓名与账号、长文本省略且可查看完整内容，
// 且 MeetingItem 类型携带只读 creatorName 字段。
const viewSource = readFileSync(new URL('../../src/views/meeting/index.vue', import.meta.url), 'utf8')
const apiSource = readFileSync(new URL('../../src/api/meeting/index.ts', import.meta.url), 'utf8')

// 列表在会议主题附近新增紧凑“创建人”列
assert.ok(viewSource.includes('label="创建人"'), '会议列表应包含创建人列')
assert.ok(
  viewSource.indexOf('label="会议主题"') < viewSource.indexOf('label="创建人"'),
  '创建人列应位于会议主题列之后'
)

// 两行同时可见姓名和账号，明确区分
assert.ok(viewSource.includes('class="creator-cell"'), '创建人列应为双行单元格')
assert.ok(viewSource.includes('class="creator-name"'), '创建人列应展示姓名行')
assert.ok(viewSource.includes('class="creator-account"'), '创建人列应展示账号行')
assert.ok(viewSource.includes('row.creatorName'), '姓名行应绑定 creatorName')
assert.ok(viewSource.includes('row.createBy'), '账号行应绑定 createBy 原账号')
assert.ok(viewSource.includes("row.creatorName || '—'"), '姓名缺失时应回退为 —')

// 长文本省略且可查看完整内容（沿用现有省略风格 + title 悬浮查看）
assert.match(viewSource, /\.creator-name\s*\{[^}]*text-overflow:\s*ellipsis/s)
assert.match(viewSource, /\.creator-account\s*\{[^}]*text-overflow:\s*ellipsis/s)
assert.ok(viewSource.includes(':title="row.creatorName'), '姓名行应可通过 title 查看完整内容')
assert.ok(viewSource.includes(':title="row.createBy"'), '账号行应可通过 title 查看完整内容')

// MeetingItem 类型新增只读 creatorName，且保留 createBy 原账号
const meetingItemBlock = apiSource.slice(
  apiSource.indexOf('export interface MeetingItem'),
  apiSource.indexOf('export type MeetingScope')
)
assert.ok(meetingItemBlock.includes('creatorName?: string | null'), 'MeetingItem 应包含 creatorName 字段')
assert.ok(meetingItemBlock.includes('createBy?: string | null'), 'MeetingItem 应保留 createBy 字段')

// 手机端会议列表同样同时展示创建人姓名与账号，姓名缺失回退 —
const mobileHomeSource = readFileSync(
  new URL('../../src/views/meeting/mobile/home/index.vue', import.meta.url),
  'utf8'
)
assert.ok(mobileHomeSource.includes('class="meeting-item-creator"'), '手机端列表应包含创建人行')
assert.ok(mobileHomeSource.includes('class="creator-name"'), '手机端应展示姓名')
assert.ok(mobileHomeSource.includes('class="creator-account"'), '手机端应展示账号')
assert.ok(mobileHomeSource.includes("item.creatorName || '—'"), '手机端姓名缺失时应回退为 —')
assert.ok(mobileHomeSource.includes('item.createBy'), '手机端账号应绑定 createBy 原账号')