<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useInfoWallCards } from '../../composables/useInfoWallCards'
import type { FieldItem } from '../infowall.types'
import MonthPicker from '../common/MonthPicker.vue'
import DayPicker from '../common/DayPicker.vue'
import { useUserProfileSourceStore } from '../../stores/userProfileSource'
import type { EducationItem, SocialItem } from '../../stores/userProfileSource'
import { useResumeStore } from '../../stores/resume'
import { CATEGORY_META, useKnowledgeNodeStore, type KnowledgeCategory, type KnowledgeEntry } from '../../stores/knowledgeNode'

const router = useRouter()
const profileStore = useUserProfileSourceStore()
const resumeStore = useResumeStore()
const knowledgeStore = useKnowledgeNodeStore()
const {
  cards: profileInfoCards,
  detailCard,
  detailFields,
  selectCard,
  closeDetail,
  saveFields,
} = useInfoWallCards()

const CATEGORY_OPTIONS = Object.entries(CATEGORY_META).map(([value, meta]) => ({ value: value as KnowledgeCategory, label: meta.label }))
const PROFILE_LABELS: Record<string, string> = { basic: '基本信息', education: '教育经历', awards: '个人奖项', socials: '社交账号', avatar: '头像' }
const stageRef = ref<HTMLElement | null>(null)
const positions = reactive<Record<string, { x: number; y: number }>>({})
const zMap = reactive<Record<string, number>>({})
const activeCategory = ref<'all' | KnowledgeCategory>('all')
const loadError = ref('')
let zCounter = 10

const profileCards = computed(() => [
  { id: 'avatar', title: '头像', summary: profileStore.source.avatar_url ? '已设置，点击可更换' : '尚未设置，点击上传', missing: !profileStore.source.avatar_url },
  ...profileInfoCards.value.map((card) => ({ id: card.type, title: PROFILE_LABELS[card.type], summary: card.summary, missing: profileStore.source.incomplete_sections.includes(card.type) })),
])
const visibleEntries = computed(() => activeCategory.value === 'all' ? knowledgeStore.entries : knowledgeStore.entries.filter((entry) => entry.category === activeCategory.value))
const populatedCategories = computed(() => new Set(knowledgeStore.entries.map((entry) => entry.category)))

function defaultEntryPosition(index: number) {
  const cols = Math.max(1, Math.floor(((stageRef.value?.clientWidth || 920) - 64) / 286))
  return { x: 28 + (index % cols) * 286, y: 30 + Math.floor(index / cols) * 224 }
}
function hydratePositions() {
  knowledgeStore.entries.forEach((entry, index) => {
    if (positions[entry.id]) return
    positions[entry.id] = entry.position_x != null && entry.position_y != null ? { x: entry.position_x, y: entry.position_y } : defaultEntryPosition(index)
  })
}

let pending: { id: string; startX: number; startY: number; baseX: number; baseY: number; active: boolean } | null = null
function onPointerDown(e: PointerEvent, id: string) {
  if (e.pointerType === 'mouse' && e.button !== 0) return
  const point = positions[id]
  if (!point) return
  pending = { id, startX: e.clientX, startY: e.clientY, baseX: point.x, baseY: point.y, active: false }
  window.addEventListener('pointermove', onPointerMove)
  window.addEventListener('pointerup', onPointerUp)
  e.preventDefault()
}
function onPointerMove(e: PointerEvent) {
  if (!pending) return
  const dx = e.clientX - pending.startX
  const dy = e.clientY - pending.startY
  if (!pending.active && Math.abs(dx) + Math.abs(dy) < 5) return
  if (!pending.active) { pending.active = true; zCounter += 1; zMap[pending.id] = zCounter }
  positions[pending.id] = { x: Math.max(10, pending.baseX + dx), y: Math.max(10, pending.baseY + dy) }
}
function onPointerUp() {
  if (!pending) return
  const finished = pending
  pending = null
  window.removeEventListener('pointermove', onPointerMove)
  window.removeEventListener('pointerup', onPointerUp)
  if (finished.active) persistPositions()
  else openEntry(finished.id)
}
let persistTimer: ReturnType<typeof setTimeout> | null = null
function persistPositions() {
  if (persistTimer) clearTimeout(persistTimer)
  persistTimer = setTimeout(() => knowledgeStore.saveLayout(knowledgeStore.entries.filter((entry) => positions[entry.id]).map((entry) => ({ id: entry.id, ...positions[entry.id] }))).catch(() => {}), 450)
}

const avatarInput = ref<HTMLInputElement | null>(null)
const avatarUploading = ref(false)
const avatarPreviewOpen = ref(false)
const profileEditFields = ref<FieldItem[]>([])
const savingProfile = ref(false)
const profileDraftIndex = ref(0)
const profileDraftIsNew = ref(false)
const profileEndPresent = ref(false)
const profileListType = computed<'education' | 'socials' | null>(() => {
  const type = detailCard.value?.type
  return type === 'education' || type === 'socials' ? type : null
})
const profileStoredCount = computed(() => {
  if (profileListType.value === 'education') return profileStore.source.education.length
  if (profileListType.value === 'socials') return profileStore.source.socials.length
  return 0
})
const profileNav = computed(() => profileListType.value ? {
  index: profileDraftIndex.value,
  total: profileStoredCount.value + (profileDraftIsNew.value ? 1 : 0),
} : null)
const canSaveProfile = computed(() => !profileDraftIsNew.value || profileEditFields.value.some((field) => field.value.trim()))

