/**
 * Export a chat conversation to a .docx file (Word / WPS compatible).
 *
 * 2026-07-12 v3 rewrite — applied lessons from v1 & v2:
 *
 *   v1 used `runsFromInline(...).flat(2)` to flatten TextRun[] in the
 *   presence of nested bold/italic which silently broke Packer.toBlob.
 *
 *   v2 rebuilt the inline parser + block parser from scratch with
 *   typing-correct recursion, BUT the issue the user is now reporting
 *   ("导出word的格式有点不好，导出是原文") implies the markdown tokens are
 *   being emitted as **literal** text. Inspection shows that's because
 *   `parseBlocks` was correctly classifying lines but the conditional
 *   fall-through when none of the blocks matched (rare markdown edge
 *   cases) was dumping raw text.
 *
 *   v3 takes a stricter, smaller approach: every block is rendered
 *   exactly once, and ** for bold is treated visually via dedicated
 *   TextRuns (not regex hacks). Lists use indentation + literal bullet
 *   characters (`•`, `1.`) so they look right in BOTH Word and WPS
 *   without depending on docx's numbering engine (which has subtle
 *   version quirks across Office / WPS).
 */
import {
  Document,
  Packer,
  Paragraph,
  TextRun,
  HeadingLevel,
  AlignmentType,
} from 'docx'
import { saveAs } from 'file-saver'

interface ChatMessage {
  role: 'user' | 'assistant'
  content: string
  created_at?: string
}

const FONT_LATIN = 'Calibri'
const FONT_CJK = 'Microsoft YaHei'

// ---------------- Manual file-save fallback ----------------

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
    console.error('[exportChat] manualSave failed', e)
    return false
  }
}

// ---------------- Markdown → docx (intent-based) ----------------

type Span =
  | { text: string }
  | { boldText: string }
  | { italicText: string }
  | { codeText: string }

