import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { VitePWA } from 'vite-plugin-pwa'
import { fileURLToPath, URL } from 'node:url'

export default defineConfig({
  plugins: [
    vue(),
    // ============================================================
    // PWA 基础壳子（方案 A）：
    //   - manifest + Service Worker
    //   - API 永远走网络（登录态/SSE 都不能被缓存）
    //   - 静态资源（图片/字体/JS/CSS）走 stale-while-revalidate
    //   - registerType: 'autoUpdate' 让新版本自动接管
    // ============================================================
    VitePWA({
      registerType: 'autoUpdate',
      // 复制到 dist 根目录的静态资源（manifest icon 之外的部分）
      includeAssets: ['favicon.svg', 'logo.png', 'wall.png'],
      injectRegister: false, // 由 main.ts 主动注册，方便监听更新事件
      manifest: {
        name: 'FRESUME · 让简历自己开口说话',
        short_name: 'FRESUME',
        description: 'AI 驱动的简历生成、岗位匹配与面试指南',
        // 与 globals.css 里的 --accent / --bg 对齐，保证首屏与桌面图标色调统一
        theme_color: '#E64A1F',
        background_color: '#F2EDE3',
        display: 'standalone',
        orientation: 'portrait',
        start_url: '/',
        scope: '/',
        lang: 'zh-CN',
        icons: [
          {
            src: 'logo.png',
            sizes: '192x192',
            type: 'image/png',
          },
          {
            src: 'logo.png',
            sizes: '512x512',
            type: 'image/png',
            purpose: 'any maskable',
          },
        ],
      },
      workbox: {
        // SPA 路由回退：所有未匹配路径返回 index.html
        navigateFallback: '/index.html',
        // 关闭 precaching 所有 JS（避免 vue-router hash 路由/动态 chunk 被误吞）
        globPatterns: ['**/*.{js,css,html,svg,png,woff2}'],
        runtimeCaching: [
          // ① 业务 API / SSE 流：永走网络，绝不缓存（登录态、token、对话历史都不能命中缓存）
          {
            urlPattern: ({ url }) =>
              url.pathname.startsWith('/api/') ||
              url.pathname.startsWith('/admin/'),
            handler: 'NetworkOnly',
            method: 'GET',
          },
          // ② 静态资源：stale-while-revalidate（秒开 + 后台更新）
          {
            urlPattern: ({ request }) =>
              ['style', 'script', 'font', 'image'].includes(request.destination),
            handler: 'StaleWhileRevalidate',
            options: {
              cacheName: 'fresume-assets-v1',
              expiration: { maxEntries: 200, maxAgeSeconds: 60 * 60 * 24 * 30 },
            },
          },
          // ③ 外部 Google Fonts：缓存 30 天，离线时仍可阅读
          {
            urlPattern: ({ url }) =>
              url.origin === 'https://fonts.googleapis.com' ||
              url.origin === 'https://fonts.gstatic.com',
            handler: 'CacheFirst',
            options: {
              cacheName: 'fresume-google-fonts',
              expiration: { maxEntries: 30, maxAgeSeconds: 60 * 60 * 24 * 30 },
            },
          },
        ],
      },
      devOptions: {
        // 开发服也启用 SW，便于本地验证 manifest/缓存行为
        enabled: true,
        type: 'module',
      },
    }),
  ],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  build: {
    // 锁定 esbuild 降级目标，避免生成依赖 ES2025/ES2026 新提案
    // （如 Map.prototype.getOrInsertComputed、WeakMap upsert 协议族）
    // 的代码片段。当用户浏览器版本低于 V8 12.x / JSC Sep 2025 时，
    // 这些 API 不存在，会抛出 "x.getOrInsertComputed is not a function"。
    // esbuild 的 target 不接受 browserslist（> 1%）和带 "versions"
    // 的查询，只能是 'es2020' / 'es2017' 这种具体语法版本号字符串，
    // 所以这里直接用 'es2020'：等价于主流浏览器最近两个版本覆盖的
    // 语法集合，esbuild 不会再插入任何依赖 upsert 提案的垫片。
    target: 'es2020',
    // 拆分 chunk 以便排查（canvas 这个页面渲染慢时方便定位是哪个
    // vendor 包引入了问题库）。
    rollupOptions: {
      output: {
        manualChunks: {
          pdfjs: ['pdfjs-dist'],
          oss: ['ali-oss'],
        },
      },
    },
  },
  server: {
    port: 5173,
    host: true,
    proxy: {
      '/api': {
        target: 'http://localhost:8000',
        changeOrigin: true,
      },
    },
  },
})