function syncProfileEditFields() {
  profileEditFields.value = detailFields.value.map((field) => ({ ...field }))
  if (detailCard.value?.type === 'education') {
    const end = profileEditFields.value.find((field) => field.key === 'end')
    profileEndPresent.value = end?.value === '至今' || end?.value === 'present'
    if (profileEndPresent.value && end) end.value = ''
  } else {
    profileEndPresent.value = false
  }
}
async function selectProfileItem(type: 'basic' | 'education' | 'awards' | 'socials', index = 0, isNew = false) {
  profileDraftIndex.value = index
  profileDraftIsNew.value = isNew
  selectCard(`${type}-${index}`)
  await nextTick()
  syncProfileEditFields()
}
async function openProfile(id: string) {
  if (id === 'avatar') {
    if (profileStore.source.avatar_url) avatarPreviewOpen.value = true
    else avatarInput.value?.click()
    return
  }
  await selectProfileItem(id as 'basic' | 'education' | 'awards' | 'socials')
}
function requestAvatarUpload() {
  avatarInput.value?.click()
}
function closeProfileEditor() {
  closeDetail()
  profileEditFields.value = []
  profileDraftIndex.value = 0
  profileDraftIsNew.value = false
  profileEndPresent.value = false
}
async function saveProfile() {
  if (!detailCard.value || !canSaveProfile.value) return
  savingProfile.value = true
  try {
    const end = profileEditFields.value.find((field) => field.key === 'end')
    if (end && profileEndPresent.value) end.value = '至今'

    let saved: boolean = false
    if (profileDraftIsNew.value && detailCard.value.type === 'education') {
      const values = Object.fromEntries(profileEditFields.value.map((field) => [field.key, field.value]))
      const item: EducationItem = {
        school: values.school || '', degree: values.degree || '', major: values.major || '',
        major_courses: values.major_courses || '', start: values.start || '', end: values.end || '', gpa: values.gpa || '',
      }
      const existing = profileStore.source.education.filter((entry) => Object.values(entry).some((value) => value.trim()))
      await profileStore.patchEducation([...existing, item])
      saved = true
    } else if (profileDraftIsNew.value && detailCard.value.type === 'socials') {
      const values = Object.fromEntries(profileEditFields.value.map((field) => [field.key, field.value]))
      const item: SocialItem = { platform: values.platform || '', account: values.account || '', url: '' }
      const existing = profileStore.source.socials.filter((entry) => entry.platform.trim() || entry.account.trim())
      await profileStore.patchSocials([...existing, item])
      saved = true
    } else {
      saved = !!(await saveFields(profileEditFields.value))
    }
    notice.value = saved ? '个人档案已保存。' : '保存失败，请稍后重试。'
    if (saved) closeProfileEditor()
    window.setTimeout(() => (notice.value = ''), 2200)
  } finally {
    savingProfile.value = false
  }
}
async function switchProfileItem(direction: 'prev' | 'next') {
  const type = profileListType.value
  if (!type) return
  const target = profileDraftIndex.value + (direction === 'prev' ? -1 : 1)
  if (target < 0 || target >= profileStoredCount.value) return
  await selectProfileItem(type, target)
}
async function addProfileItem() {
  const type = profileListType.value
  if (!type || profileDraftIsNew.value) return
  await selectProfileItem(type, profileStoredCount.value, true)
}
async function onAvatarChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  avatarUploading.value = true
  try {
    const credential = await resumeStore.requestStsCredential(file.name.split('.').pop() || 'jpg', 'avatars')
    await resumeStore.putObjectToOss(credential, file)
    await profileStore.patchAvatar(`${credential.endpoint}/${credential.key_prefix}`)
    avatarPreviewOpen.value = true
  } finally { avatarUploading.value = false; input.value = '' }
}

const selectedEntry = ref<KnowledgeEntry | null>(null)
const editContent = ref('')
const savingEntry = ref(false)
const confirmingEntryDelete = ref(false)
const deletingEntry = ref(false)
function openEntry(id: string) {
  const entry = knowledgeStore.entries.find((item) => item.id === id)
  if (!entry) return
  selectedEntry.value = entry
  editContent.value = entry.content
  confirmingEntryDelete.value = false
}
function closeEntryEditor() {
  selectedEntry.value = null
  confirmingEntryDelete.value = false
}
async function saveEntry() {
  if (!selectedEntry.value || !editContent.value.trim()) return
  savingEntry.value = true
  try { await knowledgeStore.update(selectedEntry.value.id, editContent.value.trim()); closeEntryEditor() }
  finally { savingEntry.value = false }
}
async function deleteSelectedEntry() {
  if (!selectedEntry.value) return
  const entryId = selectedEntry.value.id
  deletingEntry.value = true
  try {
    await knowledgeStore.remove(entryId)
    delete positions[entryId]
    closeEntryEditor()
    notice.value = '经历已删除。'
    window.setTimeout(() => (notice.value = ''), 2200)
  } catch (error) {
    console.error('[KnowledgeWallPanel] delete entry failed', error)
    notice.value = '删除失败，请稍后重试。'
    window.setTimeout(() => (notice.value = ''), 2200)
  } finally {
    deletingEntry.value = false
  }
}

