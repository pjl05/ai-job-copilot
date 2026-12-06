/**
 * Export an Interview Guide to a polished .docx file (Word / WPS).
 *
 * V2 module 9 (refactor): the previous guide export (if any) just
 * dumped the raw markdown, which looked awful in Word — asterisks
 * everywhere, no cover, no spacing, no hierarchy. This writer takes
 * the full guide markdown and produces a properly formatted document:
 *
 *   ┌─────────────────────────────────────────────┐
 *   │  Title (centered, large)                    │
 *   │  Company · Position · Export date           │
 *   │  ─────────────────────────────              │
 *   │                                             │
 *   │  H1 章节标题 ─────────────────────────────  │
 *   │  H2 小节 ─────────                          │
 *   │  H3 子项 ——                                │
 *   │  • bullet 1                                 │
 *   │    – nested bullet                          │
 *   │  1. ordered list                            │
 *   │  inline `code`  + **bold** + *italic*       │
 *   │  ```code block```  (monospace, gray bg)     │
 *   │  > blockquote  (cyan left bar)              │
 *   │  ─── horizontal rule ───                    │
 *   └─────────────────────────────────────────────┘
 *
 * Render notes:
 *   - 中文用 Microsoft YaHei，英文用 Calibri，代码用 Consolas。
 *   - 缩进用真正的 `indent` 而不是字符，保证 WPS / Word 都对齐。
 *   - 列表用 `•` / `1.` 字面字符而不是 docx 的 numbering engine，
 *     避免 Office / WPS 版本差异带来的渲染不一致。
 *   - 标题自动编号（H1 自动 1./2./3.），便于面试准备时引用。
 */
import {
  AlignmentType,
  Document,
  HeadingLevel,
  Packer,
  Paragraph,
  TextRun,
  ShadingType,
} from 'docx'
import { saveAs } from 'file-saver'

const FONT_LATIN = 'Calibri'
const FONT_CJK = 'Microsoft YaHei'
const FONT_MONO = 'Consolas'

// ---------------- Inline markdown parser ----------------

type Span =
  | { text: string }
  | { bold: string }
  | { italic: string }
  | { code: string }

function splitSpans(line: string): Span[] {
  const out: Span[] = []
  let i = 0
  let buf = ''
  const flush = () => {
    if (buf) {
      out.push({ text: buf })
      buf = ''
    }
  }
  while (i < line.length) {
    // **bold**
    if (line.startsWith('**', i)) {
      const end = line.indexOf('**', i + 2)
      if (end > i + 2) {
        flush()
        out.push({ bold: line.slice(i + 2, end) })
        i = end + 2
        continue
      }
    }
    // `inline code`
    if (line[i] === '`') {
      const end = line.indexOf('`', i + 1)
      if (end > i) {
        flush()
        out.push({ code: line.slice(i + 1, end) })
        i = end + 1
        continue
      }
    }
    // *italic* (single asterisk)
    if (line[i] === '*' && line[i + 1] !== '*') {
      const end = line.indexOf('*', i + 1)
      if (end > i) {
        flush()
        out.push({ italic: line.slice(i + 1, end) })
        i = end + 1
        continue
      }
    }
    if (line[i] === '\\' && i + 1 < line.length) {
      buf += line[i + 1]
      i += 2
      continue
    }
    buf += line[i]
    i++
  }
  flush()
  return out
}

function spanToRun(s: Span, opts: { mono?: boolean } = {}): TextRun {
  const font = opts.mono
    ? { ascii: FONT_MONO, eastAsia: FONT_CJK, hAnsi: FONT_MONO }
    : { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN }
  if ('text' in s) {
    return new TextRun({ text: s.text, font })
  }
  if ('bold' in s) {
    return new TextRun({ text: s.bold, bold: true, font })
  }
  if ('italic' in s) {
    return new TextRun({ text: s.italic, italics: true, font })
  }
  // code
  return new TextRun({
    text: s.code,
    font: { ascii: FONT_MONO, eastAsia: FONT_CJK, hAnsi: FONT_MONO },
    color: '00B894',
  })
}

function runsFor(line: string, opts?: { mono?: boolean }): TextRun[] {
  const spans = splitSpans(line)
  if (!spans.length) {
    return [
      new TextRun({
        text: '',
        font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
      }),
    ]
  }
  return spans.map((s) => spanToRun(s, opts))
}

// ---------------- Block-level parser ----------------

interface ListItem {
  indent: number
  ordered: boolean
  body: string
}

