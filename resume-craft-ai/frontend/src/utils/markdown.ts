/**
 * Tiny markdown -> HTML renderer for V2 module 8 / task 8-5 +
 * chat-panel updates 2026-07-12.
 *
 * Supports:
 *   - # ~ ###### headings (h1-h6), paragraphs
 *   - Unordered / ordered lists, INCLUDING nesting (2-space / 4-space indent)
 *   - **bold**, *italic*, `inline code`
 *   - > blockquotes
 *
 * Output is HTML escaped first then re-introduced intentionally so the
 * LLM can't break out into script tags via crafted content.
 */

const ESCAPE: Record<string, string> = {
  '&': '&amp;',
  '<': '&lt;',
  '>': '&gt;',
  '"': '&quot;',
  "'": '&#39;',
}

function escapeHtml(s: string): string {
  return s.replace(/[&<>"']/g, (c) => ESCAPE[c] ?? c)
}

function renderInline(line: string): string {
  // Escape first, then add back markdown constructs.
  let s = escapeHtml(line)
  // **bold** —— 非贪婪匹配，中间不能出现 **（允许单个 * 和跨行字符）。
  // 旧版 /\*\*([^*\n]+)\*\*/g 不允许中间含 *、不允许跨行，导致 LLM 输出
  // `**a*b**` 或跨行加粗时 ** 字面残留。新版用 (?!...\*\*) 负向前瞻
  // 确保不吞掉后续 **，同时支持中间含单个 * 和换行。
  s = s.replace(/\*\*((?:(?!\*\*).)+?)\*\*/gs, '<strong>$1</strong>')
  // `inline code` —— 不带主题色 class，颜色由调用方 :deep(code) 接管
  s = s.replace(/`([^`\n]+)`/g, '<code>$1</code>')
  // *italic* — single asterisk, NOT adjacent to another and not at line start
  // (to avoid clobbering list bullets like "* item").
  s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?=\W|$)/g, '$1<em>$2</em>')
  return s
}

interface Block {
  type: 'h1' | 'h2' | 'h3' | 'h4' | 'h5' | 'h6' | 'p' | 'ul' | 'ol' | 'blockquote'
  lines: string[]
}

// ---------------- List parsing (supports nesting) ----------------

interface ListItem {
  /** inline-rendered HTML for the item body */
  html: string
  /** indent in spaces (0 = top level) */
  indent: number
  /** nested children */
  children: ListItem[]
}

function indentOf(raw: string): number {
  let i = 0
  while (i < raw.length && raw[i] === ' ') i++
  return i
}

function isBullet(raw: string): RegExpMatchArray | null {
  return raw.match(/^\s*[-*]\s+(.+)$/)
}
function isOrdered(raw: string): RegExpMatchArray | null {
  return raw.match(/^\s*\d+\.\s+(.+)$/)
}

/**
 * Build a list tree from consecutive list lines.
 * Indentation decides nesting: a child must have indent > parent's.
 * Siblings share the same indent level.
 */
function buildListTree(lines: string[], ordered: boolean): ListItem[] {
  const flat: ListItem[] = []
  for (const raw of lines) {
    const indent = indentOf(raw)
    const m = ordered ? isOrdered(raw) : isBullet(raw)
    if (!m) break
    flat.push({ html: renderInline(m[1]), indent, children: [] })
  }

  // Stack of items to attach the next item to. Top of stack is the
  // current parent. We pick the deepest ancestor whose indent is
  // strictly less than the new item's indent.
  const root: ListItem[] = []
  const stack: { node: ListItem; indent: number }[] = []
  for (const item of flat) {
    // Pop ancestors that are deeper-or-equal than current indent
    while (stack.length && stack[stack.length - 1].indent >= item.indent) {
      stack.pop()
    }
    if (stack.length === 0) {
      root.push(item)
    } else {
      stack[stack.length - 1].node.children.push(item)
    }
    stack.push({ node: item, indent: item.indent })
  }
  return root
}

function renderList(items: ListItem[], ordered: boolean): string {
  const tag = ordered ? 'ol' : 'ul'
  // 只保留结构性 class（缩进 / 间距），文字色由调用方 :deep(ul/ol/li) 接管
  const cls = ordered
    ? 'list-decimal pl-6 space-y-1 leading-relaxed my-2'
    : 'list-disc pl-6 space-y-1 leading-relaxed my-2'
  const inner = items
    .map((it) => {
      const childrenHtml = it.children.length
        ? renderList(it.children, ordered)
        : ''
      return `<li>${it.html}${childrenHtml}</li>`
    })
    .join('')
  return `<${tag} class="${cls}">${inner}</${tag}>`
}

// ---------------- Top-level block parser ----------------

/**
 * Collect consecutive list lines (any depth) into one block.
 * Stops at non-list, non-blank line.
 */
function collapseListLines(rawLines: string[], ordered: boolean): { block: Block | null; consumed: number } {
  const collected: string[] = []
  let consumed = 0
  for (let i = 0; i < rawLines.length; i++) {
    const line = rawLines[i]
    const m = ordered ? isOrdered(line) : isBullet(line)
    if (!m && line.trim() === '') break
    if (!m) break
    collected.push(line)
    consumed = i + 1
  }
  if (!collected.length) return { block: null, consumed: 0 }
  return {
    block: { type: ordered ? 'ol' : 'ul', lines: collected },
    consumed,
  }
}

function parseBlocks(md: string): Block[] {
  const rawLines = md.split(/\r?\n/)
  const blocks: Block[] = []
  let i = 0
  while (i < rawLines.length) {
    const line = rawLines[i]
    const trimmed = line.trim()
    if (!trimmed) {
      i++
      continue
    }
    // 标题 h6 → h1 降序匹配：\s+ 锚定已规避短前缀误吃长前缀，
    // 降序排列更直观。支持 LLM 常见的 # ~ ###### 全部六级。
    const h6 = trimmed.match(/^######\s+(.+)$/)
    if (h6) {
      blocks.push({ type: 'h6', lines: [h6[1]] })
      i++
      continue
    }
    const h5 = trimmed.match(/^#####\s+(.+)$/)
    if (h5) {
      blocks.push({ type: 'h5', lines: [h5[1]] })
      i++
      continue
    }
    const h4 = trimmed.match(/^####\s+(.+)$/)
    if (h4) {
      blocks.push({ type: 'h4', lines: [h4[1]] })
      i++
      continue
    }
    const h3 = trimmed.match(/^###\s+(.+)$/)
    if (h3) {
      blocks.push({ type: 'h3', lines: [h3[1]] })
      i++
      continue
    }
    const h2 = trimmed.match(/^##\s+(.+)$/)
    if (h2) {
      blocks.push({ type: 'h2', lines: [h2[1]] })
      i++
      continue
    }
    const h1 = trimmed.match(/^#\s+(.+)$/)
    if (h1) {
      blocks.push({ type: 'h1', lines: [h1[1]] })
      i++
      continue
    }
    if (trimmed.startsWith('> ')) {
      const collected: string[] = []
      while (
        i < rawLines.length &&
        rawLines[i].trim().startsWith('> ')
      ) {
        collected.push(rawLines[i].trim().slice(2))
        i++
      }
      blocks.push({ type: 'blockquote', lines: collected })
      continue
    }
    if (isBullet(line)) {
      const { block, consumed } = collapseListLines(rawLines.slice(i), false)
      if (block) {
        blocks.push(block)
        i += consumed
        continue
      }
    }
    if (isOrdered(line)) {
      const { block, consumed } = collapseListLines(rawLines.slice(i), true)
      if (block) {
        blocks.push(block)
        i += consumed
        continue
      }
    }
    const collected: string[] = [line]
    i++
    while (i < rawLines.length) {
      const next = rawLines[i]
      const nextTrim = next.trim()
      if (
        !nextTrim ||
        /^#{1,6}\s/.test(nextTrim) ||
        isBullet(next) ||
        isOrdered(next) ||
        nextTrim.startsWith('> ')
      )
        break
      collected.push(next)
      i++
    }
    blocks.push({ type: 'p', lines: collected })
  }
  return blocks
}

export function renderMarkdown(md: string): string {
  if (!md) return ''
  const blocks = parseBlocks(md)
  return blocks
    .map((b) => {
      switch (b.type) {
        // 不输出主题色 class —— 文字色 / 边框色由调用方 :deep() 接管，
        // 这样 dark 主题（PanelBody）和 light 主题（RegionChatPanel）
        // 各自定义样式，互不干扰。
        case 'h1':
          return `<h1>${renderInline(b.lines[0])}</h1>`
        case 'h2':
          return `<h2>${renderInline(b.lines[0])}</h2>`
        case 'h3':
          return `<h3>${renderInline(b.lines[0])}</h3>`
        case 'h4':
          return `<h4>${renderInline(b.lines[0])}</h4>`
        case 'h5':
          return `<h5>${renderInline(b.lines[0])}</h5>`
        case 'h6':
          return `<h6>${renderInline(b.lines[0])}</h6>`
        case 'ul':
        case 'ol': {
          const ordered = b.type === 'ol'
          const tree = buildListTree(b.lines, ordered)
          return renderList(tree, ordered)
        }
        case 'blockquote':
          return `<blockquote>${b.lines.map((l) => renderInline(l)).join('<br />')}</blockquote>`
        case 'p':
        default:
          return `<p>${b.lines.map((l) => renderInline(l)).join('<br />')}</p>`
      }
    })
    .join('\n')
}