const addOpen = ref(false)
const addForm = reactive<{ category: KnowledgeCategory; content: string }>({ category: 'internship', content: '' })
const notice = ref('')
async function submitAdd() {
  if (!addForm.content.trim()) return
  const result = await knowledgeStore.create({ ...addForm, content: addForm.content.trim() })
  addOpen.value = false
  addForm.content = ''
  notice.value = result.status === 'conflict' ? '发现疑似重复经历，请先确认如何处理。' : result.status === 'merged_skill' ? '已补充到个人技术 / 技能。' : '经历已加入知识库。'
  await nextTick(); hydratePositions(); window.setTimeout(() => (notice.value = ''), 2400)
}
const conflictsOpen = ref(false)
const resolving = ref<string | null>(null)
async function resolveConflict(id: string, action: 'merge' | 'keep_existing' | 'keep_candidate' | 'not_duplicate') {
  resolving.value = id
  try { await knowledgeStore.resolveConflict(id, action); hydratePositions(); if (!knowledgeStore.pendingCount) conflictsOpen.value = false }
  finally { resolving.value = null }
}
function autoArrange() { visibleEntries.value.forEach((entry, index) => { positions[entry.id] = defaultEntryPosition(index) }); persistPositions() }

onMounted(async () => {
  try {
    await Promise.all([profileStore.loaded ? Promise.resolve() : profileStore.fetchSource(), knowledgeStore.fetchAll()])
    hydratePositions()
  } catch (error) { console.error('[KnowledgeWallPanel] load failed', error); loadError.value = '知识库加载失败，请稍后重试。' }
})
onBeforeUnmount(() => {
  window.removeEventListener('pointermove', onPointerMove); window.removeEventListener('pointerup', onPointerUp)
  if (persistTimer) clearTimeout(persistTimer)
})
</script>

