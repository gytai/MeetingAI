import { describe, expect, it } from 'vitest'

import { buildApiUrl, credentialKey, normalizeApiPrefix, normalizeServer, ServerUrlError } from '../src/shared/serverUrl'

describe('normalizeServer', () => {
  it('保留内网 http://IP:端口 并去掉末尾斜杠', () => {
    expect(normalizeServer('http://192.168.1.20:8000/')).toEqual({
      baseUrl: 'http://192.168.1.20:8000',
      apiPrefix: '',
    })
  })

  it('支持 https 与子路径部署', () => {
    expect(normalizeServer('https://meeting.example.com/openmeeting/')).toEqual({
      baseUrl: 'https://meeting.example.com/openmeeting',
      apiPrefix: '',
    })
  })

  it('拒绝空地址，不提供任何默认地址', () => {
    expect(() => normalizeServer('   ')).toThrow(ServerUrlError)
    expect(() => normalizeServer('')).toThrow('请输入服务器地址')
  })

  it('拒绝非 http/https 协议与带查询参数的地址', () => {
    expect(() => normalizeServer('ftp://192.168.1.20')).toThrow('只支持 http:// 或 https://')
    expect(() => normalizeServer('http://192.168.1.20:8000?a=1')).toThrow('不能带查询参数')
  })

  it('拒绝无法解析的地址', () => {
    expect(() => normalizeServer('192.168.1.20:8000')).toThrow('格式不正确')
  })
})

describe('normalizeApiPrefix', () => {
  it('空值与根路径归一为空串', () => {
    expect(normalizeApiPrefix('')).toBe('')
    expect(normalizeApiPrefix('/')).toBe('')
  })

  it('补前导斜杠并去掉末尾斜杠', () => {
    expect(normalizeApiPrefix('prod-api/')).toBe('/prod-api')
    expect(normalizeApiPrefix('/dev-api/')).toBe('/dev-api')
  })
})

describe('buildApiUrl', () => {
  it('拼接服务器地址、接口前缀与相对路径', () => {
    const server = normalizeServer('http://192.168.1.20:8000', '/prod-api')
    expect(buildApiUrl(server, '/meeting/list')).toBe('http://192.168.1.20:8000/prod-api/meeting/list')
    expect(buildApiUrl(server, 'login')).toBe('http://192.168.1.20:8000/prod-api/login')
  })
})

describe('credentialKey', () => {
  it('按服务器地址+前缀+账号隔离', () => {
    const a = normalizeServer('http://192.168.1.20:8000')
    const b = normalizeServer('http://192.168.1.21:8000', '/prod-api')
    expect(credentialKey(a, 'alice')).toBe('http://192.168.1.20:8000::alice')
    expect(credentialKey(b, 'alice')).toBe('http://192.168.1.21:8000/prod-api::alice')
    expect(credentialKey(a, 'alice')).not.toBe(credentialKey(a, 'bob'))
  })
})