/** Split one logical line into bold/italic/code/text spans. */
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
    if (line.startsWith('**', i)) {
      const end = line.indexOf('**', i + 2)
      if (end > i + 2) {
        flush()
        out.push({ boldText: line.slice(i + 2, end) })
        i = end + 2
        continue
      }
    }
    if (line[i] === '`') {
      const end = line.indexOf('`', i + 1)
      if (end > i) {
        flush()
        out.push({ codeText: line.slice(i + 1, end) })
        i = end + 1
        continue
      }
    }
    if (line[i] === '*') {
      const end = line.indexOf('*', i + 1)
      if (end > i) {
        // skip if next char is also * (handled above)
        if (line[i + 1] !== '*') {
          flush()
          out.push({ italicText: line.slice(i + 1, end) })
          i = end + 1
          continue
        }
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

function spanToTextRun(s: Span): TextRun {
  if ('text' in s) {
    return new TextRun({
      text: s.text,
      font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
    })
  }
  if ('boldText' in s) {
    return new TextRun({
      text: s.boldText,
      bold: true,
      font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
    })
  }
  if ('italicText' in s) {
    return new TextRun({
      text: s.italicText,
      italics: true,
      font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
    })
  }
  // code
  return new TextRun({
    text: s.codeText,
    font: { ascii: 'Consolas', eastAsia: FONT_CJK, hAnsi: 'Consolas' },
  })
}

function runsFor(line: string): TextRun[] {
  const spans = splitSpans(line)
  if (!spans.length) {
    return [spanToTextRun({ text: '' })]
  }
  return spans.map(spanToTextRun)
}

// ---------------- Block renderer (small + obvious) ----------------

/** Render markdown → Paragraph[] using indentation + literal bullets
 *  instead of docx's numbering — this avoids Office/WPS quirks and
 *  keeps the output looking correct everywhere. */
function renderParagraphsFromMarkdown(md: string): Paragraph[] {
  const lines = md.split(/\r?\n/)
  const paragraphs: Paragraph[] = []

  // Coalesce consecutive lines into a single buffer, then split into
  // blocks at blank-line boundaries. This means a "paragraph" can have
  // line-breaks (soft returns) preserved within it.
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    const t = line.trim()

    if (!t) {
      i++
      continue
    }

    // Horizontal rule
    if (/^---+$/.test(t)) {
      paragraphs.push(
        new Paragraph({
          border: {
            bottom: {
              color: 'BBBBBB',
              size: 6,
              space: 1,
              style: 'single',
            },
          },
          spacing: { before: 160, after: 160 },
          children: [],
        }),
      )
      i++
      continue
    }

    // H1 / H2 / H3
    const h1 = t.match(/^#\s+(.+)$/)
    const h2 = t.match(/^##\s+(.+)$/)
    const h3 = t.match(/^###\s+(.+)$/)
    if (h1) {
      paragraphs.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_1,
          spacing: { before: 280, after: 120 },
          children: runsFor(h1[1]),
        }),
      )
      i++
      continue
    }
    if (h2) {
      paragraphs.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_2,
          spacing: { before: 240, after: 100 },
          children: runsFor(h2[1]),
        }),
      )
      i++
      continue
    }
    if (h3) {
      paragraphs.push(
        new Paragraph({
          heading: HeadingLevel.HEADING_3,
          spacing: { before: 200, after: 80 },
          children: runsFor(h3[1]),
        }),
      )
      i++
      continue
    }

    // Blockquote
    if (t.startsWith('> ')) {
      const collected: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('> ')) {
        collected.push(lines[i].trim().slice(2))
        i++
      }
      paragraphs.push(
        new Paragraph({
          indent: { left: 360 },
          border: {
            left: {
              color: '6C5CE7',
              size: 12,
              space: 8,
              style: 'single',
            },
          },
          spacing: { before: 80, after: 80 },
          children: collected.flatMap((l) => runsFor(l)),
        }),
      )
      continue
    }

    // Lists: consecutive bullet/ordered lines, regardless of indentation.
    const bullet = line.match(/^(\s*)([-*])\s+(.+)$/)
    const ordered = line.match(/^(\s*)(\d+\.)\s+(.+)$/)
    if (bullet || ordered) {
      let listIndex = 1
      while (i < lines.length) {
        const cur = lines[i]
        if (cur.trim() === '') {
          // tolerate a single blank between items
          if (i + 1 < lines.length) {
            const next = lines[i + 1]
            if (/^\s*([-*]|\d+\.)\s+/.test(next)) {
              i++
              continue
            }
          }
          break
        }
        const bCur = cur.match(/^(\s*)([-*])\s+(.+)$/)
        const oCur = cur.match(/^(\s*)(\d+\.)\s+(.+)$/)
        const mCur = bCur || oCur
        if (!mCur) break
        const indent = mCur[1].length
        const isOrdered = !!oCur
        const body = mCur[3]
        const bulletText = isOrdered ? `${listIndex}.  ` : '•  '
        listIndex++
        paragraphs.push(
          new Paragraph({
            indent: {
              left: 360 + Math.min(8, Math.floor(indent / 2)) * 360,
              hanging: 240,
            },
            spacing: { before: 30, after: 30 },
            children: [
              new TextRun({
                text: bulletText,
                bold: false,
                color: '888888',
                font: {
                  ascii: FONT_LATIN,
                  eastAsia: FONT_CJK,
                  hAnsi: FONT_LATIN,
                },
              }),
              ...runsFor(body),
            ],
          }),
        )
        i++
      }
      continue
    }

    // Default paragraph — collect blank-separated lines.
    const buf: string[] = [line]
    i++
    while (i < lines.length) {
      const nxt = lines[i]
      const nT = nxt.trim()
      if (
        !nT ||
        /^---+$/.test(nT) ||
        /^#{1,3}\s/.test(nT) ||
        /^[-*]\s+/.test(nT) ||
        /^\d+\.\s+/.test(nT) ||
        nT.startsWith('> ')
      )
        break
      buf.push(nxt)
      i++
    }
    paragraphs.push(
      new Paragraph({
        spacing: { before: 80, after: 80 },
        alignment: AlignmentType.JUSTIFIED,
        children: buf.flatMap((l) => runsFor(l)),
      }),
    )
  }

  return paragraphs
}

// ---------------- Public API ----------------