<template>
  <div class="kb-page">
    <header class="kb-head">
      <button class="kb-back" type="button" @click="router.push('/wall')">← 返回功能墙</button>
      <div class="kb-heading"><h1>个人知识库</h1></div>
      <div class="kb-actions"><button class="kb-secondary" type="button" @click="autoArrange">自动整理</button><button class="kb-primary" type="button" @click="addOpen = true">＋ 增加经历</button></div>
    </header>

    <main class="kb-layout">
      <aside class="kb-profile-panel">
        <div class="kb-section-head"><div><h2>个人档案</h2><p>点击卡片进行修改</p></div></div>
        <div class="kb-profile-list">
          <button v-for="card in profileCards" :key="card.id" type="button" class="kb-profile-card" :class="{ missing: card.missing }" @click="openProfile(card.id)">
            <span v-if="card.id === 'avatar'" class="kb-avatar"><img v-if="profileStore.source.avatar_url" :src="profileStore.source.avatar_url" alt="头像"><span v-else>{{ avatarUploading ? '上传中' : '头像' }}</span></span>
            <span v-else class="kb-profile-icon">{{ card.title.slice(0, 1) }}</span>
            <span class="kb-profile-copy"><strong>{{ card.title }}</strong><small>{{ card.summary }}</small></span>
            <span v-if="card.missing" class="kb-missing-tag">待完善</span><span v-else class="kb-chevron">›</span>
          </button>
        </div>
      </aside>

      <section class="kb-experience-panel">
        <div class="kb-experience-head">
          <div><h2>经历与技能</h2><p>拖动卡片整理位置，点击卡片修改内容。</p></div>
          <div class="kb-stats"><strong>{{ knowledgeStore.entries.length }}</strong><span>条已确认内容</span></div>
        </div>
        <button v-if="knowledgeStore.pendingCount" type="button" class="kb-conflict-banner" @click="conflictsOpen = true">
          <span class="kb-conflict-mark">!</span><span><strong>发现 {{ knowledgeStore.pendingCount }} 组疑似重复经历</strong><small>需要选择合并或删除其中一份</small></span><span class="kb-conflict-link">立即处理 →</span>
        </button>
        <nav class="kb-filters" aria-label="经历类型筛选">
          <button :class="{ active: activeCategory === 'all' }" @click="activeCategory = 'all'">全部</button>
          <button v-for="option in CATEGORY_OPTIONS" :key="option.value" :class="{ active: activeCategory === option.value, empty: !populatedCategories.has(option.value) }" @click="activeCategory = option.value">{{ option.label }}</button>
        </nav>
        <div ref="stageRef" class="kb-stage">
          <div v-if="knowledgeStore.loading" class="kb-state">正在整理你的知识库…</div>
          <div v-else-if="loadError" class="kb-state error">{{ loadError }}</div>
          <template v-else>
            <article v-for="entry in visibleEntries" :key="entry.id" class="kb-entry-card" :style="{ left: positions[entry.id]?.x + 'px', top: positions[entry.id]?.y + 'px', zIndex: zMap[entry.id] || 1, '--entry-color': CATEGORY_META[entry.category].color }" @pointerdown="onPointerDown($event, entry.id)">
              <div class="kb-entry-meta"><span>{{ CATEGORY_META[entry.category].label }}</span><small>{{ entry.source_count }} 个来源</small></div>
              <h3>{{ entry.label }}</h3><p>{{ entry.content }}</p><span class="kb-edit-hint">点击编辑 · 按住拖动</span>
            </article>
            <div v-if="visibleEntries.length === 0" class="kb-empty"><span>＋</span><strong>{{ activeCategory === 'all' ? '还没有经历内容' : `还没有${CATEGORY_META[activeCategory].label}` }}</strong><p>上传简历后会自动提取，也可以手动增加，保存前会检查重复。</p><button type="button" @click="addOpen = true">增加一条经历</button></div>
          </template>
        </div>
      </section>
    </main>

    <input ref="avatarInput" hidden type="file" accept="image/*" @change="onAvatarChange">

    <div v-if="avatarPreviewOpen && profileStore.source.avatar_url" class="kb-modal-mask" @click.self="avatarPreviewOpen = false">
      <section class="kb-avatar-preview" role="dialog" aria-modal="true" aria-label="头像预览">
        <header class="kb-avatar-preview-head">
          <div><h2>头像预览</h2></div>
          <button class="kb-close" type="button" aria-label="关闭头像预览" @click="avatarPreviewOpen = false">×</button>
        </header>
        <div class="kb-avatar-preview-stage">
          <img :src="profileStore.source.avatar_url" alt="个人头像预览">
        </div>
        <footer class="kb-avatar-preview-actions">
          <button class="kb-secondary" type="button" @click="avatarPreviewOpen = false">关闭</button>
          <button class="kb-primary" type="button" :disabled="avatarUploading" @click="requestAvatarUpload">
            {{ avatarUploading ? '上传中…' : '更换头像' }}
          </button>
        </footer>
      </section>
    </div>

    <div v-if="detailCard" class="kb-modal-mask" @click.self="closeProfileEditor">
      <section class="kb-modal kb-profile-modal">
        <header class="kb-profile-modal-head">
          <div>
            <h2>修改{{ PROFILE_LABELS[detailCard.type] }}</h2>
            <p class="kb-modal-tip">直接修改字段内容，保存后会同步到个人知识库。</p>
          </div>
          <button class="kb-close" type="button" aria-label="关闭" @click="closeProfileEditor">×</button>
        </header>

        <div v-if="profileNav" class="kb-profile-nav">
          <button type="button" :disabled="profileNav.index <= 0" @click="switchProfileItem('prev')">‹ 上一条</button>
          <span>第 {{ profileNav.index + 1 }} / {{ profileNav.total }} 条{{ profileDraftIsNew ? '（未保存）' : '' }}</span>
          <button type="button" :disabled="profileDraftIsNew || profileNav.index >= profileStoredCount - 1" @click="switchProfileItem('next')">下一条 ›</button>
          <button v-if="!profileDraftIsNew" class="add" type="button" @click="addProfileItem">＋ 新增一条</button>
        </div>

        <div class="kb-profile-form">
          <label v-for="(field, index) in profileEditFields" :key="field.key" class="kb-profile-field">
            <span>{{ field.label }}</span>
            <textarea
              v-if="field.multiline || field.type === 'textarea'"
              v-model="profileEditFields[index].value"
              rows="4"
              :placeholder="`请输入${field.label}`"
            ></textarea>
            <select v-else-if="field.type === 'select'" v-model="profileEditFields[index].value">
              <option value="">请选择{{ field.label }}</option>
              <option v-for="option in field.options || []" :key="option.value" :value="option.value">{{ option.label }}</option>
            </select>
            <MonthPicker
              v-else-if="field.type === 'month'"
              v-model="profileEditFields[index].value"
              :placeholder="field.key === 'start' ? '选择起始年月' : '选择结束年月'"
              :allow-present="field.key === 'end'"
              :present="field.key === 'end' && profileEndPresent"
              @update:present="(value) => { if (field.key === 'end') profileEndPresent = value }"
            />
            <DayPicker
              v-else-if="field.type === 'date'"
              class="kb-birth-picker"
              v-model="profileEditFields[index].value"
              :placeholder="`选择${field.label}`"
              :quick-years="[]"
            />
            <input
              v-else
              v-model="profileEditFields[index].value"
              type="text"
              :placeholder="`请输入${field.label}`"
            >
          </label>
        </div>

        <div class="kb-modal-actions">
          <button class="kb-secondary" type="button" @click="closeProfileEditor">取消</button>
          <button class="kb-primary" type="button" :disabled="savingProfile || !canSaveProfile" @click="saveProfile">
            {{ savingProfile ? '保存中…' : '保存修改' }}
          </button>
        </div>
      </section>
    </div>

    <div v-if="selectedEntry" class="kb-modal-mask" @click.self="closeEntryEditor">
      <section class="kb-modal">
        <span class="kb-eyebrow">{{ CATEGORY_META[selectedEntry.category].label }}</span>
        <h2>修改经历内容</h2>
        <p class="kb-modal-tip">这里只修改内容，不改变经历类型与来源关系。</p>
        <textarea v-model="editContent" rows="12"></textarea>
        <div v-if="confirmingEntryDelete" class="kb-delete-confirm">
          <div><strong>确认删除这条经历？</strong><span>删除后将不再用于简历生成与匹配，且无法撤销。</span></div>
          <button type="button" @click="confirmingEntryDelete = false">暂不删除</button>
          <button class="danger" type="button" :disabled="deletingEntry" @click="deleteSelectedEntry">{{ deletingEntry ? '删除中…' : '确认删除' }}</button>
        </div>
        <div v-else class="kb-modal-actions kb-entry-actions">
          <button class="kb-delete-button" type="button" @click="confirmingEntryDelete = true">删除经历</button>
          <span class="kb-action-spacer"></span>
          <button class="kb-secondary" type="button" @click="closeEntryEditor">取消</button>
          <button class="kb-primary" type="button" :disabled="savingEntry || !editContent.trim()" @click="saveEntry">保存内容</button>
        </div>
      </section>
    </div>

    <div v-if="addOpen" class="kb-modal-mask" @click.self="addOpen = false"><section class="kb-modal"><h2>增加经历</h2><label>经历类型</label><select v-model="addForm.category"><option v-for="option in CATEGORY_OPTIONS" :key="option.value" :value="option.value">{{ option.label }}</option></select><label>经历内容</label><textarea v-model="addForm.content" rows="10" placeholder="填写完整经历内容；保存前会自动检查重复。"></textarea><div class="kb-modal-actions"><button class="kb-secondary" @click="addOpen = false">取消</button><button class="kb-primary" :disabled="!addForm.content.trim()" @click="submitAdd">检查并保存</button></div></section></div>

    <div v-if="conflictsOpen" class="kb-modal-mask" @click.self="conflictsOpen = false"><section class="kb-modal kb-conflicts">
      <header class="kb-conflict-head"><div><h2>处理疑似重复经历</h2></div><button class="kb-close" @click="conflictsOpen = false">×</button></header><p class="kb-modal-tip">系统只负责识别相似内容，具体保留方式由你决定。</p>
      <article v-for="conflict in knowledgeStore.conflicts" :key="conflict.id" class="kb-conflict"><p class="kb-conflict-source">{{ conflict.source_resume_name || '手动新增' }} · 相似度 {{ Math.round(conflict.similarity_score * 100) }}%</p><div class="kb-compare"><div><strong>知识库已有内容</strong><p>{{ conflict.existing_content }}</p></div><div><strong>本次识别内容</strong><p>{{ conflict.candidate_content }}</p></div></div><div class="kb-conflict-actions"><button class="merge" :disabled="resolving === conflict.id" @click="resolveConflict(conflict.id, 'merge')">直接合并内容</button><button :disabled="resolving === conflict.id" @click="resolveConflict(conflict.id, 'keep_existing')">删除本次内容</button><button :disabled="resolving === conflict.id" @click="resolveConflict(conflict.id, 'keep_candidate')">删除已有内容</button><button class="link" :disabled="resolving === conflict.id" @click="resolveConflict(conflict.id, 'not_duplicate')">不是同一经历</button></div></article>
    </section></div>
    <div v-if="notice" class="kb-toast">{{ notice }}</div>
  </div>
