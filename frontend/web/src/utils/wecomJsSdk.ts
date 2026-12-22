import { getWecomJssdkConfig } from '@/api/meeting/wecom'
import {
  parseSelectedWecomContacts,
  type SelectedWecomContact,
} from '@/utils/wecomMobile'

type SdkCallback = (result: unknown) => void

interface WecomSdkGlobal {
  register?: (config: Record<string, unknown>) => void
  config?: (config: Record<string, unknown>) => void
  ready?: (callback: () => void) => void
  error?: (callback: (err: unknown) => void) => void
  invoke?: (api: string, params: Record<string, unknown>, callback: SdkCallback) => void
  selectEnterpriseContact?: (params: Record<string, unknown>, callback: SdkCallback) => void
}

interface WecomWindow extends Window {
  ww?: WecomSdkGlobal
  wx?: WecomSdkGlobal
}

const WECOM_SDK_URL = 'https://wwcdn.weixin.qq.com/node/wework/wwopen/js/wecom-jssdk-1.0.0.js'
const SDK_SCRIPT_FLAG = 'data-wecom-jssdk'
const SDK_READY_TIMEOUT_MS = 6000

function getWecomWindow(): WecomWindow | null {
  if (typeof window === 'undefined') return null
  return window as WecomWindow
}

function describeError(err: unknown, fallback: string): string {
  if (typeof err === 'string' && err.trim()) return err
  if (err && typeof err === 'object') {
    const record = err as Record<string, unknown>
    const candidate = record.err_msg ?? record.errMsg ?? record.message
    if (typeof candidate === 'string' && candidate.trim()) return candidate
  }
  return fallback
}

function ensureSdkLoaded(): Promise<void> {
  const win = getWecomWindow()
  if (!win) return Promise.reject(new Error('当前环境不支持浏览器 JS-SDK'))
  if (win.ww || win.wx) return Promise.resolve()
  const existing = document.querySelector<HTMLScriptElement>(`script[${SDK_SCRIPT_FLAG}="1"]`)
  if (existing) {
    return new Promise<void>((resolve, reject) => {
      const timer = window.setTimeout(
        () => reject(new Error('企微 JS-SDK 加载超时，请检查网络')),
        SDK_READY_TIMEOUT_MS
      )
      existing.addEventListener(
        'load',
        () => {
          window.clearTimeout(timer)
          resolve()
        },
        { once: true }
      )
      existing.addEventListener(
        'error',
        () => {
          window.clearTimeout(timer)
          reject(new Error('企微 JS-SDK 加载失败，请检查网络'))
        },
        { once: true }
      )
    })
  }
  return new Promise<void>((resolve, reject) => {
    const script = document.createElement('script')
    script.src = WECOM_SDK_URL
    script.async = true
    script.setAttribute(SDK_SCRIPT_FLAG, '1')
    const timer = window.setTimeout(
      () => reject(new Error('企微 JS-SDK 加载超时，请检查网络')),
      SDK_READY_TIMEOUT_MS
    )
    script.onload = () => {
      window.clearTimeout(timer)
      resolve()
    }
    script.onerror = () => {
      window.clearTimeout(timer)
      reject(new Error('企微 JS-SDK 加载失败，请检查网络或页面域名配置'))
    }
    document.head.appendChild(script)
  })
}

function waitSdkReady(sdk: WecomSdkGlobal, configure: () => void): Promise<void> {
  return new Promise<void>((resolve, reject) => {
    let settled = false
    const timer = window.setTimeout(() => {
      if (settled) return
      settled = true
      reject(new Error('企微 JS-SDK 初始化超时，请确认当前页面域名已配置为企业可信域名'))
    }, SDK_READY_TIMEOUT_MS)
    const finish = (err?: unknown) => {
      if (settled) return
      settled = true
      window.clearTimeout(timer)
      if (err === undefined) resolve()
      else reject(new Error(describeError(err, '企微 JS-SDK 初始化失败')))
    }
    if (typeof sdk.ready === 'function') {
      sdk.ready(() => finish())
    } else {
      finish()
    }
    if (typeof sdk.error === 'function') {
      sdk.error((err) => finish(err))
    }
    try {
      configure()
    } catch (err) {
      finish(err)
    }
  })
}

async function invokeSelectEnterpriseContact(
  sdk: WecomSdkGlobal
): Promise<SelectedWecomContact[]> {
  const params = {
    fromDepartmentId: 0,
    mode: 'multi',
    selectedUserIds: [] as string[],
  }
  const raw = await new Promise<unknown>((resolve, reject) => {
    const callback: SdkCallback = (result) => {
      if (result && typeof result === 'object') {
        const record = result as Record<string, unknown>
        const errMsg = String(record.err_msg ?? record.errMsg ?? '').trim()
        if (errMsg && !/^selectEnterpriseContact:ok$/i.test(errMsg) && !errMsg.endsWith(':ok')) {
          reject(new Error(errMsg))
          return
        }
      }
      resolve(result)
    }
    try {
      if (typeof sdk.selectEnterpriseContact === 'function') {
        sdk.selectEnterpriseContact(params, callback)
      } else if (typeof sdk.invoke === 'function') {
        sdk.invoke('selectEnterpriseContact', params, callback)
      } else {
        reject(new Error('当前企微 JS-SDK 版本不支持 selectEnterpriseContact'))
      }
    } catch (err) {
      reject(new Error(describeError(err, '调用企微选人组件失败')))
    }
  })
  return parseSelectedWecomContacts(raw)
}

/**
 * 探测并调用企微 JS-SDK 选人组件 `selectEnterpriseContact`。
 * 非企微环境或未配置可信域名时抛出可读错误，由页面降级到勾选/手工录入。
 */
export async function pickWecomEnterpriseContacts(
  currentUrl?: string
): Promise<SelectedWecomContact[]> {
  const win = getWecomWindow()
  if (!win) throw new Error('当前环境不支持企微选人组件')
  const pageUrl = currentUrl || window.location.href.split('#')[0]
  await ensureSdkLoaded()
  const res = await getWecomJssdkConfig(pageUrl)
  const sig = res.data
  if (!sig || !sig.signature || !sig.corpId) {
    throw new Error('未获取到有效的企微 JSSDK 签名')
  }
  const sdk = win.ww ?? win.wx
  if (!sdk) throw new Error('当前环境未注入企微 JS-SDK')

  const baseConfig = {
    corpId: sig.corpId,
    agentId: sig.agentId,
    appId: sig.corpId,
    timestamp: String(sig.timestamp),
    nonceStr: sig.nonceStr,
    signature: sig.signature,
    jsApiList: ['selectEnterpriseContact'],
  }

  if (win.ww && typeof win.ww.register === 'function') {
    await waitSdkReady(win.ww, () => {
      win.ww?.register?.(baseConfig)
    })
  } else if (typeof sdk.config === 'function') {
    await waitSdkReady(sdk, () => {
      sdk.config?.({ ...baseConfig, beta: true, debug: false })
    })
  } else {
    throw new Error('当前企微 JS-SDK 缺少注册接口，无法调起选人组件')
  }

  const invokeSdk = win.ww ?? win.wx ?? sdk
  return invokeSelectEnterpriseContact(invokeSdk)
}
