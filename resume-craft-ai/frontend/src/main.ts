import { createApp } from 'vue'
import { createPinia } from 'pinia'
import axios from 'axios'
import App from './App.vue'
import router from './router'
import { useAuthStore } from './stores/auth'
import { getCustomLLMHeaders } from './stores/llmConfig'
import { useTrialQuotaStore } from './stores/trialQuota'
import './styles/globals.css'

// ============================================================
// PWA 注册（vite-plugin-pwa 生成的 virtual module）
//   - registerType: 'autoUpdate' 让新版本 SW 自动接管
//   - onNeedRefresh: 收到新 SW 时可弹 Toast 让用户刷新（此处先打 warn）
//   - onOfflineReady: 离线可用了也提示一下
// 这里不强制刷新，避免打断正在进行的简历匹配 / SSE 流式对话。
// ============================================================
import { registerSW } from 'virtual:pwa-register'
const updateSW = registerSW({
  immediate: true,
  onNeedRefresh() {
    // 后台静默准备新版；如需给用户提示，把这里换成 useToastStore().show(...)
    console.info('[pwa] new version ready, will activate on next reload')
  },
  onOfflineReady() {
    console.info('[pwa] offline ready')
  },
  onRegisterError(err: unknown) {
    // SW 注册失败不应阻断 SPA；这里只记录
    console.warn('[pwa] sw register failed:', err)
  },
})
// 暴露到 window，方便运维在控制台手动触发更新：
//   window.__fresumeUpdateSW(true)
;(window as unknown as { __fresumeUpdateSW?: (reload?: boolean) => Promise<void> }).__fresumeUpdateSW =
  updateSW

const app = createApp(App)
app.use(createPinia())

// Global 401 interceptor. Registered once at app boot, AFTER `app.use(pinia)`
// so the store is available, but BEFORE `app.mount` so it covers the very
// first user-initiated request.
//
// When the backend returns 401, the token is invalid/expired. We clear local
// auth state and bounce the user to /login, preserving the page they were
// trying to reach via the `redirect` query param (the router guard already
// honours this — see router/index.ts).
//
// We `useAuthStore()` only inside the interceptor callback (not at module
// load) so we never call it before pinia is installed.

function isSameOriginRequest(url?: string): boolean {
  if (!url) return true
  if (url.startsWith('/') && !url.startsWith('//')) return true
  try {
    return new URL(url, window.location.origin).origin === window.location.origin
  } catch {
    return false
  }
}

// 所有 GET 请求默认开启 429 限流自动重试（见下方 response 拦截器）。
// 用独立字段 __fresumeRetry 标记，POST/SSE 等非幂等请求不参与。
axios.interceptors.request.use((config) => {
  // 仅首次初始化；重试时（config 上已有 __fresumeRetry）不要清零，
  // 否则指数退避计数会被重置、陷入无限重试。
  if (config.method === 'get' && config['__fresumeRetry'] === undefined) {
    config['__fresumeRetry'] = 0
  }
  // 仅向同源/后端 API 注入自定义 AI 模型请求头，防止密钥外泄到第三方地址
  if (isSameOriginRequest(config.url)) {
    const llmHeaders = getCustomLLMHeaders()
    for (const key of ['X-LLM-Base-URL', 'X-LLM-API-Key', 'X-LLM-Model', 'X-LLM-Full-URL']) {
      if (llmHeaders[key]) {
        config.headers.set(key, llmHeaders[key])
      } else {
        config.headers.delete(key)
      }
    }
  }
  return config
})

axios.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status
    // ============================================================
    // 体验模式额度超限（HTTP 403 + code=trial_quota_exceeded/trial_modify_blocked）
    // → 全局弹出 TrialQuotaModal，引导用户前往订阅。
    // 后端统一异常处理器返回 {code, message}，与配额统计完全解耦：
    //   TrialQuotaExceededError → {code: 'trial_quota_exceeded', message}
    //   matching_modify 的 SSE error 事件由 streamSSE onError 单独处理
    // ============================================================
    if (status === 403) {
      const data = error?.response?.data
      const code = data?.code
      const message = data?.message || ''
      if (
        code === 'trial_quota_exceeded' ||
        code === 'trial_modify_blocked'
      ) {
        try {
          useTrialQuotaStore().trigger(code, message)
        } catch {
          // 兜底：Store 不可用时不阻断正常错误传播
        }
      }
    }
    if (status === 401) {
      const auth = useAuthStore()
      auth.clearAuth()
      localStorage.removeItem('admin_token')

      const currentRoute = router.currentRoute.value
      if (currentRoute.path.startsWith('/admin/') || currentRoute.path === '/admin') {
        if (currentRoute.path !== '/admin/login') {
          router.push({
            path: '/admin/login',
            query: { redirect: currentRoute.fullPath },
          })
        }
      } else {
        if (currentRoute.path !== '/login') {
          router.push({
            path: '/login',
            query: { redirect: currentRoute.fullPath },
          })
        }
      }
    }

    // ============================================================
    // 429 限流：对幂等的 GET 请求做指数退避自动重试。
    //   快速切换匹配时前端会并发大量 GET（历史消息、版本预览、最新网申包），
    //   命中限流后若不做任何处理，左侧预览与右侧信息会全部加载不出来。
    //   这里仅在 GET 且配置了自定义重试元数据时重试；POST/SSE 等非幂等
    //   请求不自动重试（避免重复写入 / 重复触发生成）。
    //   每次请求通过 config 附带 retry 计数，重试间隔 500ms → 1s → 2s。
    // ============================================================
    if (
      status === 429 &&
      error?.config?.method === 'get' &&
      error?.config?.['__fresumeRetry'] !== undefined
    ) {
      const cfg = error.config
      const attempt = cfg['__fresumeRetry'] as number
      const MAX_RETRY = 3
      if (attempt < MAX_RETRY) {
        const delay = 500 * Math.pow(2, attempt)
        return new Promise((resolve) => {
          setTimeout(() => {
            cfg['__fresumeRetry'] = attempt + 1
            resolve(axios.request(cfg))
          }, delay)
        })
      }
    }

    return Promise.reject(error)
  },
)

