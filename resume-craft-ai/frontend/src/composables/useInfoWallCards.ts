/**
 * useInfoWallCards —— 信息墙 4 类卡片的共享数据与编辑逻辑
 * --------------------------------------------------------------
 * 2026-08-04 抽取自 InfoWallPanel.vue，供 InfoWallPanel（投递专区·信息墙 tab）
 * 与 PanelWallPage（wall 页内联展开）共用，避免 150+ 行重复代码。
 *
 * 职责：
 *   - 从 useUserProfileSourceStore 派生 4 张聚合卡片（basic/education/awards/socials）
 *   - 提供 card → FieldItem[] 字段读取
 *   - 提供详情视图的选中 / 导航（prev/next/add）/ 保存 / 删除
 *   - 提供 toast 提示（调用方自行渲染）
 *
 * 不包含：首次进入引导（OnboardingGuide）、新增下拉菜单等 UI 状态，
 * 这些由各调用方自行维护。
 */
import { ref, computed } from 'vue'
import { useUserProfileSourceStore } from '../stores/userProfileSource'
import {
  CARD_THEME,
  type CardInfo,
  type CardType,
  type FieldItem,
} from '../components/infowall.types'
import type {
  BasicBlock,
  EducationItem,
  SocialItem,
} from '../stores/userProfileSource'

// ====== 字段定义：每种卡片类型对应的字段列表配置 ======
interface FieldDef {
  key: string
  label: string
  multiline?: boolean
  type?: 'text' | 'textarea' | 'select' | 'date' | 'month'
  options?: Array<{ label: string; value: string }>
}

const GENDER_OPTIONS = [
  { label: '男', value: '男' },
  { label: '女', value: '女' },
  { label: '保密', value: '保密' },
]
const DEGREE_OPTIONS = [
  { label: '大专', value: '大专' },
  { label: '本科', value: '本科' },
  { label: '硕士', value: '硕士' },
  { label: '博士', value: '博士' },
  { label: '高中', value: '高中' },
  { label: '中专', value: '中专' },
  { label: '高职', value: '高职' },
]

const FIELD_DEFS: Record<'basic' | 'education' | 'socials' | 'awards', FieldDef[]> = {
  basic: [
    { key: 'name', label: '姓名' },
    { key: 'email', label: '邮箱' },
    { key: 'gender', label: '性别', type: 'select', options: GENDER_OPTIONS },
    { key: 'nationality', label: '国籍' },
    { key: 'location', label: '所在地点' },
    { key: 'hometown', label: '家乡' },
    { key: 'birth', label: '出生日期', type: 'date' },
    { key: 'phone', label: '手机' },
  ],
  education: [
    { key: 'school', label: '学校' },
    { key: 'degree', label: '学历', type: 'select', options: DEGREE_OPTIONS },
    { key: 'major', label: '专业' },
    { key: 'major_courses', label: '主修课程', type: 'textarea' },
    { key: 'start', label: '开始时间', type: 'month' },
    { key: 'end', label: '结束时间', type: 'month' },
    { key: 'gpa', label: 'GPA' },
  ],
  awards: [
    { key: 'awards_text', label: '个人奖项', type: 'textarea' },
  ],
  socials: [
    { key: 'platform', label: '平台' },
    { key: 'account', label: '账号' },
  ],
}

function countFilled(values: string[]): number {
  return values.filter((v) => v && v.trim()).length
}

