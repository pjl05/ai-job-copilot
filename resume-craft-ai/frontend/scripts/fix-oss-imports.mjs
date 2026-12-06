// scripts/fix-oss-imports.mjs
// 把所有远程 OSS png import 改成字符串常量，避免 Vite 当 module 处理触发 MIME 检查
import { readFile, writeFile } from 'node:fs/promises'
import { glob } from 'node:fs/promises' // node 22+

const FILES = [
  'src/pages/PanelWallPage.vue',
  'src/components/wall/KnowledgeWallPanel.vue',
  'src/pages/GuidedResumePage.vue',
]

const REPLACEMENTS = {
  // PanelWallPage（示例占位域名，实际部署请替换为你的静态资源 CDN/OSS 地址）
  imgBuildFirst:  'https://your-static-oss.example.com/wall-images/buildfirst.png',
  imgResumeWs:    'https://your-static-oss.example.com/wall-images/resumeworkspace.png',
  imgAppHub:      'https://your-static-oss.example.com/wall-images/applicationhub.png',
  imgBasic:       'https://your-static-oss.example.com/wall-images/basicinformation.png',
  imgEducation:   'https://your-static-oss.example.com/wall-images/education.png',
  imgAwards:      'https://your-static-oss.example.com/wall-images/awards.png',
  imgSocial:      'https://your-static-oss.example.com/wall-images/social.png',
}

let touched = 0
for (const f of FILES) {
  const src = await readFile(f, 'utf8')
  let out = src

  // 1. 替换 import 行为「引用即字符串」
  // import imgX from '远程 png'  →  // 2026-08-27 fix: 已改为字符串
  out = out.replace(
    /^[ \t]*import\s+([A-Za-z_$][\w$]*)\s+from\s+['"]([^'"]*\.png)['"][ \t]*$/gm,
    (_m, name, url) => `// 2026-08-27 fix: ${name} 现在是字符串，避免 Vite 把远程 png 当 module\nconst ${name} = '${url}'`
  )

  // 2. 保存
  if (out !== src) {
    await writeFile(f, out, 'utf8')
    touched++
    console.log('  ✔ patched', f)
  } else {
    console.log('  · no change', f)
  }
}
console.log(`\nDone. ${touched} file(s) updated.`)
