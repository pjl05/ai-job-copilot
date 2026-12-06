// vite-plugin-pwa 提供的 virtual module 类型声明
// 单独放在 src/ 下以保证被 tsconfig.app.json 的 `src/**/*` 命中
// （根 env.d.ts 在 vue-tsc -b 子项目模式下不会被 ambient 合并）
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
  export function registerSW(
    options?: RegisterSWOptions,
  ): (reloadPage?: boolean) => Promise<void>
}