function parseListItem(raw: string): ListItem | null {
  const ol = raw.match(/^(\s*)(\d+)\.\s+(.+)$/)
  if (ol) return { indent: ol[1]!.length, ordered: true, body: ol[3]! }
  const ul = raw.match(/^(\s*)[-*]\s+(.+)$/)
  if (ul) return { indent: ul[1]!.length, ordered: false, body: ul[2]! }
  return null
}

/**
 * Pull consecutive list lines (any indent) into a flat array.
 * Stops at blank line or non-list line.
 */
function collectListBlock(
  lines: string[],
  start: number,
): { items: ListItem[]; consumed: number } {
  const items: ListItem[] = []
  let i = start
  while (i < lines.length) {
    const t = lines[i]!.trim()
    if (!t) break
    const item = parseListItem(lines[i]!)
    if (!item) break
    items.push(item)
    i++
  }
  return { items, consumed: i - start }
}

interface ParsedBlock {
  kind:
    | 'h1'
    | 'h2'
    | 'h3'
    | 'p'
    | 'blockquote'
    | 'hr'
    | 'codeblock'
    | 'list'
  lines: string[]
  // For lists only
  items?: ListItem[]
  // For code blocks only
  lang?: string
}

/**
 * Parse markdown into a flat list of typed blocks. Code fences
 * (``` … ```) are detected first because their contents should
 * NOT be touched by other parsers.
 */
function parseBlocks(md: string): ParsedBlock[] {
  const lines = md.split(/\r?\n/)
  const blocks: ParsedBlock[] = []
  let i = 0
  while (i < lines.length) {
    const raw = lines[i]!
    const t = raw.trim()

    // Blank line — skip
    if (!t) {
      i++
      continue
    }

    // Code fence
    const fenceOpen = t.match(/^```(\w*)\s*$/)
    if (fenceOpen) {
      const lang = fenceOpen[1] || ''
      const body: string[] = []
      i++
      while (i < lines.length) {
        const close = lines[i]!.trim()
        if (close === '```' || close.startsWith('```')) {
          i++
          break
        }
        body.push(lines[i]!)
        i++
      }
      blocks.push({ kind: 'codeblock', lines: body, lang })
      continue
    }

    // Horizontal rule
    if (/^---+$/.test(t)) {
      blocks.push({ kind: 'hr', lines: [] })
      i++
      continue
    }

    // H1 / H2 / H3
    const h1 = t.match(/^#\s+(.+)$/)
    if (h1) {
      blocks.push({ kind: 'h1', lines: [h1[1]!] })
      i++
      continue
    }
    const h2 = t.match(/^##\s+(.+)$/)
    if (h2) {
      blocks.push({ kind: 'h2', lines: [h2[1]!] })
      i++
      continue
    }
    const h3 = t.match(/^###\s+(.+)$/)
    if (h3) {
      blocks.push({ kind: 'h3', lines: [h3[1]!] })
      i++
      continue
    }

    // Blockquote
    if (t.startsWith('> ')) {
      const collected: string[] = []
      while (i < lines.length && lines[i]!.trim().startsWith('> ')) {
        collected.push(lines[i]!.trim().slice(2))
        i++
      }
      blocks.push({ kind: 'blockquote', lines: collected })
      continue
    }

    // List (bullet / ordered)
    if (parseListItem(raw)) {
      const { items, consumed } = collectListBlock(lines, i)
      blocks.push({ kind: 'list', lines: [], items })
      i += consumed
      continue
    }

    // Default: paragraph — collect consecutive non-blank / non-special lines.
    const collected = [raw]
    i++
    while (i < lines.length) {
      const next = lines[i]!
      const nT = next.trim()
      if (
        !nT ||
        /^---+$/.test(nT) ||
        /^#{1,3}\s/.test(nT) ||
        /^```/.test(nT) ||
        parseListItem(next) ||
        nT.startsWith('> ')
      )
        break
      collected.push(next)
      i++
    }
    blocks.push({ kind: 'p', lines: collected })
  }
  return blocks
}

// ---------------- Renderer ----------------

/**
 * Walk blocks and emit Paragraph[]. Auto-number H1 headings as
 * "1. Title", "2. Title" so the user can refer to them out loud
 * (e.g. "see section 3 for the technical deep-dive questions").
 */
