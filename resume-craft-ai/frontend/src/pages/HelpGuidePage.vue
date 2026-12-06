<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import MarkdownIt from 'markdown-it'
import Fuse, { type FuseResultMatch } from 'fuse.js'
// 静态导入手册 markdown。Vite 会把它作为 raw string 打包。
import manualSource from '../assets/docs/manual.md?raw'

const md = new MarkdownIt({
  html: false,
  linkify: true,
  typographer: true,
  breaks: false,
})

// 把 ./images/xxx.png 重写为带 hash 的 vite asset url，确保打包后路径正确。
function resolveImageUrls(src: string): string {
  return src.replace(
    /!\[([^\]]*)\]\(\.\/images\/([^)]+)\)/g,
    (_match, alt: string, filename: string) => {
      const url = new URL(`../assets/docs/images/${filename}`, import.meta.url).href
      return `![${alt}](${url})`
    },
  )
}

// 移除 manual.md 顶部的"## 目录"块，避免与左侧导航重复展示。
function stripInDocToc(src: string): string {
  return src.replace(/^## 目录[\s\S]*?(?=^## )/m, '')
}

const resolvedSource = computed(() => stripInDocToc(resolveImageUrls(manualSource)))

// slug：保留中文（浏览器原生支持中文 fragment），只把空白转 -
function slugify(text: string): string {
  return text
    .trim()
    .replace(/[\s\u3000]+/g, '-')
    .replace(/[`*_~()[\]<>]/g, '')
}

interface NavItem {
  level: 2 | 3
  text: string
  anchor: string
}

// 通过 markdown-it 的 core 钩子在 heading_open token 上注入 id。
// 规则永久生效：每次 md.render() 都会走一遍，所以正文里的 <h2 id="...">
// 一定会有 id。侧边栏的 navItems 也从同一份 source 解析，保证一致。
function makeInjectHeadingIdRule(nav: NavItem[]) {
  return (state: import('markdown-it/lib/rules_core/state_core.mjs').default) => {
    // nav 是引用类型，渲染过程中 nav 也会被填。
    // 同一份 source 多次 render 时，nav 会被追加重复项，所以先清空。
    nav.length = 0
    for (let i = 0; i < state.tokens.length; i++) {
      const token = state.tokens[i]
      if (token.type !== 'heading_open') continue
      const level = parseInt(token.tag.slice(1), 10)
      if (level !== 2 && level !== 3) continue
      const inline = state.tokens[i + 1]
      const text = (inline?.content ?? '').trim()
      if (!text) continue
      const anchor = slugify(text)
      token.attrSet('id', anchor)
      nav.push({ level: level as 2 | 3, text, anchor })
    }
  }
}

// 用一个 shared array 作为锚点：collectHeadings 和 finalHtml 共用同一份数据，
// 保证 navItems 与渲染出的 <h2 id> 完全一致。
const navItems: NavItem[] = []
md.core.ruler.push('inject_heading_id', makeInjectHeadingIdRule(navItems))

// 触发一次 render 把 navItems 填好。finalHtml 的 computed 也会再走一次，
// 但因为钩子里的 nav.length = 0，最终结果一致。
md.render(resolvedSource.value)

const finalHtml = computed(() => md.render(resolvedSource.value))

// ============================================================
// 搜索：按"章节"为粒度建立索引
// ============================================================
// 索引项结构：
//   { chapter: H2 标题, subTitle: 当前 H3 标题（可能为空）, preview: 该章节正文预览, anchor }
// 切分规则：以 H2 为分章；H3 覆盖当前 H2 的 subTitle；正文段落累加到 preview。
interface SectionIndex {
  chapter: string
  chapterAnchor: string
  subTitle: string
  subAnchor: string | null
  preview: string
}

function stripMd(s: string): string {
  return s
    .replace(/!\[.*?\]\(.*?\)/g, '')
    .replace(/\[(.*?)\]\(.*?\)/g, '$1')
    .replace(/[`*_~>]/g, '')
    .replace(/\n+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

function buildSectionIndex(src: string): SectionIndex[] {
  const lines = src.split('\n')
  const sections: SectionIndex[] = []
  let current: SectionIndex | null = null

  const flush = () => {
    if (current && (current.chapter || current.preview)) {
      // chapter 不能为空
      if (!current.chapter) return
      current.preview = current.preview.trim()
      sections.push(current)
    }
  }

  for (const raw of lines) {
    const h2 = raw.match(/^##\s+(.+?)\s*$/)
    if (h2) {
      flush()
      current = {
        chapter: h2[1].trim(),
        chapterAnchor: slugify(h2[1].trim()),
        subTitle: '',
        subAnchor: null,
        preview: '',
      }
      continue
    }
    const h3 = raw.match(/^###\s+(.+?)\s*$/)
    if (h3 && current) {
      current.subTitle = h3[1].trim()
      current.subAnchor = slugify(h3[1].trim())
      continue
    }
    if (!current) continue
    // 跳过 H1、引用块首行的"使用手册"等
    if (/^#\s/.test(raw) || /^---+$/.test(raw.trim())) continue
    if (!raw.trim()) continue
    current.preview += ' ' + stripMd(raw)
  }
  flush()
  return sections
}

const sectionIndex = computed(() => buildSectionIndex(resolvedSource.value))

// 搜索用 fuse 索引：把 chapter / subTitle / preview 拼成 searchText 一次性匹配
interface IndexedSection extends SectionIndex {
  id: string
  searchText: string
}

const indexedSections = computed<IndexedSection[]>(() =>
  sectionIndex.value.map((s) => ({
    ...s,
    id: `${s.chapterAnchor}::${s.subAnchor ?? ''}`,
    searchText: [s.chapter, s.subTitle, s.preview].filter(Boolean).join(' · '),
  })),
)

const fuse = computed(
  () =>
    new Fuse(indexedSections.value, {
      includeMatches: true,
      // 模糊匹配阈值（0=完全匹配，1=匹配任何东西）。0.4 在中文短词下能召回相关章节。
      threshold: 0.4,
      ignoreLocation: true,
      minMatchCharLength: 2,
      keys: [
        { name: 'chapter', weight: 0.5 },
        { name: 'subTitle', weight: 0.3 },
        { name: 'preview', weight: 0.2 },
      ],
    }),
)

const searchQuery = ref('')
const searchOpen = ref(false)
const searchResults = computed(() => {
  const q = searchQuery.value.trim()
  if (!q) return []
  return fuse.value.search(q).slice(0, 20)
})

const hasResults = computed(() => searchQuery.value.trim() && searchResults.value.length > 0)
const noResults = computed(() => searchQuery.value.trim() && searchResults.value.length === 0)

// 从预览文本中挑出包含关键词的 1-2 个句子，用于结果列表展示
function buildSnippet(preview: string, query: string): string {
  const q = query.trim()
  if (!q) return preview.slice(0, 80) + (preview.length > 80 ? '…' : '')
  // 用标点切句
  const sentences = preview.split(/(?<=[。！？!?；;])/g).filter((s) => s.trim().length > 0)
  const hit = sentences.find((s) => s.includes(q))
  if (hit) return hit.trim()
  // 兜底：直接返回前 80 字
  return preview.slice(0, 80) + (preview.length > 80 ? '…' : '')
}

function highlightSnippet(text: string, query: string): string {
  const q = query.trim()
  if (!q) return escapeHtml(text)
  // 简单字面高亮（中文不分词）。query 里多个字会全部高亮。
  let out = ''
  let cursor = 0
  const escapedQ = escapeHtml(q)
  const idx = text.indexOf(q)
  if (idx < 0) return escapeHtml(text)
  out += escapeHtml(text.slice(0, idx))
  out += `<mark>${escapeHtml(text.slice(idx, idx + q.length))}</mark>`
  out += escapeHtml(text.slice(idx + q.length))
  return out
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function pickAnchor(s: IndexedSection): string {
  // 优先跳到 H3（更精确），没有就跳到 H2
  return s.subAnchor ?? s.chapterAnchor
}

function jumpToResult(item: IndexedSection) {
  const anchor = pickAnchor(item)
  scrollToAnchor(anchor)
  closeSearch()
}

function scrollToAnchor(anchor: string) {
  const el = document.getElementById(anchor)
  if (el) {
    el.scrollIntoView({ behavior: 'smooth', block: 'start' })
    // 同步 location.hash 但不触发默认跳转
    history.replaceState(null, '', `#${anchor}`)
  } else {
    console.warn(`[help-guide] anchor not found: #${anchor}`)
  }
}

const activeAnchor = ref('')
function setupScrollSpy() {
  const observer = new IntersectionObserver(
    (entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          activeAnchor.value = entry.target.id
        }
      })
    },
    { rootMargin: '-20% 0px -70% 0px' },
  )
  navItems.forEach((item) => {
    const el = document.getElementById(item.anchor)
    if (el) observer.observe(el)
  })
}

onMounted(() => {
  // 等 markdown-it 渲染完再挂 spy
  requestAnimationFrame(() => {
    setupScrollSpy()
  })
})

function openSearch() {
  searchOpen.value = true
  setTimeout(() => {
    document.getElementById('help-search-input')?.focus()
  }, 50)
}
function closeSearch() {
  searchOpen.value = false
  searchQuery.value = ''
}
</script>

<template>
  <div class="help-wrap">
    <!-- topbar -->
    <header class="help-topbar">
      <div class="brand">
        <span class="brand-mark">F</span>
        <span class="brand-name">FRESUME</span>
        <small class="mono-tag" style="margin-left: 12px">使用手册 · v1.0</small>
      </div>
      <div class="topbar-right">
        <button class="btn btn-ghost" @click="openSearch">
          搜索 <span class="kbd">⌘K</span>
        </button>
        <router-link :to="{ name: 'landing' }" class="btn btn-ghost">返回首页</router-link>
      </div>
    </header>

    <div class="help-layout">
      <!-- 左侧导航 -->
      <aside class="help-aside">
        <div class="aside-title mono-tag">目录</div>
        <nav class="aside-nav">
          <a
            v-for="item in navItems"
            :key="item.anchor"
            :href="`#${item.anchor}`"
            class="aside-link"
            :class="[`level-${item.level}`, { active: activeAnchor === item.anchor }]"
            @click.prevent="scrollToAnchor(item.anchor)"
          >
            {{ item.text }}
          </a>
        </nav>
      </aside>

      <!-- 正文 -->
      <main class="help-main">
        <article class="help-content" v-html="finalHtml"></article>
      </main>
    </div>

    <!-- 搜索浮层 -->
    <Teleport to="body">
      <div v-if="searchOpen" class="search-mask" @click.self="closeSearch">
        <div class="search-panel sticker-sm">
          <div class="search-head">
            <input
              id="help-search-input"
              v-model="searchQuery"
              class="search-input"
              type="text"
              placeholder="搜索手册内容，如「上传」「匹配」「面试」…"
              @keydown.esc="closeSearch"
            />
            <button class="btn btn-ghost" @click="closeSearch">关闭</button>
          </div>
          <div class="search-body">
            <div v-if="!searchQuery" class="search-hint mono-tag">
              输入关键词搜索章节，例如「上传」「匹配」「面试」…<br />
              点击结果直接跳转到对应区域。
            </div>
            <div v-else-if="noResults" class="search-hint mono-tag">
              没有找到「{{ searchQuery }}」相关的章节。试试其他关键词？
            </div>
            <ul v-else class="search-list">
              <li
                v-for="r in searchResults"
                :key="r.item.id"
                class="search-item"
                @click="jumpToResult(r.item)"
              >
                <div class="search-chapter">
                  <span class="search-chapter-name">{{ r.item.chapter }}</span>
                  <span v-if="r.item.subTitle" class="search-sub-name">
                    &nbsp;·&nbsp;{{ r.item.subTitle }}
                  </span>
                </div>
                <div
                  class="search-snippet"
                  v-html="highlightSnippet(buildSnippet(r.item.preview, searchQuery), searchQuery)"
                ></div>
              </li>
            </ul>
          </div>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.help-wrap {
  min-height: 100vh;
  background: var(--bg);
  color: var(--ink);
}

.help-topbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 40px;
  border-bottom: 1px solid var(--line);
  position: sticky;
  top: 0;
  background: var(--bg);
  z-index: 10;
  flex-wrap: wrap;
  gap: 16px;
}
.brand {
  display: flex;
  align-items: baseline;
  gap: 14px;
}
.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  background: var(--ink);
  color: var(--bg);
  font-family: var(--font-mono);
  font-weight: 700;
  font-size: 14px;
  border-radius: 4px;
  transform: rotate(-3deg);
}
.brand-name {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 22px;
  letter-spacing: -0.02em;
}
.topbar-right {
  display: flex;
  gap: 12px;
  align-items: center;
}
.kbd {
  margin-left: 6px;
  padding: 2px 6px;
  font-family: var(--font-mono);
  font-size: 10px;
  border: 1px solid var(--line);
  border-radius: 3px;
  color: var(--muted);
}

.help-layout {
  display: grid;
  grid-template-columns: 260px 1fr;
  max-width: 1200px;
  margin: 0 auto;
  padding: 32px 40px 80px;
  gap: 40px;
}
@media (max-width: 880px) {
  .help-layout {
    grid-template-columns: 1fr;
    padding: 20px;
  }
  .help-aside {
    position: static;
  }
}

.help-aside {
  position: sticky;
  top: 100px;
  align-self: start;
  max-height: calc(100vh - 120px);
  overflow-y: auto;
  padding-right: 8px;
}
.aside-title {
  font-size: 11px;
  letter-spacing: 0.2em;
  text-transform: uppercase;
  color: var(--muted);
  margin-bottom: 12px;
  padding-bottom: 8px;
  border-bottom: 1px solid var(--line);
}
.aside-nav {
  display: flex;
  flex-direction: column;
}
.aside-link {
  padding: 8px 10px;
  font-size: 13px;
  color: var(--ink-soft);
  text-decoration: none;
  border-left: 2px solid transparent;
  transition: all 0.15s ease;
  cursor: pointer;
  line-height: 1.4;
}
.aside-link:hover {
  color: var(--ink);
  background: rgba(0, 0, 0, 0.03);
}
.aside-link.level-3 {
  padding-left: 24px;
  font-size: 12.5px;
  color: var(--muted);
}
.aside-link.active {
  color: var(--accent);
  border-left-color: var(--accent);
  font-weight: 600;
  background: rgba(230, 74, 31, 0.05);
}

.help-main {
  min-width: 0;
}
.help-content {
  font-size: 15.5px;
  line-height: 1.75;
  color: var(--ink);
}
.help-content :deep(h1) {
  font-family: var(--font-display);
  font-weight: 700;
  font-size: 36px;
  letter-spacing: -0.025em;
  margin: 0 0 16px;
  padding-bottom: 16px;
  border-bottom: 2px solid var(--ink);
}
.help-content :deep(h2) {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 26px;
  letter-spacing: -0.02em;
  margin: 56px 0 16px;
  padding-top: 16px;
  border-top: 1px solid var(--line);
}
.help-content :deep(h3) {
  font-family: var(--font-display);
  font-weight: 600;
  font-size: 19px;
  margin: 32px 0 12px;
  color: var(--ink);
}
.help-content :deep(p) {
  margin: 12px 0;
}
.help-content :deep(ul),
.help-content :deep(ol) {
  padding-left: 24px;
  margin: 12px 0;
}
.help-content :deep(li) {
  margin: 6px 0;
}
.help-content :deep(blockquote) {
  margin: 16px 0;
  padding: 12px 18px;
  border-left: 3px solid var(--accent);
  background: rgba(230, 74, 31, 0.05);
  color: var(--ink-soft);
  font-style: italic;
}
.help-content :deep(code) {
  font-family: var(--font-mono);
  font-size: 0.9em;
  padding: 2px 6px;
  background: var(--bg-deep);
  border: 1px solid var(--line);
  border-radius: 3px;
}
.help-content :strong,
.help-content :deep(strong) {
  font-weight: 700;
  color: var(--ink);
}
.help-content :deep(a) {
  color: var(--accent);
  text-decoration: underline;
  text-underline-offset: 3px;
}
.help-content :deep(img) {
  max-width: 100%;
  height: auto;
  display: block;
  margin: 20px auto;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--bg-deep);
  min-height: 200px;
}
.help-content :deep(hr) {
  border: none;
  border-top: 1px dashed var(--line);
  margin: 32px 0;
}

/* search overlay */
.search-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, 0.55);
  backdrop-filter: blur(6px);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 80px 20px 20px;
}
.search-panel {
  width: 100%;
  max-width: 680px;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  max-height: 70vh;
}
.search-head {
  display: flex;
  gap: 10px;
  padding: 16px;
  border-bottom: 1px solid var(--line);
  align-items: center;
}
.search-input {
  flex: 1;
  border: none;
  outline: none;
  font-size: 16px;
  padding: 8px 4px;
  background: transparent;
  color: var(--ink);
  font-family: inherit;
}
.search-body {
  overflow-y: auto;
  padding: 12px 16px;
  flex: 1;
}
.search-hint {
  padding: 24px 0;
  text-align: center;
  color: var(--muted);
}
.search-list {
  list-style: none;
  padding: 0;
  margin: 0;
}
.search-item {
  padding: 12px 14px;
  border-bottom: 1px solid var(--line);
  cursor: pointer;
  border-radius: 6px;
  margin-bottom: 4px;
  transition: background 0.15s ease, transform 0.15s ease;
}
.search-item:hover {
  background: rgba(230, 74, 31, 0.05);
  transform: translateX(2px);
}
.search-item:last-child {
  border-bottom: none;
}
.search-chapter {
  font-family: var(--font-mono);
  font-size: 11px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--accent);
  margin-bottom: 6px;
}
.search-chapter-name {
  font-weight: 700;
}
.search-sub-name {
  color: var(--ink-soft);
  font-weight: 500;
  text-transform: none;
  letter-spacing: 0;
  font-family: var(--font-display);
  font-style: italic;
  font-size: 13px;
}
.search-snippet {
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ink-soft);
}
.search-snippet :deep(mark) {
  background: var(--accent);
  color: var(--bg);
  padding: 1px 3px;
  border-radius: 2px;
  font-weight: 600;
}
</style>