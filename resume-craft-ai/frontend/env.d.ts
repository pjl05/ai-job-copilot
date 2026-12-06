/// <reference types="vite/client" />

declare module '*.vue' {
  import type { DefineComponent } from 'vue'
  const component: DefineComponent<{}, {}, any>
  export default component
}

// 扩展 axios 请求配置类型：声明全局 429 限流自动重试的私有元数据字段，
// 供 main.ts 的 request/response 拦截器读写 __fresumeRetry（指数退避计数）。
import 'axios'
declare module 'axios' {
  export interface InternalAxiosRequestConfig {
    __fresumeRetry?: number
  }
}

// vite-plugin-pwa 提供的 virtual module 类型声明
declare module 'virtual:pwa-register' {
  export interface RegisterSWOptions {
    immediate?: boolean
    onNeedRefresh?: () => void
    onOfflineReady?: () => void
    onRegisterError?: (error: unknown) => void
    onRegisteredSW?: (
      swScriptUrl: string,
      registration: ServiceWorkerRegistration | undefined,
    ) => void
  }
  export function registerSW(options?: RegisterSWOptions): (reloadPage?: boolean) => Promise<void>
}