function renderBlocksToParagraphs(blocks: ParsedBlock[]): Paragraph[] {
  const out: Paragraph[] = []
  let h1Counter = 0
  for (const b of blocks) {
    switch (b.kind) {
      case 'h1': {
        h1Counter++
        const title = b.lines[0] || ''
        out.push(
          new Paragraph({
            heading: HeadingLevel.HEADING_1,
            spacing: { before: 360, after: 180 },
            border: {
              bottom: { color: '00B894', size: 12, space: 4, style: 'single' },
            },
            children: [
              new TextRun({
                text: `${h1Counter}. `,
                bold: true,
                color: '00B894',
                font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
              }),
              ...runsFor(title),
            ],
          }),
        )
        break
      }
      case 'h2': {
        const title = b.lines[0] || ''
        out.push(
          new Paragraph({
            heading: HeadingLevel.HEADING_2,
            spacing: { before: 260, after: 120 },
            children: [
              new TextRun({
                text: '▎ ',
                color: '00B894',
                font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
              }),
              ...runsFor(title),
            ],
          }),
        )
        break
      }
      case 'h3': {
        const title = b.lines[0] || ''
        out.push(
          new Paragraph({
            heading: HeadingLevel.HEADING_3,
            spacing: { before: 200, after: 80 },
            children: runsFor(title),
          }),
        )
        break
      }
      case 'p': {
        out.push(
          new Paragraph({
            spacing: { before: 100, after: 100, line: 320 },
            alignment: AlignmentType.JUSTIFIED,
            children: b.lines.flatMap((l) => runsFor(l)),
          }),
        )
        break
      }
      case 'blockquote': {
        out.push(
          new Paragraph({
            indent: { left: 360 },
            border: {
              left: { color: '00B894', size: 18, space: 8, style: 'single' },
            },
            spacing: { before: 100, after: 100 },
            children: b.lines.flatMap((l) => runsFor(l)),
          }),
        )
        break
      }
      case 'hr': {
        out.push(
          new Paragraph({
            border: {
              bottom: { color: 'BBBBBB', size: 6, space: 1, style: 'single' },
            },
            spacing: { before: 200, after: 200 },
            children: [],
          }),
        )
        break
      }
      case 'codeblock': {
        // Each code line gets its own paragraph so multi-line blocks
        // stay readable in Word.
        for (const line of b.lines) {
          out.push(
            new Paragraph({
              shading: {
                type: ShadingType.SOLID,
                color: 'F4F4F5',
                fill: 'F4F4F5',
              },
              spacing: { before: 0, after: 0, line: 280 },
              indent: { left: 240 },
              children: runsFor(line || ' ', { mono: true }),
            }),
          )
        }
        // Small gap after the block
        out.push(
          new Paragraph({ spacing: { before: 0, after: 100 }, children: [] }),
        )
        break
      }
      case 'list': {
        const items = b.items ?? []
        // Render each item with proper indent based on its source indent
        // (2 spaces = 1 level, 4 spaces = 2 levels, etc.).
        let orderedCounter = 1
        for (const item of items) {
          const level = Math.min(4, Math.floor(item.indent / 2))
          const prefix = item.ordered ? `${orderedCounter}. ` : '•  '
          if (item.ordered) orderedCounter++
          out.push(
            new Paragraph({
              indent: {
                left: 360 + level * 360,
                hanging: 280,
              },
              spacing: { before: 40, after: 40, line: 300 },
              children: [
                new TextRun({
                  text: prefix,
                  color: level === 0 ? '00B894' : '888888',
                  bold: level === 0 && !item.ordered,
                  font: {
                    ascii: FONT_LATIN,
                    eastAsia: FONT_CJK,
                    hAnsi: FONT_LATIN,
                  },
                }),
                ...runsFor(item.body),
              ],
            }),
          )
        }
        break
      }
    }
  }
  return out
}

// ---------------- Cover ----------------

