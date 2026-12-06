/**
 * Generate a .docx file from the job-recommendation result payload.
 *
 * Why hand-rolled OOXML instead of a `docx` library?
 *   - No new dependency to install / audit.
 *   - Output is deterministic and tiny (~5-10 KB) for our payload.
 *   - Easier to keep aligned with the on-screen layout.
 *
 * `.docx` is a ZIP archive containing XML parts. We use a tiny
 * in-process ZIP writer (STORE method, no compression) — the
 * content is small text so compression would barely help anyway,
 * and STORE keeps the implementation under ~150 lines.
 *
 * The generated document is valid Office Open XML — it opens in
 * Word, WPS, Pages, and Google Docs (after upload).
 */
import type { JobRecommendationPayload } from '@/stores/jobRecommendation'

// ------------------------------------------------------------------
// Public API
// ------------------------------------------------------------------

export async function buildJobRecommendationDocx(
  payload: JobRecommendationPayload,
): Promise<Blob> {
  const documentXml = buildDocumentXml(payload)
  const files: Record<string, Uint8Array> = {
    '[Content_Types].xml': utf8(CONTENT_TYPES_XML),
    '_rels/.rels': utf8(ROOT_RELS_XML),
    'word/_rels/document.xml.rels': utf8(DOCUMENT_RELS_XML),
    'word/document.xml': utf8(documentXml),
    'word/styles.xml': utf8(STYLES_XML),
  }
  const zipBytes = buildZip(files)
  // Wrap in Blob with the canonical .docx MIME so downloads work
  // regardless of OS file-extension handling.
  return new Blob([zipBytes], {
    type: 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  })
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  // Some browsers require the element to be in the DOM to honor
  // the `download` attribute — append, click, remove.
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  // Defer revoke so Safari has time to start the download.
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

// ------------------------------------------------------------------
// Document body
// ------------------------------------------------------------------

function buildDocumentXml(payload: JobRecommendationPayload): string {
  const paragraphs: string[] = []

  paragraphs.push(
    paragraph('岗位推荐分析报告', 'title'),
    paragraph(
      `生成时间: ${new Date().toLocaleString('zh-CN', { hour12: false })}`,
      'subtitle',
    ),
    emptyParagraph(),
  )

  // Summary
  paragraphs.push(paragraph('AI 核心画像综述', 'h1'))
  if (payload.summary) {
    paragraphs.push(paragraph(payload.summary, 'body'))
  } else {
    paragraphs.push(paragraph('(无)', 'body-muted'))
  }
  paragraphs.push(emptyParagraph())

  // Reasoning path
  if (payload.reasoning_path?.length) {
    paragraphs.push(paragraph('推导决策路径', 'h1'))
    payload.reasoning_path.forEach((node) => {
      paragraphs.push(paragraph(node.label, 'h3'))
      paragraphs.push(paragraph(node.text, 'body-bold'))
      paragraphs.push(paragraph(node.sub, 'body'))
      paragraphs.push(emptyParagraph())
    })
  }

  // Jobs
  paragraphs.push(paragraph('精选推荐岗位', 'h1'))
  payload.jobs.forEach((job, idx) => {
    paragraphs.push(
      paragraph(`${String(idx + 1).padStart(2, '0')}. ${job.name}`, 'h2'),
    )
    if (job.shortRole) {
      paragraphs.push(paragraph(job.shortRole, 'body-muted'))
    }

    // meta line
    const metaParts: string[] = []
    if (job.salary) metaParts.push(`薪资: ${job.salary}`)
    if (job.entryLevel) metaParts.push(`入行难度: ${job.entryLevel}`)
    if (job.workNature) metaParts.push(`工作性质: ${job.workNature}`)
    metaParts.push(`适配度: ${job.stars} / 5`)
    paragraphs.push(paragraph(metaParts.join('  ·  '), 'body-meta'))

    if (job.evidence) {
      paragraphs.push(paragraph('匹配度佐证', 'h3'))
      paragraphs.push(paragraph(job.evidence, 'body'))
    }
    if (job.tip) {
      paragraphs.push(paragraph('针对性投递策略', 'h3'))
      paragraphs.push(paragraph(job.tip, 'body'))
    }
    if (job.forWho) {
      paragraphs.push(paragraph('适合人群', 'h3'))
      paragraphs.push(paragraph(job.forWho, 'body'))
    }
    if (job.companies) {
      paragraphs.push(paragraph('行业代表版图', 'h3'))
      paragraphs.push(paragraph(job.companies, 'body-mono'))
    }
    if (job.responsibilities?.length) {
      paragraphs.push(paragraph('日常工作职责', 'h3'))
      job.responsibilities.forEach((r) => paragraphs.push(bullet(r)))
    }
    if (job.pros?.length) {
      paragraphs.push(paragraph('演进红利 (PROS)', 'h3'))
      job.pros.forEach((p) => paragraphs.push(bullet('+ ' + p, 'pros')))
    }
    if (job.cons?.length) {
      paragraphs.push(paragraph('潜在瓶颈 (CONS)', 'h3'))
      job.cons.forEach((c) => paragraphs.push(bullet('- ' + c, 'cons')))
    }
    paragraphs.push(emptyParagraph())
  })

  return (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">' +
    '<w:body>' +
    paragraphs.join('') +
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>' +
    '</w:body></w:document>'
  )
}

// ------------------------------------------------------------------
// Paragraph builders — every paragraph ends up as one <w:p> with
// optional style id; bullets use <w:numPr>. We keep them as plain
// helper functions to avoid pulling in a library.
// ------------------------------------------------------------------

type ParaStyle =
  | 'title'
  | 'subtitle'
  | 'h1'
  | 'h2'
  | 'h3'
  | 'body'
  | 'body-bold'
  | 'body-muted'
  | 'body-meta'
  | 'body-mono'

function paragraph(text: string, style: ParaStyle = 'body'): string {
  const safe = escapeXml(text)
  return `<w:p><w:pPr><w:pStyle w:val="${style}"/></w:pPr><w:r><w:t xml:space="preserve">${safe}</w:t></w:r></w:p>`
}

function emptyParagraph(): string {
  return '<w:p/>'
}

function bullet(text: string, markerStyle?: 'pros' | 'cons'): string {
  const safe = escapeXml(text)
  // Marker color is applied via run-level runProperties. Body text
  // stays default for readability — the leading + / - is enough.
  const rPr =
    markerStyle === 'pros'
      ? '<w:rPr><w:color w:val="0E9F6E"/><w:b/></w:rPr>'
      : markerStyle === 'cons'
        ? '<w:rPr><w:color w:val="F43F5E"/><w:b/></w:rPr>'
        : ''
  return (
    `<w:p><w:pPr><w:pStyle w:val="bullet"/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>` +
    `<w:r>${rPr}<w:t xml:space="preserve">${safe}</w:t></w:r></w:p>`
  )
}

function escapeXml(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;')
}

// ------------------------------------------------------------------
// Static XML parts
// ------------------------------------------------------------------

const CONTENT_TYPES_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
  <Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>
</Types>`

const ROOT_RELS_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>
</Relationships>`

const DOCUMENT_RELS_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>
</Relationships>`

// Minimal styles.xml — enough for Word to render headings, body,
// bullets with a numbered list (numId=1).
const STYLES_XML = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:docDefaults>
    <w:rPrDefault>
      <w:rPr>
        <w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="Microsoft YaHei" w:cs="Calibri"/>
        <w:sz w:val="22"/>
        <w:szCs w:val="22"/>
        <w:lang w:val="zh-CN" w:eastAsia="zh-CN"/>
      </w:rPr>
    </w:rPrDefault>
  </w:docDefaults>
  <w:style w:type="paragraph" w:default="1" w:styleId="body">
    <w:name w:val="Normal"/>
    <w:rPr><w:sz w:val="22"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="title">
    <w:name w:val="Title"/>
    <w:pPr><w:spacing w:before="240" w:after="240"/><w:jc w:val="center"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="44"/><w:color w:val="0F766E"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="subtitle">
    <w:name w:val="Subtitle"/>
    <w:pPr><w:jc w:val="center"/><w:spacing w:after="120"/></w:pPr>
    <w:rPr><w:i/><w:color w:val="6B7280"/><w:sz w:val="20"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="h1">
    <w:name w:val="Heading 1"/>
    <w:pPr><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="0"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="30"/><w:color w:val="0F766E"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="h2">
    <w:name w:val="Heading 2"/>
    <w:pPr><w:spacing w:before="200" w:after="80"/><w:outlineLvl w:val="1"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="26"/><w:color w:val="111827"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="h3">
    <w:name w:val="Heading 3"/>
    <w:pPr><w:spacing w:before="160" w:after="60"/><w:outlineLvl w:val="2"/></w:pPr>
    <w:rPr><w:b/><w:sz w:val="22"/><w:color w:val="374151"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="body-bold">
    <w:name w:val="Body Bold"/>
    <w:pPr><w:spacing w:after="80"/></w:pPr>
    <w:rPr><w:b/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="body-muted">
    <w:name w:val="Body Muted"/>
    <w:pPr><w:spacing w:after="80"/></w:pPr>
    <w:rPr><w:color w:val="6B7280"/><w:i/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="body-meta">
    <w:name w:val="Body Meta"/>
    <w:pPr><w:spacing w:after="80"/></w:pPr>
    <w:rPr><w:color w:val="0F766E"/><w:sz w:val="20"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="body-mono">
    <w:name w:val="Body Mono"/>
    <w:pPr><w:spacing w:after="80"/></w:pPr>
    <w:rPr><w:rFonts w:ascii="Consolas" w:hAnsi="Consolas"/><w:color w:val="0F766E"/></w:rPr>
  </w:style>
  <w:style w:type="paragraph" w:styleId="bullet">
    <w:name w:val="Bullet"/>
    <w:pPr><w:spacing w:after="40"/><w:ind w:left="360" w:hanging="360"/></w:pPr>
  </w:style>
  <w:style w:type="numbering" w:styleId="numList">
    <w:name w:val="Bullet List"/>
    <w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>
  </w:style>
  <w:numbering>
    <w:abstractNum w:abstractNumId="0">
      <w:lvl w:ilvl="0">
        <w:start w:val="1"/>
        <w:numFmt w:val="bullet"/>
        <w:lvlText w:val="•"/>
        <w:lvlJc w:val="left"/>
        <w:pPr><w:ind w:left="360" w:hanging="360"/></w:pPr>
      </w:lvl>
    </w:abstractNum>
    <w:num w:numId="1">
      <w:abstractNumId w:val="0"/>
    </w:num>
  </w:numbering>
</w:styles>`

// ------------------------------------------------------------------
// Tiny ZIP writer (STORE / no compression). Just enough to produce
// a valid .docx container — the spec only requires STORE for some
// parts anyway, and STORE-archived docs are universally readable.
// ------------------------------------------------------------------

interface ZipEntry {
  nameBytes: Uint8Array
  data: Uint8Array
  crc32: number
  offset: number
}

function buildZip(files: Record<string, Uint8Array>): Uint8Array {
  const entries: ZipEntry[] = []
  let offset = 0
  const encoder = new TextEncoder()

  for (const [name, data] of Object.entries(files)) {
    const entry: ZipEntry = {
      nameBytes: encoder.encode(name),
      data,
      crc32: crc32(data),
      offset,
    }
    entries.push(entry)
    // local file header (30 + name) + file data
    offset += 30 + entry.nameBytes.length + entry.data.length
  }

  const centralSize = entries.reduce(
    (acc, e) => acc + 46 + e.nameBytes.length,
    0,
  )
  const centralOffset = offset
  const totalSize = centralOffset + centralSize + 22 // + EOCD

  const out = new Uint8Array(totalSize)
  const dv = new DataView(out.buffer)

  // Local file headers + data
  let p = 0
  for (const e of entries) {
    dv.setUint32(p, 0x04034b50, true); p += 4       // local file header signature
    dv.setUint16(p, 20, true); p += 2               // version needed
    dv.setUint16(p, 0, true); p += 2                // general purpose bit flag
    dv.setUint16(p, 0, true); p += 2                // compression method (STORE)
    dv.setUint16(p, 0, true); p += 2                // last mod file time
    dv.setUint16(p, 0, true); p += 2                // last mod file date
    dv.setUint32(p, e.crc32, true); p += 4          // crc-32
    dv.setUint32(p, e.data.length, true); p += 4    // compressed size
    dv.setUint32(p, e.data.length, true); p += 4    // uncompressed size
    dv.setUint16(p, e.nameBytes.length, true); p += 2 // file name length
    dv.setUint16(p, 0, true); p += 2                // extra field length
    out.set(e.nameBytes, p); p += e.nameBytes.length
    out.set(e.data, p); p += e.data.length
  }

  // Central directory
  for (const e of entries) {
    dv.setUint32(p, 0x02014b50, true); p += 4       // central dir signature
    dv.setUint16(p, 20, true); p += 2               // version made by
    dv.setUint16(p, 20, true); p += 2               // version needed
    dv.setUint16(p, 0, true); p += 2                // gp bit flag
    dv.setUint16(p, 0, true); p += 2                // compression method
    dv.setUint16(p, 0, true); p += 2                // last mod time
    dv.setUint16(p, 0, true); p += 2                // last mod date
    dv.setUint32(p, e.crc32, true); p += 4
    dv.setUint32(p, e.data.length, true); p += 4
    dv.setUint32(p, e.data.length, true); p += 4
    dv.setUint16(p, e.nameBytes.length, true); p += 2
    dv.setUint16(p, 0, true); p += 2                // extra field length
    dv.setUint16(p, 0, true); p += 2                // file comment length
    dv.setUint16(p, 0, true); p += 2                // disk number
    dv.setUint16(p, 0, true); p += 2                // internal attrs
    dv.setUint32(p, 0, true); p += 4                // external attrs
    dv.setUint32(p, e.offset, true); p += 4         // relative offset of local header
    out.set(e.nameBytes, p); p += e.nameBytes.length
  }

  // End of central directory
  dv.setUint32(p, 0x06054b50, true); p += 4
  dv.setUint16(p, 0, true); p += 2                  // disk number
  dv.setUint16(p, 0, true); p += 2                  // disk where central dir starts
  dv.setUint16(p, entries.length, true); p += 2     // # entries on this disk
  dv.setUint16(p, entries.length, true); p += 2     // total # entries
  dv.setUint32(p, centralSize, true); p += 4        // size of central dir
  dv.setUint32(p, centralOffset, true); p += 4      // offset of central dir
  dv.setUint16(p, 0, true); p += 2                  // comment length

  return out
}

// Standard CRC-32 (polynomial 0xEDB88320) — used by ZIP. We
// implement the table at runtime so we don't pay the per-byte
// cost on every call.
const CRC_TABLE = (() => {
  const table = new Uint32Array(256)
  for (let i = 0; i < 256; i++) {
    let c = i
    for (let k = 0; k < 8; k++) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    }
    table[i] = c >>> 0
  }
  return table
})()

function crc32(data: Uint8Array): number {
  let c = 0xffffffff
  for (let i = 0; i < data.length; i++) {
    c = CRC_TABLE[(c ^ data[i]) & 0xff] ^ (c >>> 8)
  }
  return (c ^ 0xffffffff) >>> 0
}

function utf8(s: string): Uint8Array {
  return new TextEncoder().encode(s)
}