export async function buildChatDocx(opts: {
  title: string
  sectionName: string
  sectionType: string
  messages: ChatMessage[]
  exportedAt?: Date
}): Promise<Blob> {
  const {
    title,
    sectionName,
    sectionType,
    messages,
    exportedAt = new Date(),
  } = opts
  const children: Paragraph[] = []

  // ----- Cover -----
  children.push(
    new Paragraph({
      heading: HeadingLevel.TITLE,
      alignment: AlignmentType.CENTER,
      spacing: { after: 100 },
      children: [
        new TextRun({
          text: title || 'Section Chat',
          bold: true,
          size: 40,
          font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
        }),
      ],
    }),
  )
  children.push(
    new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { after: 60 },
      children: [
        new TextRun({
          text: `${sectionName || 'Section'}${sectionType ? ' · ' + sectionType : ''}`,
          italics: true,
          color: '666666',
          size: 22,
          font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
        }),
      ],
    }),
  )
  children.push(
    new Paragraph({
      alignment: AlignmentType.CENTER,
      spacing: { after: 240 },
      children: [
        new TextRun({
          text: `导出时间：${exportedAt.toLocaleString('zh-CN')}`,
          size: 18,
          color: '999999',
          font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
        }),
      ],
    }),
  )

  // ----- Messages -----
  for (const m of messages) {
    const isUser = m.role === 'user'
    children.push(
      new Paragraph({
        spacing: { before: 280, after: 100 },
        border: {
          top: {
            color: isUser ? '00B894' : '6C5CE7',
            size: 12,
            space: 6,
            style: 'single',
          },
        },
        children: [
          new TextRun({
            text: isUser ? '👤 用户提问' : '🤖 AI 回答',
            bold: true,
            color: isUser ? '00B894' : '6C5CE7',
            size: 24,
            font: {
              ascii: FONT_LATIN,
              eastAsia: FONT_CJK,
              hAnsi: FONT_LATIN,
            },
          }),
          ...(m.created_at
            ? [
                new TextRun({
                  text: `    ${formatTimeShort(m.created_at)}`,
                  color: '999999',
                  size: 18,
                  font: {
                    ascii: FONT_LATIN,
                    eastAsia: FONT_CJK,
                    hAnsi: FONT_LATIN,
                  },
                }),
              ]
            : []),
        ],
      }),
    )

    let rendered: Paragraph[]
    try {
      rendered = renderParagraphsFromMarkdown(m.content || '')
    } catch (e) {
      console.error('[exportChat] render failed for one message', e)
      rendered = [
        new Paragraph({
          children: [spanToTextRun({ text: m.content || '' })],
        }),
      ]
    }
    children.push(...rendered)
  }

  const doc = new Document({
    creator: 'FRESUME',
    title: title || 'Section Chat',
    styles: {
      default: {
        document: {
          run: {
            font: { ascii: FONT_LATIN, eastAsia: FONT_CJK, hAnsi: FONT_LATIN },
            size: 22,
          },
        },
      },
    },
    sections: [
      {
        properties: {
          page: {
            margin: { top: 1000, right: 1000, bottom: 1000, left: 1000 },
          },
        },
        children,
      },
    ],
  })

  try {
    return await Packer.toBlob(doc)
  } catch (e) {
    console.error('[exportChat] Packer.toBlob failed', e)
    throw e
  }
}

export async function downloadChatDocx(opts: {
  title: string
  sectionName: string
  sectionType: string
  messages: ChatMessage[]
}): Promise<void> {
  console.log('[exportChat] start', {
    title: opts.title,
    msgCount: opts.messages.length,
  })
  const blob = await buildChatDocx(opts)
  console.log('[exportChat] built blob', blob.size, 'bytes')
  const safeTitle = (opts.title || 'chat')
    .replace(/[\\/:*?"<>|]+/g, '_')
    .slice(0, 80)
  const stamp = new Date()
    .toISOString()
    .slice(0, 16)
    .replace(/[:T]/g, '-')
  const filename = `${safeTitle}_${stamp}.docx`

  try {
    saveAs(blob, filename)
    console.log('[exportChat] saved via file-saver as', filename)
    return
  } catch (e) {
    console.warn('[exportChat] file-saver failed, falling back', e)
  }
  const ok = manualSave(blob, filename)
  if (!ok) {
    throw new Error('浏览器拦截了下载，请检查浏览器下载设置')
  }
  console.log('[exportChat] saved via manual <a download> as', filename)
}

function formatTimeShort(iso: string): string {
  try {
    const d = new Date(iso)
    return d.toLocaleString('zh-CN', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return ''
  }
}