export function useInfoWallCards() {
  const store = useUserProfileSourceStore()

  // ====== toast ======
  const toast = ref('')
  let toastTimer: number | undefined
  function showToast(text: string, ms = 1600) {
    toast.value = text
    if (toastTimer) window.clearTimeout(toastTimer)
    toastTimer = window.setTimeout(() => (toast.value = ''), ms)
  }

  // ====== 卡片生成 ======
  function buildBasicCard(): CardInfo {
    const b = store.source.basic
    const bVals = FIELD_DEFS.basic.map((f) => (b as Record<string, string>)[f.key] || '')
    const bFilled = countFilled(bVals)
    return {
      id: 'basic-0', type: 'basic' as CardType,
      title: b.name || '基本信息',
      subtitle: [b.gender, b.location].filter(Boolean).join(' · ') || undefined,
      summary: [b.email, b.phone, b.nationality && `国籍 ${b.nationality}`, b.hometown && `家乡 ${b.hometown}`]
        .filter(Boolean).join(' / ') || '点击填写姓名、邮箱、手机、所在地等',
      fieldCount: bFilled, totalCount: bVals.length,
    }
  }

  function buildAwardsCard(): CardInfo {
    const awardsText = store.source.awards_text || ''
    return {
      id: 'awards-0', type: 'awards' as CardType,
      title: '个人奖项',
      summary: awardsText
        ? (awardsText.length > 80 ? awardsText.slice(0, 80) + '…' : awardsText)
        : '点击填写奖学金、竞赛、荣誉等',
      fieldCount: awardsText.trim() ? 1 : 0, totalCount: 1,
    }
  }

  function buildEducationCard(idx: number): CardInfo {
    const list = store.source.education
    const edu = list[idx] || { school: '', degree: '', major: '', start: '', end: '', gpa: '' } as EducationItem
    const vals = FIELD_DEFS.education.map((f) => (edu as Record<string, string>)[f.key] || '')
    const filled = countFilled(vals)
    return {
      id: `education-${idx}`, type: 'education' as CardType,
      title: edu.school || `教育经历 ${idx + 1}`,
      subtitle: [edu.degree, edu.major].filter(Boolean).join(' · ') || undefined,
      summary: [edu.start, edu.end && `至 ${edu.end}`, edu.gpa && `GPA ${edu.gpa}`]
        .filter(Boolean).join(' / ') || '点击填写学校、学历、专业、时间段',
      fieldCount: filled, totalCount: vals.length,
    }
  }

  function buildSocialsCard(idx: number): CardInfo {
    const list = store.source.socials
    const sc = list[idx] || { platform: '', account: '', url: '' } as SocialItem
    const vals = FIELD_DEFS.socials.map((f) => (sc as Record<string, string>)[f.key] || '')
    return {
      id: `socials-${idx}`, type: 'socials' as CardType,
      title: sc.platform || `社交账号 ${idx + 1}`,
      subtitle: sc.account || undefined,
      summary: sc.platform
        ? `${sc.platform}${sc.account ? ' · ' + sc.account : ''}`
        : '点击填写平台、账号、链接',
      fieldCount: countFilled(vals), totalCount: vals.length,
    }
  }

  /** 主界面 4 张聚合大卡片（basic / education / awards / socials）。 */
  function generateCards(): CardInfo[] {
    const s = store.source
    const cards: CardInfo[] = []

    cards.push(buildBasicCard())

    const eduItems = s.education
    const eduFilled = eduItems.filter((e) => e.school.trim()).length
    cards.push({
      id: 'education-0', type: 'education' as CardType,
      title: eduItems[0]?.school || '教育经历',
      subtitle: eduItems[0] ? [eduItems[0].degree, eduItems[0].major].filter(Boolean).join(' · ') : undefined,
      summary: eduItems.length > 1
        ? `共 ${eduItems.length} 条 · ${eduItems.map((e) => e.school).filter(Boolean).join('、')}`
        : (eduItems[0]?.school
            ? [eduItems[0].start, eduItems[0].end && `至 ${eduItems[0].end}`, eduItems[0].gpa && `GPA ${eduItems[0].gpa}`].filter(Boolean).join(' / ')
            : '点击填写学校、学历、专业、时间段'),
      fieldCount: eduFilled, totalCount: eduItems.length || 1,
    })

    cards.push(buildAwardsCard())

    const scItems = s.socials
    const scFilled = scItems.filter((sc) => sc.platform.trim()).length
    cards.push({
      id: 'socials-0', type: 'socials' as CardType,
      title: scItems[0]?.platform || '社交账号',
      subtitle: scItems[0]?.account || undefined,
      summary: scItems.length > 1
        ? `共 ${scItems.length} 条 · ${scItems.map((sc) => sc.platform).filter(Boolean).join('、')}`
        : (scItems[0]?.platform
            ? `${scItems[0].platform}${scItems[0].account ? ' · ' + scItems[0].account : ''}`
            : '点击填写平台、账号、链接'),
      fieldCount: scFilled, totalCount: scItems.length || 1,
    })

    return cards
  }

  const cards = computed<CardInfo[]>(() => generateCards())

  // ====== 选中 & 详情视图 ======
  const selectedId = ref<string | null>(null)
  const detailCard = ref<CardInfo | null>(null)

  function getCardById(id: string): CardInfo | undefined {
    return cards.value.find((x) => x.id === id)
  }

  function selectCard(id: string) {
    selectedId.value = id
    const found = getCardById(id)
    if (found) {
      detailCard.value = found
      return
    }
    // 详情视图内 ‹ › 切换到的非首条（如 education-1）按需构建
    if (id.startsWith('education-')) {
      detailCard.value = buildEducationCard(Number(id.split('-')[1]))
    } else if (id.startsWith('socials-')) {
      detailCard.value = buildSocialsCard(Number(id.split('-')[1]))
    }
  }

  function closeDetail() {
    detailCard.value = null
    selectedId.value = null
  }

  // ====== 详情视图导航（education / socials 多条） ======
  const detailNav = computed<{ index: number; total: number } | undefined>(() => {
    if (!detailCard.value) return undefined
    if (detailCard.value.type === 'education') {
      const idx = Number(detailCard.value.id.split('-')[1])
      return { index: idx, total: store.source.education.length }
    }
    if (detailCard.value.type === 'socials') {
      const idx = Number(detailCard.value.id.split('-')[1])
      return { index: idx, total: store.source.socials.length }
    }
    return undefined
  })

  function prevCard() {
    if (!detailCard.value) return
    const idx = Number(detailCard.value.id.split('-')[1])
    if (idx > 0) selectCard(`${detailCard.value.type}-${idx - 1}`)
  }
  function nextCard() {
    if (!detailCard.value) return
    const idx = Number(detailCard.value.id.split('-')[1])
    const total = detailCard.value.type === 'education'
      ? store.source.education.length
      : store.source.socials.length
    if (idx < total - 1) selectCard(`${detailCard.value.type}-${idx + 1}`)
  }

  async function addEntry() {
    if (!detailCard.value) return
    if (detailCard.value.type === 'education') await addEducation()
    else if (detailCard.value.type === 'socials') await addSocial()
  }

  // ====== 字段读取：card -> FieldItem[] ======
  function fieldsForCard(card: CardInfo): FieldItem[] {
    const s = store.source
    if (card.type === 'basic') {
      return FIELD_DEFS.basic.map((f) => ({ ...f, value: (s.basic as Record<string, string>)[f.key] || '' }))
    }
    if (card.type === 'education') {
      const idx = Number(card.id.split('-')[1])
      const edu = s.education[idx] || ({} as EducationItem)
      return FIELD_DEFS.education.map((f) => ({ ...f, value: (edu as Record<string, string>)[f.key] || '' }))
    }
    if (card.type === 'awards') {
      return [{ key: 'awards_text', label: '个人奖项', multiline: true, value: s.awards_text || '' }]
    }
    // socials
    const idx = Number(card.id.split('-')[1])
    const sc = s.socials[idx] || ({} as SocialItem)
    return FIELD_DEFS.socials.map((f) => ({ ...f, value: (sc as Record<string, string>)[f.key] || '' }))
  }

  const detailFields = computed<FieldItem[]>(() =>
    detailCard.value ? fieldsForCard(detailCard.value) : [],
  )

  // ====== 详情编辑保存：fields -> source -> patch 后端 ======
  async function saveFields(fields: FieldItem[]) {
    if (!detailCard.value) return
    const card = detailCard.value
    const kv: Record<string, string> = {}
    for (const f of fields) kv[f.key] = f.value

    try {
      if (card.type === 'basic') {
        const next: BasicBlock = { ...store.source.basic, ...kv } as BasicBlock
        await store.patchBasic(next)
      } else if (card.type === 'education') {
        const idx = Number(card.id.split('-')[1])
        const list = store.source.education.map((it, i) =>
          i === idx ? ({ ...it, ...kv } as EducationItem) : it,
        )
        await store.patchEducation(list)
      } else if (card.type === 'awards') {
        await store.patchAwards(kv.awards_text || '')
      } else if (card.type === 'socials') {
        const idx = Number(card.id.split('-')[1])
        const list = store.source.socials.map((it, i) =>
          i === idx ? ({ ...it, ...kv } as SocialItem) : it,
        )
        await store.patchSocials(list)
      }
      showToast('已保存')
      // 保存后刷新 detailCard 摘要（教育/社交切换到的非首条也要刷新）
      if (card.type === 'education' || card.type === 'socials') {
        const idx = Number(card.id.split('-')[1])
        detailCard.value = card.type === 'education'
          ? buildEducationCard(idx)
          : buildSocialsCard(idx)
      } else if (card.type === 'basic') {
        detailCard.value = buildBasicCard()
      } else {
        detailCard.value = buildAwardsCard()
      }
      return true
    } catch {
      showToast('保存失败，请稍后再试')
      return false
    }
  }

  // ====== 新增条目（教育 / 社交） ======
  function nextTickSelect(id: string) {
    setTimeout(() => { selectCard(id) }, 50)
  }
  async function addEducation() {
    const list = [...store.source.education, { school: '', degree: '', major: '', major_courses: '', start: '', end: '', gpa: '' }]
    await store.patchEducation(list)
    showToast('已新增教育经历')
    nextTickSelect(`education-${list.length - 1}`)
  }
  async function addSocial() {
    const list = [...store.source.socials, { platform: '', account: '', url: '' }]
    await store.patchSocials(list)
    showToast('已新增社交账号')
    nextTickSelect(`socials-${list.length - 1}`)
  }

  // ====== 删除当前详情条目（仅 education / socials 多条记录可删） ======
  async function deleteCurrentCard() {
    if (!detailCard.value) return
    const card = detailCard.value
    if (['basic-0', 'awards-0'].includes(card.id)) {
      showToast('该卡片不可删除')
      return
    }
    try {
      if (card.type === 'education') {
        const idx = Number(card.id.split('-')[1])
        const list = store.source.education.filter((_, i) => i !== idx)
        await store.patchEducation(list.length ? list : [{ school: '', degree: '', major: '', major_courses: '', start: '', end: '', gpa: '' }])
      } else if (card.type === 'socials') {
        const idx = Number(card.id.split('-')[1])
        const list = store.source.socials.filter((_, i) => i !== idx)
        await store.patchSocials(list.length ? list : [{ platform: '', account: '', url: '' }])
      }
      closeDetail()
      showToast('已删除')
    } catch {
      showToast('删除失败')
    }
  }

  // ====== 统计 ======
  const totalCards = computed(() => cards.value.length)
  const filledCards = computed(() => cards.value.filter((c) => c.fieldCount > 0).length)

  /** 4 类核心字段是否全部填好（用于决定是否弹引导）。 */
  const allRequiredFilled = computed(() => {
    const s = store.source
    const basicFilled = !!(s.basic.name?.trim() && s.basic.email?.trim() && s.basic.phone?.trim() && s.basic.location?.trim())
    const educationFilled = s.education.some((e) => e.school.trim() && e.degree.trim() && e.start.trim() && e.end.trim())
    const awardsFilled = !!s.awards_text?.trim()
    const socialsFilled = s.socials.some((sc) => sc.platform.trim() && sc.account.trim())
    return basicFilled && educationFilled && awardsFilled && socialsFilled
  })

  // 主题查找
  const themeOf = (t: CardType) => CARD_THEME[t]

  return {
    // 数据
    cards,
    detailCard,
    detailFields,
    detailNav,
    selectedId,
    totalCards,
    filledCards,
    allRequiredFilled,
    toast,
    // 查询
    getCardById,
    fieldsForCard,
    themeOf,
    // 操作
    selectCard,
    closeDetail,
    saveFields,
    prevCard,
    nextCard,
    addEntry,
    addEducation,
    addSocial,
    deleteCurrentCard,
    showToast,
  }
}
