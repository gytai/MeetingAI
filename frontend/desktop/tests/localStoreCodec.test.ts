import { describe, expect, it } from 'vitest'

import { decodeStore, encodeStore, isDegradedStore, type SecureCodec } from '../src/main/localStoreCodec'

const secureCodec: SecureCodec = {
  available: true,
  encrypt: (plain) => Buffer.from(`enc:${plain}`, 'utf-8').toString('base64'),
  decrypt: (cipher) => Buffer.from(cipher, 'base64').toString('utf-8').replace(/^enc:/, ''),
}

const plainCodec: SecureCodec = {
  available: false,
  encrypt: (plain) => plain,
  decrypt: (cipher) => cipher,
}

describe('encodeStore / decodeStore', () => {
  it('系统凭据库可用时磁盘不落明文', () => {
    const text = encodeStore({ meetings: [{ title: '周会' }] }, secureCodec)
    expect(text).not.toContain('周会')
    expect(JSON.parse(text).encrypted).toBe(true)
    expect(decodeStore(text, secureCodec)).toEqual({ meetings: [{ title: '周会' }] })
  })

  it('凭据库不可用时降级为明文并标记 degraded', () => {
    const text = encodeStore({ meetings: [] }, plainCodec)
    expect(JSON.parse(text).degraded).toBe(true)
    expect(isDegradedStore(text)).toBe(true)
    expect(decodeStore(text, plainCodec)).toEqual({ meetings: [] })
  })

  it('密文损坏或密钥不可用时返回 null，不静默返回错误数据', () => {
    const text = encodeStore({ meetings: [] }, secureCodec)
    expect(decodeStore(text, plainCodec)).toBeNull()
    expect(decodeStore('not-json', secureCodec)).toBeNull()
  })

  it('兼容历史明文 JSON', () => {
    expect(decodeStore(JSON.stringify({ meetings: [], recordings: [] }), secureCodec)).toEqual({
      meetings: [],
      recordings: [],
    })
  })
})