</template>

<style scoped>
.kb-page{min-height:100vh;background:#f3f0e9;color:#282621}button{font:inherit}.kb-head{min-height:92px;box-sizing:border-box;padding:18px 28px;display:grid;grid-template-columns:150px minmax(0,1fr) auto;gap:24px;align-items:center;border-bottom:1px solid #ded8cc;background:rgba(250,248,243,.96)}.kb-heading h1{margin:0;font:600 25px var(--font-serif-cn)}.kb-eyebrow{color:#b84a31;font:700 9px var(--font-mono);letter-spacing:.14em}.kb-back,.kb-secondary{width:max-content;border:1px solid #d1cabd;background:#fffdfa;border-radius:9px;padding:9px 13px;color:#615c54;cursor:pointer}.kb-actions{display:flex;gap:8px}.kb-primary{border:0;border-radius:9px;padding:10px 16px;color:#fff;background:#292722;cursor:pointer}.kb-primary:disabled{opacity:.45;cursor:default}
.kb-layout{height:calc(100vh - 92px);min-height:640px;display:grid;grid-template-columns:310px minmax(0,1fr);gap:16px;padding:16px;box-sizing:border-box}.kb-profile-panel,.kb-experience-panel{min-height:0;border:1px solid #ddd6c9;border-radius:16px;background:#fbfaf6;box-shadow:0 5px 22px rgba(53,45,33,.045)}.kb-profile-panel{padding:20px;overflow-y:auto}.kb-section-head{display:flex;align-items:start;justify-content:space-between;gap:12px;margin-bottom:15px}.kb-section-head h2,.kb-experience-head h2{margin:0;font:600 20px var(--font-serif-cn)}.kb-section-head p{margin:6px 0 0;color:#8a8277;font-size:11px}.kb-conflict-mark{display:grid;place-items:center;flex:0 0 auto;border-radius:7px;background:#be4935;color:#fff;font:700 11px var(--font-mono)}.kb-profile-list{display:flex;flex-direction:column;gap:8px}.kb-profile-card{width:100%;min-height:64px;display:grid;grid-template-columns:39px minmax(0,1fr) auto;align-items:center;gap:10px;padding:10px;border:1px solid #e1dbd0;border-radius:11px;background:#fff;color:#2d2a25;text-align:left;cursor:pointer;transition:.16s}.kb-profile-card:hover{transform:translateY(-1px);border-color:#c8bdae;box-shadow:0 5px 14px rgba(53,45,33,.07)}.kb-profile-card.missing{border-color:#e7b5ab;background:#fffaf8}.kb-profile-icon,.kb-avatar{width:39px;height:39px;display:grid;place-items:center;overflow:hidden;border-radius:10px;background:#eee9df;color:#756d62;font:600 14px var(--font-serif-cn)}.kb-avatar{border-radius:50%;font-size:10px}.kb-avatar img{width:100%;height:100%;object-fit:cover}.kb-profile-copy{min-width:0;display:flex;flex-direction:column;gap:4px}.kb-profile-copy strong{font:600 13px var(--font-serif-cn)}.kb-profile-copy small{overflow:hidden;color:#8b8378;font-size:10px;white-space:nowrap;text-overflow:ellipsis}.kb-missing-tag{color:#b63f2e;font-size:9px;font-weight:700}.kb-chevron{color:#aaa195;font-size:20px}
.kb-experience-panel{display:flex;flex-direction:column;overflow:hidden}.kb-experience-head{display:flex;justify-content:space-between;gap:20px;padding:20px 22px 14px}.kb-experience-head p{margin:7px 0 0;color:#81796e;font-size:11px}.kb-stats{flex:0 0 auto;min-width:84px;padding-left:18px;border-left:1px solid #ded7ca;display:flex;flex-direction:column;justify-content:center}.kb-stats strong{font:600 25px var(--font-serif-cn)}.kb-stats span{color:#8d8579;font-size:9px}.kb-conflict-banner{display:grid;grid-template-columns:auto minmax(0,1fr) auto;align-items:center;gap:10px;margin:0 22px 12px;padding:10px 12px;border:1px solid #edc2b8;border-radius:10px;background:linear-gradient(90deg,#fff1ed,#fff8f4);color:#933425;text-align:left;cursor:pointer}.kb-conflict-mark{width:25px;height:25px}.kb-conflict-banner>span:nth-child(2){display:flex;flex-direction:column;gap:2px}.kb-conflict-banner strong{font-size:11px}.kb-conflict-banner small{color:#b16a5d;font-size:9px}.kb-conflict-link{font-size:10px;font-weight:700}.kb-filters{display:flex;gap:6px;padding:0 22px 13px;overflow-x:auto;border-bottom:1px solid #e1dbd0}.kb-filters button{flex:0 0 auto;padding:6px 10px;border:1px solid transparent;border-radius:8px;background:#efebe3;color:#756e64;font-size:10px;cursor:pointer}.kb-filters button.active{border-color:#292722;background:#292722;color:#fff}.kb-filters button.empty:not(.active){opacity:.5}.kb-stage{position:relative;flex:1;min-height:400px;overflow:auto;background-color:#f7f5ef;background-image:radial-gradient(#d9d3c8 .7px,transparent .7px);background-size:18px 18px}.kb-stage::before{content:"";position:absolute;left:0;top:0;width:1400px;height:1000px;pointer-events:none}.kb-entry-card{position:absolute;width:258px;min-height:194px;box-sizing:border-box;padding:14px 15px 30px;border:1px solid #d9d2c6;border-top:3px solid var(--entry-color);border-radius:12px;background:#fffefa;box-shadow:0 5px 16px rgba(55,47,35,.07);user-select:none;touch-action:none;cursor:grab}.kb-entry-card:active{cursor:grabbing;box-shadow:0 14px 30px rgba(55,47,35,.15)}.kb-entry-meta{display:flex;align-items:center;justify-content:space-between;color:var(--entry-color);font:700 9px var(--font-mono);letter-spacing:.06em}.kb-entry-meta small{color:#a0988c;font:9px var(--font-body);letter-spacing:0}.kb-entry-card h3{margin:15px 0 8px;overflow:hidden;color:#302d28;font:600 15px var(--font-serif-cn);white-space:nowrap;text-overflow:ellipsis}.kb-entry-card p{margin:0;color:#686158;font-size:11px;line-height:1.7;white-space:pre-wrap;display:-webkit-box;-webkit-line-clamp:5;-webkit-box-orient:vertical;overflow:hidden}.kb-edit-hint{position:absolute;right:14px;bottom:11px;color:#a0988d;font-size:9px}.kb-state,.kb-empty{position:sticky;left:0;top:0;width:100%;height:100%;display:grid;place-content:center;justify-items:center;color:#8c8478;font-size:12px;text-align:center}.kb-state.error{color:#ad3d2d}.kb-empty>span{width:42px;height:42px;display:grid;place-items:center;margin-bottom:11px;border:1px solid #d3ccbf;border-radius:12px;background:#fffdfa;font-size:20px}.kb-empty strong{color:#575149;font:600 15px var(--font-serif-cn)}.kb-empty p{max-width:330px;margin:7px 0 14px;line-height:1.6}.kb-empty button{border:1px solid #cfc7bb;border-radius:8px;padding:7px 11px;background:#fff;color:#5f5850;cursor:pointer}
.kb-modal-mask{position:fixed;inset:0;z-index:100;display:grid;place-items:center;padding:24px;background:rgba(30,27,23,.5);backdrop-filter:blur(2px)}.kb-modal{width:min(620px,92vw);max-height:86vh;overflow:auto;box-sizing:border-box;padding:25px;border:1px solid #e1dacd;border-radius:16px;background:#fffdfa;box-shadow:0 25px 70px rgba(0,0,0,.23)}.kb-modal h2{margin:6px 0 4px;font:600 22px var(--font-serif-cn)}.kb-modal-tip{margin:0 0 16px;color:#81796e;font-size:11px}.kb-modal label{display:block;margin:14px 0 6px;color:#70695f;font-size:11px;font-weight:600}.kb-modal textarea,.kb-modal select,.kb-modal input{width:100%;box-sizing:border-box;border:1px solid #d4ccbf;border-radius:9px;background:#faf7f0;padding:12px;color:#292722;font:12px/1.7 var(--font-body);resize:vertical;outline:none}.kb-modal textarea:focus,.kb-modal select:focus,.kb-modal input:focus{border-color:#8e8273;box-shadow:0 0 0 3px rgba(92,79,62,.08)}.kb-modal-actions,.kb-conflict-actions{display:flex;justify-content:flex-end;gap:8px;margin-top:18px;flex-wrap:wrap}.kb-avatar-preview{width:min(560px,92vw);overflow:hidden;border:1px solid #e1dacd;border-radius:16px;background:#fffdfa;box-shadow:0 25px 70px rgba(0,0,0,.25)}.kb-avatar-preview-head{display:flex;align-items:flex-start;justify-content:space-between;padding:20px 22px 14px}.kb-avatar-preview-head h2{margin:5px 0 0;font:600 21px var(--font-serif-cn)}.kb-avatar-preview-stage{height:min(56vh,480px);display:grid;place-items:center;padding:18px;background:#eeeae2;background-image:linear-gradient(45deg,rgba(255,255,255,.42) 25%,transparent 25%,transparent 75%,rgba(255,255,255,.42) 75%),linear-gradient(45deg,rgba(255,255,255,.42) 25%,transparent 25%,transparent 75%,rgba(255,255,255,.42) 75%);background-position:0 0,12px 12px;background-size:24px 24px}.kb-avatar-preview-stage img{display:block;max-width:100%;max-height:100%;object-fit:contain;border-radius:8px;box-shadow:0 8px 28px rgba(37,32,25,.18)}.kb-avatar-preview-actions{display:flex;justify-content:flex-end;gap:8px;padding:14px 22px 18px}.kb-profile-modal{width:min(760px,94vw)}.kb-profile-modal-head{display:flex;align-items:flex-start;justify-content:space-between;gap:20px}.kb-profile-nav{display:flex;align-items:center;gap:8px;margin:16px 0;padding:9px 10px;border:1px solid #e1dbd0;border-radius:10px;background:#f7f3eb}.kb-profile-nav button{border:1px solid #d3ccbf;border-radius:7px;padding:6px 9px;background:#fff;color:#625b52;font-size:10px;cursor:pointer}.kb-profile-nav button:disabled{opacity:.4;cursor:default}.kb-profile-nav span{color:#8b8378;font-size:10px}.kb-profile-nav .add{margin-left:auto;color:#fff;border-color:#33302a;background:#33302a}.kb-profile-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:13px 14px}.kb-profile-field{margin:0!important}.kb-profile-field>span{display:block;margin-bottom:6px}.kb-profile-field:has(textarea){grid-column:1/-1}.kb-profile-modal :deep(.kb-birth-picker .dp-pop){top:auto;bottom:calc(100% + 7px);width:248px;padding:9px;border-radius:9px;box-shadow:4px 4px 0 var(--ink)}.kb-profile-modal :deep(.kb-birth-picker .dp-crumbs){margin-bottom:5px;padding-bottom:5px}.kb-profile-modal :deep(.kb-birth-picker .dp-head){padding-bottom:4px}.kb-profile-modal :deep(.kb-birth-picker .dp-ycell){padding:8px 3px;font-size:12px}.kb-profile-modal :deep(.kb-birth-picker .dp-mcell){padding:8px 3px;font-size:12px}.kb-profile-modal :deep(.kb-birth-picker .dp-weekrow){margin-top:3px}.kb-profile-modal :deep(.kb-birth-picker .dp-weekcell){padding:3px 0;font-size:9px}.kb-profile-modal :deep(.kb-birth-picker .dp-cell){padding:5px 0;font-size:11px}.kb-profile-modal :deep(.kb-birth-picker .dp-foot){margin-top:5px;padding-top:6px}.kb-profile-modal :deep(.kb-birth-picker .dp-foot-btn){padding:4px 7px;font-size:10px}.kb-conflicts{width:min(940px,94vw)}.kb-conflict-head{display:flex;justify-content:space-between;align-items:start}.kb-close{border:0;background:none;color:#81796d;font-size:27px;cursor:pointer}.kb-conflict{padding:18px 0;border-top:1px solid #e5ded3}.kb-conflict-source{color:#b34430;font-size:10px}.kb-compare{display:grid;grid-template-columns:1fr 1fr;gap:10px}.kb-compare>div{padding:14px;border:1px solid #e5dfd4;border-radius:10px;background:#f8f5ee}.kb-compare strong{font-size:11px}.kb-compare p{margin-bottom:0;color:#5e584f;font-size:11px;line-height:1.65;white-space:pre-wrap}.kb-conflict-actions button{border:1px solid #cfc7ba;border-radius:8px;padding:8px 11px;background:#fff;color:#4e4941;font-size:10px;cursor:pointer}.kb-conflict-actions .merge{border-color:#2e2b26;background:#2e2b26;color:#fff}.kb-conflict-actions .link{border-color:transparent;background:transparent;text-decoration:underline}.kb-toast{position:fixed;left:50%;bottom:28px;z-index:150;transform:translateX(-50%);padding:10px 18px;border-radius:9px;background:#292722;color:#fff;font-size:11px}

/* 与全站“暖纸张”主题保持一致：背景 → 面板 → 卡片形成三层纸色。 */
.kb-page{background:var(--bg);color:var(--ink)}
.kb-head{border-color:var(--line-soft);background:var(--paper)}
.kb-profile-panel,.kb-experience-panel{border-color:var(--line-soft);background:var(--paper)}
.kb-profile-card{border-color:var(--line-soft);background:var(--bg)}
.kb-profile-card.missing{background:var(--paper);border-color:rgba(230,74,31,.34)}
.kb-profile-icon,.kb-avatar,.kb-filters button{background:var(--paper-warm)}
.kb-stage{background-color:var(--bg-deep);background-image:radial-gradient(var(--line) .7px,transparent .7px)}
.kb-entry-card{border-color:var(--line);background:var(--paper)}
.kb-empty>span,.kb-empty button,.kb-back,.kb-secondary{background:var(--paper);border-color:var(--line)}
.kb-modal,.kb-avatar-preview{border-color:var(--line-soft);background:var(--paper)}
.kb-modal textarea,.kb-modal select,.kb-modal input,.kb-profile-nav{border-color:var(--line-soft);background:var(--bg)}
.kb-profile-nav button,.kb-compare>div,.kb-conflict-actions button{border-color:var(--line-soft);background:var(--paper)}
.kb-avatar-preview-stage{background-color:var(--bg-deep);background-image:linear-gradient(45deg,rgba(245,240,232,.5) 25%,transparent 25%,transparent 75%,rgba(245,240,232,.5) 75%),linear-gradient(45deg,rgba(245,240,232,.5) 25%,transparent 25%,transparent 75%,rgba(245,240,232,.5) 75%)}
.kb-entry-actions{align-items:center}.kb-action-spacer{flex:1}.kb-delete-button{border:1px solid rgba(190,58,39,.35);border-radius:9px;padding:9px 13px;background:transparent;color:#ad3d2d;cursor:pointer}.kb-delete-button:hover{background:rgba(230,74,31,.08);border-color:#ad3d2d}.kb-delete-confirm{display:grid;grid-template-columns:minmax(0,1fr) auto auto;align-items:center;gap:8px;margin-top:18px;padding:11px 12px;border:1px solid rgba(190,58,39,.3);border-radius:10px;background:rgba(230,74,31,.07)}.kb-delete-confirm>div{display:flex;min-width:0;flex-direction:column;gap:2px}.kb-delete-confirm strong{color:#8f3024;font-size:11px}.kb-delete-confirm span{color:#9a6259;font-size:9px}.kb-delete-confirm button{border:1px solid var(--line);border-radius:8px;padding:7px 10px;background:var(--paper);color:var(--muted);font-size:10px;cursor:pointer}.kb-delete-confirm button.danger{border-color:#ad3d2d;background:#ad3d2d;color:#fff}.kb-delete-confirm button:disabled{opacity:.5;cursor:wait}
@media(max-width:900px){.kb-head{grid-template-columns:1fr auto}.kb-heading{grid-column:1/-1;grid-row:1}.kb-back{grid-row:2}.kb-actions{grid-row:2;justify-self:end}.kb-layout{height:auto;grid-template-columns:1fr}.kb-profile-panel{overflow:visible}.kb-experience-panel{min-height:640px}.kb-profile-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:620px){.kb-head{padding:14px}.kb-layout{padding:10px}.kb-actions .kb-secondary{display:none}.kb-profile-list,.kb-profile-form{grid-template-columns:1fr}.kb-profile-field:has(textarea){grid-column:auto}.kb-profile-nav{flex-wrap:wrap}.kb-profile-nav .add{margin-left:0}.kb-experience-head{padding:17px 15px 12px}.kb-filters{padding-inline:15px}.kb-conflict-banner{margin-inline:15px}.kb-conflict-link{display:none}.kb-compare{grid-template-columns:1fr}}
@media(max-width:620px){.kb-delete-confirm{grid-template-columns:1fr 1fr}.kb-delete-confirm>div{grid-column:1/-1}.kb-entry-actions{align-items:stretch}.kb-action-spacer{display:none}}
</style>
