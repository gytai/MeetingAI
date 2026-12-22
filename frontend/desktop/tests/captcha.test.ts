import { describe, expect, it } from 'vitest'

import { fetchCaptcha, parseCaptcha, resolveCaptchaServer } from '../src/main/captcha'
import { normalizeServer } from '../src/shared/serverUrl'

describe('resolveCaptchaServer', () => {
  it('未登录时用渲染进程传入的地址', () => {
    const server = resolveCaptchaServer({ address: 'http://192.168.1.20:8000', prefix: '/prod-api' }, null)
    expect(server.baseUrl).toBe('http://192.168.1.20:8000')
    expect(server.apiPrefix).toBe('/prod-api')
  })

  it('未传地址时回退到已保存配置', () => {
    const server = resolveCaptchaServer({}, { baseUrl: 'http://10.0.0.2:8000', apiPrefix: '' })
    expect(server.baseUrl).toBe('http://10.0.0.2:8000')
  })

  it('既无地址也无配置时报错', () => {
    expect(() => resolveCaptchaServer({}, null)).toThrow('请先填写服务器地址')
  })
})

describe('parseCaptcha', () => {
  it('解析驼峰封装', () => {
    const payload = parseCaptcha({
      code: 200,
      data: { captchaEnabled: true, registerEnabled: false, img: 'base64img', uuid: 'uuid-1' },
    })
    expect(payload).toEqual({ captchaEnabled: true, registerEnabled: false, img: 'base64img', uuid: 'uuid-1' })
  })

  it('兼容 snake_case', () => {
    const payload = parseCaptcha({ data: { captcha_enabled: true, img: 'i', uuid: 'u' } })
    expect(payload?.captchaEnabled).toBe(true)
  })

  it('缺少 img/uuid 时返回 null', () => {
    expect(parseCaptcha({ data: { captchaEnabled: true } })).toBeNull()
    expect(parseCaptcha('html')).toBeNull()
  })
})

describe('fetchCaptcha', () => {
  it('未登录也能取到验证码', async () => {
    const server = normalizeServer('http://192.168.1.20:8000')
    const payload = await fetchCaptcha(server, async () => ({
      status: 200,
      body: { code: 200, data: { captchaEnabled: true, img: 'img', uuid: 'uuid-1' } },
    }))
    expect(payload?.captchaEnabled).toBe(true)
    expect(payload?.uuid).toBe('uuid-1')
  })

  it('非 2xx 或异常时返回 null', async () => {
    const server = normalizeServer('http://192.168.1.20:8000')
    expect(await fetchCaptcha(server, async () => ({ status: 500, body: {} }))).toBeNull()
    expect(
      await fetchCaptcha(server, async () => {
        throw new Error('network')
      }),
    ).toBeNull()
  })
})