app.use(router)
app.mount('#app')

// ============================================================
// 全局错误兜底。
//
// 已知风险：某些用户浏览器（特别是电脑微信的 CEF 80-86、移动 X5
// 旧内核、Safari 13 之前的 iOS）的下游库可能抛出 ES2021/2022/2026
// 缺失 API 错误（典型：a.toHex / x.getOrInsertComputed / x.at /
// Object.hasOwn）。index.html 已经在脚本最早期注入了降级实现，但
// 万一还有别的同族方法漏出来导致 canvas 整个挂掉，把它们兜成
// console.warn 而不是阻断整个 SPA 渲染 —— 至少让用户能继续操作
// 其它页面。
//
// 模式匹配比"字面"更宽，覆盖各种找不到方法的同族报错（避免漏
// 掉 toHsl / toName / setOrDelete 等同类错误）。
// ============================================================
const KNOWN_COMPAT_PATTERNS: RegExp[] = [
  // ES2026 upsert 提案
  /getOrInsertComputed is not a function/i,
  /getOrInsert is not a function/i,
  /getOrInsertAndCompare is not a function/i,
  /setOrDelete is not a function/i,
  // 颜色处理（tinycolor / culori / colord / 字符串颜色工具）
  /\.toHex is not a function/i,
  /\.toRgb is not a function/i,
  /\.toHsl is not a function/i,
  /\.toName is not a function/i,
  /\.toHexString is not a function/i,
  /\.toRgbString is not a function/i,
  /\.toHslString is not a function/i,
  // ES2022 新方法
  /Object\.hasOwn is not a function/i,
  /\.at is not a function/i,
  /replaceAll is not a function/i,
  // ES2021 新方法
  /allSettled is not a function/i,
  /structuredClone is not a function/i,
  /randomUUID is not a function/i,
  // 通用兜底：a.toXxx is not a function / x.getOrYyy is not a function
  /\.[a-zA-Z]+(?:Or[A-Z][a-zA-Z]+)? is not a function/i,
]
function isKnownCompatError(message: unknown): boolean {
  if (typeof message !== 'string') return false
  return KNOWN_COMPAT_PATTERNS.some((re) => re.test(message))
}
window.addEventListener('error', (e) => {
  if (isKnownCompatError(e?.message)) {
    // 兼容性问题，不阻断主流程；改成 warn 防止控制台噪声掩盖真错。
    console.warn('[fresume] suppressed compat error:', e?.message)
    e.preventDefault?.()
  }
})
window.addEventListener('unhandledrejection', (e) => {
  const reason = e?.reason
  const msg =
    (reason && (reason.message || String(reason))) ||
    ''
  if (isKnownCompatError(msg)) {
    console.warn('[fresume] suppressed compat rejection:', msg)
    e.preventDefault?.()
  }
})

// ============================================================
// Global reveal-on-scroll observer.
// Any element marked with the `.reveal` class (declared in
// styles/globals.css) starts at opacity:0 and translateY(24px).
// As soon as it enters the viewport we add `.in` to flip it
// to its visible state. Without this, .reveal elements on
// pages other than HomePage would stay invisible.
// ============================================================
function startRevealObserver() {
  const observed = new WeakSet<HTMLElement>()

  const io = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add('in')
          io.unobserve(entry.target)
        }
      })
    },
    { threshold: 0.08, rootMargin: '0px 0px -40px 0px' },
  )

  function observeAll() {
    document.querySelectorAll<HTMLElement>('.reveal:not(.in)').forEach((el) => {
      if (!observed.has(el)) {
        observed.add(el)
        io.observe(el)
      }
    })
  }

  // Observe whatever is in the DOM right now.
  observeAll()

  // Also observe elements that are added later (route changes,
  // dynamic content, etc.) via a MutationObserver.
  const mo = new MutationObserver(observeAll)
  mo.observe(document.body, { childList: true, subtree: true })
}

// Wait for the app to be mounted before installing the observer,
// otherwise the document body may not yet contain the routed views.
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', startRevealObserver)
} else {
  startRevealObserver()
}