function renderCover(opts: {
  title: string
  companyName: string | null
  positionTitle: string | null
  exportedAt: Date
}): Paragraph[] {
  const out: Paragraph[] = []
  // Top brand stripe
  out.push(
    new Paragraph({
      border: {
        top: { color: '00B894', size: 24, space: 4, style: 'single' },
      },
      spacing: { before: 0, after: 600 },
      children: [],
    }),
  )
  out.push(
    new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { before: 200, after: 100 },
      children: [
        new TextRun({
          text: 'FRESUME',
          bold: true,
          color: '00B894',
          size: 28,
          font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
        }),
      ],
    }),
  )
  out.push(
    new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { after: 600 },
      children: [
        new TextRun({
          text: '面试准备指南',
          bold: true,
          color: '1F2937',
          size: 52,
          font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
        }),
      ],
    }),
  )

  // P3：封面展示「目标公司 · 目标岗位」，与命名规范一致
  if (opts.companyName || opts.positionTitle) {
    out.push(
      new Paragraph({
        alignment: AlignmentType.CENTER,
        spacing: { after: 200 },
        children: [
          ...(opts.companyName
            ? [
                new TextRun({
                  text: '目标公司 · ',
                  color: '888888',
                  size: 24,
                  font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
                }),
                new TextRun({
                  text: opts.companyName,
                  bold: true,
                  color: '1F2937',
                  size: 28,
                  font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
                }),
              ]
            : []),
          ...(opts.positionTitle
            ? [
                new TextRun({
                  text: opts.companyName ? '   目标岗位 · ' : '目标岗位 · ',
                  color: '888888',
                  size: 24,
                  font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
                }),
                new TextRun({
                  text: opts.positionTitle,
                  bold: true,
                  color: '1F2937',
                  size: 28,
                  font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
                }),
              ]
            : []),
        ],
      }),
    )
  }

  out.push(
    new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { after: 800 },
      children: [
        new TextRun({
          text: `导出时间 · ${opts.exportedAt.toLocaleString('zh-CN')}`,
          color: '888888',
          size: 18,
          italics: true,
          font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
        }),
      ],
    }),
  )

  // Decorative footer stripe
  out.push(
    new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { before: 800, after: 0 },
      children: [
        new TextRun({
          text: '「 「 「',
          color: '00B894',
          size: 20,
          font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
        }),
      ],
    }),
  )
  return out
}

// ---------------- Public API ----------------

export async function buildGuideDocx(opts: {
  title: string
  companyName: string | null
  positionTitle: string | null
  markdown: string
  exportedAt?: Date
}): Promise<Blob> {
  const exportedAt = opts.exportedAt ?? new Date()
  const blocks = parseBlocks(opts.markdown || '')
  const body = renderBlocksToParagraphs(blocks)
  const cover = renderCover({
    title: opts.title,
    companyName: opts.companyName,
    positionTitle: opts.positionTitle,
    exportedAt,
  })

  // Force a page break between cover and content so the printed
  // document starts cleanly on a new page.
  body.unshift(
    new Paragraph({
      pageBreakBefore: true,
      children: [],
    }),
  )

  const doc = new Document({
    creator: 'FRESUME',
    title: opts.title || 'Interview Guide',
    styles: {
      default: {
        document: {
          run: {
            font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
            size: 22,
          },
          paragraph: {
            spacing: { line: 320 },
          },
        },
      },
    },
    sections: [
      {
        properties: {
          page: {
            margin: { top: 1200, right: 1200, bottom: 1200, left: 1200 },
          },
        },
        children: [...cover, ...body],
      },
    ],
  })

  return await Packer.toBlob(doc)
}

// ---------------- Manual save fallback ----------------

function manualSave(blob: Blob, filename: string): boolean {
  try {
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    a.style.display = 'none'
    a.rel = 'noopener'
    document.body.appendChild(a)
    a.click()
    window.setTimeout(() => {
      document.body.removeChild(a)
      URL.revokeObjectURL(url)
    }, 100)
    return true
  } catch (e) {
    console.error('[exportGuide] manualSave failed', e)
    return false
  }
}

export async function downloadGuideDocx(opts: {
  title: string
  companyName: string | null
  positionTitle: string | null
  markdown: string
}): Promise<void> {
  const blob = await buildGuideDocx(opts)
  // P3：文件名统一为「面试指南_公司_岗位」格式，与后端导出端点一致
  const safe = (s: string | null, fallback: string) =>
    (s || '').trim()
      ? (s as string)
          .trim()
          .replace(/[\\/:*?"<>|]+/g, '_')
          .replace(/\s+/g, ' ')
          .slice(0, 60)
      : fallback
  const safeCompany = safe(opts.companyName, '目标公司')
  const safePosition = safe(opts.positionTitle, '目标岗位')
  const stamp = new Date()
    .toISOString()
    .slice(0, 10)
  const filename = `面试指南_${safeCompany}_${safePosition}_${stamp}.docx`

  try {
    saveAs(blob, filename)
    return
  } catch (e) {
    console.warn('[exportGuide] file-saver failed, falling back', e)
  }
  const ok = manualSave(blob, filename)
  if (!ok) {
    throw new Error('浏览器拦截了下载，请检查浏览器下载设置')
  }
}