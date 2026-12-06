<script setup lang="ts">
/**
 * ApplicationPackPanel — 投递专区「岗位网申包」tab（§阶段8）
 *
 * 按匹配分组展示用户的所有 ApplicationPack，支持：
 *   - 左侧匹配卡片：按匹配（公司 / 岗位）分组，每个匹配显示版本数 + 最新状态
 *   - 右侧版本切换：同一匹配下多个网申包按版本（首版/迭代V2…）tab 切换
 *   - 选中展开：8 类信息源的字段级查看与一键复制
 *   - 状态轮询：GENERATING 的包轮询 latest 直到 DONE/FAILED
 *   - 失败重试入口；DONE 状态提供「前往该次匹配」跳回匹配对话
 *
 * 数据来源：
 *   GET /api/v1/application-packs              跨匹配列表
 *   GET /api/v1/application-packs/{id}        单包详情
 *   POST /job-matchings/{id}/application-packs/regenerate  重新生成
 */
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import axios from 'axios'
import PanelShell from './PanelShell.vue'

// ====== 类型（与后端 schemas/application_pack.py 对齐） ======
interface BasicBlock {
  name?: string
  gender?: string
  birth?: string
  phone?: string
  email?: string
  location?: string
  hukou?: string
  politics?: string
  nationality?: string
  hometown?: string
  [k: string]: string | undefined
}
interface EducationItem {
  school?: string
  degree?: string
  major?: string
  major_courses?: string
  start?: string
  end?: string
  gpa?: string
  [k: string]: string | undefined
}
interface ExperienceItem {
  company?: string
  title?: string
  start?: string
  end?: string
  desc?: string
  type?: 'work' | 'project' | 'internship'
  [k: string]: string | undefined
}
interface SocialItem {
  platform?: string
  account?: string
  url?: string
  [k: string]: string | undefined
}
interface ExtraField {
  label: string
  value: string
}
interface ApplicationPackData {
  basic: BasicBlock
  education: EducationItem[]
  awards: string
  socials: SocialItem[]
  experience: ExperienceItem[]
  self_evaluation: string
  /** 方式A LLM 从截图识别到的额外字段（如「期望薪资」「求职意向」等）。 */
  extra_fields: ExtraField[]
}
interface ApplicationPackListItem {
  id: string
  job_matching_id: string
  version_label: string
  status: 'PENDING' | 'GENERATING' | 'PENDING_FILLING' | 'DONE' | 'FAILED'
  created_at: string
  updated_at: string
  company_name?: string | null
  position_title?: string | null
  /** 生成方式：auto=自动生成 / screenshots=上传截图识别。 */
  generation_method?: 'auto' | 'screenshots'
}
interface ApplicationPackRead extends ApplicationPackListItem {
  user_id: string
  resume_id: string
  resume_version_id?: string | null
  pack: ApplicationPackData
  error_message?: string | null
  /** 方式A 上传的截图 OSS keys（方式B 为 null）。 */
  screenshot_keys?: string[] | null
}

// ====== 列表加载 ======
const packs = ref<ApplicationPackListItem[]>([])
const loading = ref(false)
const loadError = ref('')
const selectedJobMatchingId = ref<string | null>(null)
const selectedPackId = ref<string | null>(null)
const selectedPack = ref<ApplicationPackRead | null>(null)
const loadingDetail = ref(false)

const route = useRoute()
const router = useRouter()

/** 返回匹配功能区（简历工作台 → 简历库）。 */
function goBackToMatching() {
  router.push({ name: 'workspace-resume' })
}

/** 从 route.query 解析预选参数（packId 优先于 jobMatchingId）。 */
function resolveInitialSelection(): { packId: string | null; jmId: string | null } {
  const packId = typeof route.query.packId === 'string' ? route.query.packId : null
  const jmId = typeof route.query.jobMatchingId === 'string' ? route.query.jobMatchingId : null
  return { packId, jmId }
}

/** 按匹配（job_matching_id）聚合的分组结构。 */
interface PackGroup {
  job_matching_id: string
  company_name: string
  position_title: string
  /** 该匹配下所有网申包，按 created_at 倒序（最新在最前）。 */
  packs: ApplicationPackListItem[]
  /** 最新版本（packs[0]）。 */
  latest: ApplicationPackListItem
  count: number
}

/** 按匹配分组的列表（左侧匹配卡片渲染用）。组按最新 updated_at 倒序。 */
const groups = computed<PackGroup[]>(() => {
  const map = new Map<string, PackGroup>()
  for (const p of packs.value) {
    if (!map.has(p.job_matching_id)) {
      map.set(p.job_matching_id, {
        job_matching_id: p.job_matching_id,
        company_name: p.company_name || '未命名公司',
        position_title: p.position_title || '未命名岗位',
        packs: [],
        latest: p,
        count: 0,
      })
    }
    const g = map.get(p.job_matching_id)!
    g.packs.push(p)
    g.count += 1
  }
  for (const g of map.values()) {
    g.packs.sort(
      (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime(),
    )
    g.latest = g.packs[0]
  }
  return Array.from(map.values()).sort(
    (a, b) => new Date(b.latest.updated_at).getTime() - new Date(a.latest.updated_at).getTime(),
  )
})

/** 当前选中匹配组的版本列表（右侧版本 tab 渲染用）。 */
const currentGroupPacks = computed<ApplicationPackListItem[]>(() => {
  if (!selectedJobMatchingId.value) return []
  return groups.value.find((g) => g.job_matching_id === selectedJobMatchingId.value)?.packs ?? []
})

/** 当前选中的版本列表项（detail-head 展示标题/状态/版本/时间，不依赖详情加载）。 */
const selectedPackListItem = computed<ApplicationPackListItem | null>(() => {
  if (!selectedPackId.value) return null
  return currentGroupPacks.value.find((p) => p.id === selectedPackId.value) ?? null
})

async function loadPacks(opts?: { fromRoute?: boolean }) {
  loading.value = true
  loadError.value = ''
  try {
    const { data } = await axios.get<ApplicationPackListItem[]>(
      '/api/v1/application-packs',
    )
    packs.value = Array.isArray(data) ? data : []
    // 选中逻辑：带 fromRoute 标记或初始无选中时尝试按路由参数预选
    const needSelect = opts?.fromRoute || !selectedJobMatchingId.value
    if (needSelect && packs.value.length > 0) {
      await nextTick()
      const { packId, jmId } = resolveInitialSelection()
      let handled = false
      // 优先级1：按 packId 直接选中（连带选中所属 group）
      if (packId) {
        const found = packs.value.find((p) => p.id === packId)
        if (found) {
          if (selectedJobMatchingId.value !== found.job_matching_id) {
            selectedJobMatchingId.value = found.job_matching_id
            await nextTick()
          }
          await selectPack(found.id)
          handled = true
        }
      }
      // 优先级2：按 jobMatchingId 选中该组最新包
      if (!handled && jmId) {
        const g = groups.value.find((x) => x.job_matching_id === jmId)
        if (g && g.packs.length > 0) {
          await selectGroup(g.job_matching_id)
          handled = true
        }
      }
      // 兜底：默认选中第一个匹配组的最新版本
      if (!handled && groups.value.length > 0 && !selectedJobMatchingId.value) {
        await selectGroup(groups.value[0].job_matching_id)
      }
    }
  } catch (e: unknown) {
    loadError.value = extractMessage(e, '加载网申包列表失败')
  } finally {
    loading.value = false
  }
}

// ====== 选中匹配组 / 版本 ======
async function selectGroup(jmId: string) {
  if (selectedJobMatchingId.value === jmId) return
  selectedJobMatchingId.value = jmId
  // 默认选最新版本
  const g = groups.value.find((x) => x.job_matching_id === jmId)
  if (g && g.packs.length > 0) {
    await selectPack(g.packs[0].id)
  }
}

async function selectPack(id: string) {
  if (selectedPackId.value === id && selectedPack.value) return
  selectedPackId.value = id
  selectedPack.value = null
  loadingDetail.value = true
  try {
    const { data } = await axios.get<ApplicationPackRead>(
      `/api/v1/application-packs/${id}`,
    )
    selectedPack.value = data
  } catch (e: unknown) {
    loadError.value = extractMessage(e, '加载网申包详情失败')
  } finally {
    loadingDetail.value = false
  }
}

// ====== 复制 ======
const toast = ref('')
let toastTimer: number | undefined
function showToast(text: string) {
  toast.value = text
  if (toastTimer) window.clearTimeout(toastTimer)
  toastTimer = window.setTimeout(() => (toast.value = ''), 1600)
}

async function copyValue(val: string, label: string) {
  if (!val) {
    showToast(`${label}为空`)
    return
  }
  try {
    await navigator.clipboard.writeText(val)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = val
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  showToast(`已复制：${label}`)
}

async function copySection(title: string, items: { label: string; value: string }[]) {
  const lines = items.filter((it) => it.value).map((it) => `${it.label}：${it.value}`)
  if (!lines.length) {
    showToast(`${title}为空`)
    return
  }
  const text = lines.join('\n')
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  showToast(`已复制${title}（${lines.length} 项）`)
}

// ====== 重新生成（失败重试） ======
const regeneratingIds = ref<Set<string>>(new Set())

async function regenerate(pack: ApplicationPackListItem) {
  if (regeneratingIds.value.has(pack.id)) return
  regeneratingIds.value = new Set(regeneratingIds.value).add(pack.id)
  try {
    await axios.post(
      `/api/v1/job-matchings/${pack.job_matching_id}/application-packs/regenerate`,
      {},
    )
    showToast('已开始重新生成，几秒后自动更新')
    // 重新拉列表 + 选中该匹配组下最新包
    await loadPacks()
    const g = groups.value.find((x) => x.job_matching_id === pack.job_matching_id)
    if (g && g.packs.length > 0) {
      const fresh = g.packs[0]
      await nextTick()
      await selectPack(fresh.id)
      if (fresh.status === 'PENDING' || fresh.status === 'GENERATING') {
        pollPack(fresh.id)
      }
    }
  } catch (e: unknown) {
    showToast(extractMessage(e, '重新生成失败'))
  } finally {
    const next = new Set(regeneratingIds.value)
    next.delete(pack.id)
    regeneratingIds.value = next
  }
}

// ====== 状态轮询（GENERATING 的包） ======
let pollTimer: ReturnType<typeof setTimeout> | null = null

function cancelPoll() {
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

async function pollPack(packId: string) {
  cancelPoll()
  pollTimer = setTimeout(async () => {
    try {
      const { data } = await axios.get<ApplicationPackRead>(
        `/api/v1/application-packs/${packId}`,
      )
      // 更新列表中对应项的状态
      const idx = packs.value.findIndex((p) => p.id === packId)
      if (idx >= 0) {
        const list = [...packs.value]
        list[idx] = {
          ...list[idx],
          status: data.status,
          updated_at: data.updated_at,
        }
        packs.value = list
      }
      // 若是当前选中的包，同步更新详情
      if (selectedPackId.value === packId) {
        selectedPack.value = data
      }
      if (data.status === 'PENDING' || data.status === 'GENERATING') {
        pollPack(packId) // 继续轮询
      }
      // PENDING_FILLING / DONE / FAILED 终止轮询
    } catch {
      // 网络错误 → 继续轮询
      pollPack(packId)
    }
  }, 2500)
}

/** 列表中是否有 GENERATING 状态的包（启动 / 终止轮询）。
 *  注意：PENDING_FILLING 不算生成中（等用户补充，不轮询）。 */
const hasGenerating = computed(() =>
  packs.value.some((p) => p.status === 'PENDING' || p.status === 'GENERATING'),
)

watch(hasGenerating, (gen) => {
  if (gen) {
    const genPack = packs.value.find(
      (p) => p.status === 'PENDING' || p.status === 'GENERATING',
    )
    if (genPack) pollPack(genPack.id)
  } else {
    cancelPoll()
  }
})

// ====== 字段聚合：把 pack.pack_json 各 block 展开成可复制的字段组 ======
const BASIC_FIELDS: { key: string; label: string }[] = [
  { key: 'name', label: '姓名' },
  { key: 'gender', label: '性别' },
  { key: 'phone', label: '手机' },
  { key: 'email', label: '邮箱' },
  { key: 'birth', label: '出生日期' },
  { key: 'location', label: '所在地点' },
  { key: 'hometown', label: '家乡' },
  { key: 'nationality', label: '国籍' },
  { key: 'hukou', label: '户口' },
  { key: 'politics', label: '政治面貌' },
]

const EDUCATION_FIELDS: { key: string; label: string; multiline?: boolean }[] = [
  { key: 'school', label: '学校' },
  { key: 'degree', label: '学历' },
  { key: 'major', label: '专业' },
  { key: 'major_courses', label: '主修课程', multiline: true },
  { key: 'start', label: '开始时间' },
  { key: 'end', label: '结束时间' },
  { key: 'gpa', label: 'GPA' },
]

const EXPERIENCE_FIELDS: { key: string; label: string }[] = [
  { key: 'company', label: '公司/单位' },
  { key: 'title', label: '职位' },
  { key: 'start', label: '开始时间' },
  { key: 'end', label: '结束时间' },
  { key: 'desc', label: '描述' },
]

const SOCIAL_FIELDS: { key: string; label: string }[] = [
  { key: 'platform', label: '平台' },
  { key: 'account', label: '账号' },
  { key: 'url', label: '链接' },
]

const EXP_TYPE_LABEL: Record<string, string> = {
  work: '工作经历',
  project: '项目经历',
  internship: '实习经历',
}

/** 按类型分组 experience（work / project / internship）。 */
const groupedExperiences = computed(() => {
  const exps = selectedPack.value?.pack?.experience || []
  const groups: { type: string; label: string; items: ExperienceItem[] }[] = []
  for (const t of ['work', 'project', 'internship']) {
    const items = exps.filter((e) => (e.type || 'work') === t)
    if (items.length) {
      groups.push({ type: t, label: EXP_TYPE_LABEL[t] || t, items })
    }
  }
  return groups
})

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', {
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
    })
  } catch {
    return ''
  }
}

function statusTagClass(s: ApplicationPackListItem['status']): string {
  switch (s) {
    case 'DONE':
      return 'appp-tag-done'
    case 'FAILED':
      return 'appp-tag-fail'
    case 'PENDING':
    case 'GENERATING':
      return 'appp-tag-gen'
    case 'PENDING_FILLING':
      return 'appp-tag-filling'
    default:
      return 'appp-tag-idle'
  }
}

function statusLabel(s: ApplicationPackListItem['status']): string {
  switch (s) {
    case 'DONE':
      return '已生成'
    case 'FAILED':
      return '失败'
    case 'PENDING':
      return '排队中'
    case 'GENERATING':
      return '生成中'
    case 'PENDING_FILLING':
      return '待补充'
    default:
      return s
  }
}

/** 版本 tab 状态点颜色类。 */
function statusDotClass(s: ApplicationPackListItem['status']): string {
  switch (s) {
    case 'DONE':
      return 'dot-done'
    case 'FAILED':
      return 'dot-fail'
    case 'PENDING':
    case 'GENERATING':
      return 'dot-gen'
    case 'PENDING_FILLING':
      return 'dot-filling'
    default:
      return 'dot-idle'
  }
}

/** 生成方式 tag 文案。 */
function methodLabel(m?: 'auto' | 'screenshots'): string {
  switch (m) {
    case 'screenshots':
      return '截图识别'
    case 'auto':
      return '自动生成'
    default:
      return ''
  }
}

// ====== 工具 ======
function extractMessage(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { message?: string } } }
    return err.response?.data?.message ?? fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}

// ====== 初始化 ======
loadPacks({ fromRoute: true })

// 监听路由参数变化（从外部页面跳转带过来的预选参数）
watch(
  () => [route.query.packId, route.query.jobMatchingId],
  ([packId, jmId]) => {
    if (!packId && !jmId) return
    // 若列表已加载好则直接选中；否则下一次 loadPacks 的 fromRoute 会处理
    if (packs.value.length > 0) {
      const id = typeof packId === 'string' ? packId : null
      const jid = typeof jmId === 'string' ? jmId : null
      if (id) {
        const found = packs.value.find((p) => p.id === id)
        if (found) {
          if (selectedJobMatchingId.value !== found.job_matching_id) {
            selectedJobMatchingId.value = found.job_matching_id
            nextTick().then(() => selectPack(found.id))
          } else {
            selectPack(found.id)
          }
          return
        }
      }
      if (jid) {
        const g = groups.value.find((x) => x.job_matching_id === jid)
        if (g && g.packs.length > 0) {
          selectGroup(g.job_matching_id)
        }
      }
    } else if (!loading.value) {
      loadPacks({ fromRoute: true })
    }
  },
)

onBeforeUnmount(() => {
  cancelPoll()
  if (toastTimer) window.clearTimeout(toastTimer)
})
</script>

<template>
  <PanelShell :hide-header="true" :body-fill="true">
    <div class="appp-root">
      <!-- 顶部工具栏 -->
      <div class="appp-bar">
        <div class="appp-bar-left">
          <h2 class="appp-bar-title">岗位网申包</h2>
          <span class="appp-bar-stat">
            {{ groups.length }} 个匹配 · {{ packs.length }} 个包
          </span>
        </div>
        <div class="appp-bar-right">
          <button
            class="appp-chip"
            type="button"
            title="返回匹配功能区（简历工作台 → 简历库）"
            @click="goBackToMatching"
          >
            ← 返回匹配功能区
          </button>
          <button class="appp-chip" type="button" @click="() => loadPacks()" :disabled="loading">
            {{ loading ? '刷新中…' : '刷新' }}
          </button>
        </div>
      </div>

      <!-- 加载中 -->
      <div v-if="loading && packs.length === 0" class="appp-loading">加载中…</div>

      <!-- 错误 -->
      <div v-else-if="loadError && packs.length === 0" class="appp-error">
        <p>{{ loadError }}</p>
        <button class="appp-chip" @click="() => loadPacks()">重试</button>
      </div>

      <!-- 空状态 -->
      <div v-else-if="packs.length === 0" class="appp-empty">
        <p>尚未生成任何岗位网申包。</p>
        <p class="appp-empty-sub">
          在「简历专区 → 岗位匹配」中生成适配简历后，可按需生成对应岗位的网申包，并在此查看与一键复制。
        </p>
      </div>

      <!-- 主体：左侧匹配卡片 + 右侧版本切换/详情 -->
      <div v-else class="appp-body">
        <!-- 左侧：匹配卡片列表 -->
        <aside class="appp-list">
          <button
            v-for="g in groups"
            :key="g.job_matching_id"
            type="button"
            class="appp-item"
            :class="{ active: selectedJobMatchingId === g.job_matching_id }"
            @click="selectGroup(g.job_matching_id)"
          >
            <div class="appp-item-head">
              <span class="appp-item-company">
                {{ g.company_name }}
              </span>
              <span class="appp-item-tag" :class="statusTagClass(g.latest.status)">
                {{ statusLabel(g.latest.status) }}
              </span>
            </div>
            <div class="appp-item-position">
              {{ g.position_title }}
            </div>
            <div class="appp-item-meta">
              <span class="appp-item-count">{{ g.count }} 版</span>
              <span class="appp-item-time">{{ formatTime(g.latest.updated_at) }}</span>
            </div>
          </button>
        </aside>

        <!-- 右侧：版本切换 / 详情 -->
        <section class="appp-detail">
          <!-- 未选中匹配 -->
          <div v-if="!selectedJobMatchingId" class="appp-detail-empty">
            <p>← 选择左侧的匹配查看网申包</p>
          </div>

          <template v-else>
            <!-- detail-head（从列表项数据展示，不依赖详情加载） -->
            <header v-if="selectedPackListItem" class="appp-detail-head">
              <div class="appp-detail-titles">
                <h3 class="appp-detail-title">
                  {{ selectedPackListItem.company_name || '未命名公司' }} ·
                  {{ selectedPackListItem.position_title || '未命名岗位' }}
                </h3>
                <p class="appp-detail-sub">
                  <span class="appp-item-tag" :class="statusTagClass(selectedPackListItem.status)">
                    {{ statusLabel(selectedPackListItem.status) }}
                  </span>
                  <span
                    v-if="selectedPackListItem.generation_method"
                    class="appp-item-tag appp-tag-method"
                    :class="selectedPackListItem.generation_method === 'screenshots' ? 'appp-tag-method-scr' : 'appp-tag-method-auto'"
                  >{{ methodLabel(selectedPackListItem.generation_method) }}</span>
                  <span class="appp-detail-version">{{ selectedPackListItem.version_label }}</span>
                  <span class="appp-detail-time">更新于 {{ formatTime(selectedPackListItem.updated_at) }}</span>
                </p>
              </div>
              <div class="appp-detail-actions">
                <!-- FAILED：重新生成 -->
                <button
                  v-if="selectedPackListItem.status === 'FAILED'"
                  class="appp-chip appp-chip-primary"
                  type="button"
                  :disabled="regeneratingIds.has(selectedPackListItem.id)"
                  @click="regenerate(selectedPackListItem!)"
                >
                  {{ regeneratingIds.has(selectedPackListItem.id) ? '生成中…' : '重新生成' }}
                </button>
              </div>
            </header>

            <!-- 版本 tab 栏（>1 版本时显示） -->
            <div v-if="currentGroupPacks.length > 1" class="appp-version-tabs">
              <button
                v-for="p in currentGroupPacks"
                :key="p.id"
                type="button"
                class="appp-version-tab"
                :class="{ active: selectedPackId === p.id }"
                @click="selectPack(p.id)"
              >
                <span class="appp-version-dot" :class="statusDotClass(p.status)"></span>
                <span>{{ p.version_label }}</span>
              </button>
            </div>

            <!-- 加载中 -->
            <div v-if="loadingDetail" class="appp-detail-loading">加载中…</div>

            <!-- 详情内容 -->
            <template v-else-if="selectedPack">
              <!-- 失败提示 -->
              <div v-if="selectedPack.status === 'FAILED'" class="appp-detail-fail">
                <p>{{ selectedPack.error_message || '生成失败，请重新生成' }}</p>
              </div>

              <!-- 生成中提示 -->
              <div
                v-else-if="selectedPack.status === 'PENDING' || selectedPack.status === 'GENERATING'"
                class="appp-detail-gen"
              >
                <div class="appp-spinner"></div>
                <p>正在生成网申包…</p>
              </div>

              <!-- 待补充提示（方式A 识别完成，等用户在 MatchingPanel 卡片补充） -->
              <div
                v-else-if="selectedPack.status === 'PENDING_FILLING'"
                class="appp-detail-filling"
              >
                <p class="appp-detail-filling-title">网申包待补充</p>
                <p class="appp-detail-filling-sub">
                  系统已通过截图识别 + 主库合并生成初版网申包，存在部分缺失字段。
                  请到「简历专区 → 岗位匹配」的对话消息流中补充对应字段后确认生成。
                </p>
                <p v-if="selectedPack.pack?.extra_fields?.length" class="appp-detail-filling-meta">
                  截图已识别到 {{ selectedPack.pack.extra_fields.length }} 个额外字段（见下方）。
                </p>

                <!-- 待补充状态：展示截图识别到的额外字段（只读，引导用户回到对话补充） -->
                <div
                  v-if="selectedPack.pack?.extra_fields?.length"
                  class="appp-section appp-section--full appp-section-extra appp-section-extra-preview"
                >
                  <div class="appp-section-head">
                    <span class="appp-section-icon">▦</span>
                    <span class="appp-section-title">
                      截图识别字段（{{ selectedPack.pack.extra_fields.length }}）
                    </span>
                  </div>
                  <div class="appp-fields">
                    <div
                      v-for="(e, i) in selectedPack.pack.extra_fields"
                      :key="`extra-fill-${i}`"
                      class="appp-field"
                      :class="{ empty: !e.value }"
                    >
                      <span class="appp-field-label">{{ e.label || `字段 ${i + 1}` }}</span>
                      <span class="appp-field-value">{{ e.value || '—' }}</span>
                    </div>
                  </div>
                </div>
              </div>

              <!-- 8 类信息源：DONE 状态展示 -->
              <div v-else class="appp-sections">
                <!-- 基本信息 -->
                <div class="appp-section">
                  <div class="appp-section-head">
                    <span class="appp-section-icon">◉</span>
                    <span class="appp-section-title">基本信息</span>
                    <button
                      class="appp-copy-section"
                      type="button"
                      @click="copySection('基本信息', BASIC_FIELDS.map((f) => ({ label: f.label, value: String(selectedPack?.pack?.basic?.[f.key] || '') })))"
                    >复制全部</button>
                  </div>
                  <div class="appp-fields">
                    <div
                      v-for="f in BASIC_FIELDS"
                      :key="f.key"
                      class="appp-field"
                      :class="{ empty: !selectedPack.pack?.basic?.[f.key] }"
                    >
                      <span class="appp-field-label">{{ f.label }}</span>
                      <span class="appp-field-value">{{ selectedPack.pack?.basic?.[f.key] || '—' }}</span>
                      <button
                        v-if="selectedPack.pack?.basic?.[f.key]"
                        class="appp-field-copy"
                        type="button"
                        :aria-label="`复制${f.label}`"
                        @click="copyValue(String(selectedPack.pack?.basic?.[f.key]), f.label)"
                      >⧉</button>
                    </div>
                  </div>
                </div>

                <!-- 截图识别到的其他字段（DONE 状态展示，方式A 专用） -->
                <div
                  v-if="selectedPack.pack?.extra_fields?.length"
                  class="appp-section appp-section--full appp-section-extra"
                >
                  <div class="appp-section-head">
                    <span class="appp-section-icon">▦</span>
                    <span class="appp-section-title">
                      截图识别字段（{{ selectedPack.pack.extra_fields.length }}）
                    </span>
                    <button
                      class="appp-copy-section"
                      type="button"
                      @click="copySection('截图识别字段', selectedPack.pack.extra_fields.map((e) => ({ label: e.label, value: e.value })))"
                    >复制全部</button>
                  </div>
                  <div class="appp-fields">
                    <div
                      v-for="(e, i) in selectedPack.pack.extra_fields"
                      :key="`extra-${i}`"
                      class="appp-field"
                      :class="{ empty: !e.value }"
                    >
                      <span class="appp-field-label">{{ e.label || `字段 ${i + 1}` }}</span>
                      <span class="appp-field-value">{{ e.value || '—' }}</span>
                      <button
                        v-if="e.value"
                        class="appp-field-copy"
                        type="button"
                        :aria-label="`复制${e.label}`"
                        @click="copyValue(e.value, e.label)"
                      >⧉</button>
                    </div>
                  </div>
                </div>

                <!-- 教育经历 -->
                <div v-if="selectedPack.pack?.education?.length" class="appp-section">
                  <div class="appp-section-head">
                    <span class="appp-section-icon">◆</span>
                    <span class="appp-section-title">教育经历</span>
                  </div>
                  <div
                    v-for="(edu, i) in selectedPack.pack.education"
                    :key="`edu-${i}`"
                    class="appp-subsection"
                  >
                    <div class="appp-subsection-head">
                      <span class="appp-subsection-title">{{ edu.school || `教育经历 ${i + 1}` }}</span>
                      <button
                        class="appp-copy-section"
                        type="button"
                        @click="copySection('教育经历', EDUCATION_FIELDS.map((f) => ({ label: f.label, value: String(edu?.[f.key] || '') })))"
                      >复制全部</button>
                    </div>
                    <div class="appp-fields">
                      <div
                        v-for="f in EDUCATION_FIELDS"
                        :key="f.key"
                        class="appp-field"
                        :class="{ empty: !edu?.[f.key] }"
                      >
                        <span class="appp-field-label">{{ f.label }}</span>
                        <span class="appp-field-value">{{ edu?.[f.key] || '—' }}</span>
                        <button
                          v-if="edu?.[f.key]"
                          class="appp-field-copy"
                          type="button"
                          :aria-label="`复制${f.label}`"
                          @click="copyValue(String(edu?.[f.key]), f.label)"
                        >⧉</button>
                      </div>
                    </div>
                  </div>
                </div>

                <!-- 经历分组（work / project / internship） -->
                <div
                  v-for="g in groupedExperiences"
                  :key="g.type"
                  class="appp-section appp-section--full"
                >
                  <div class="appp-section-head">
                    <span class="appp-section-icon">▸</span>
                    <span class="appp-section-title">{{ g.label }}（{{ g.items.length }}）</span>
                  </div>
                  <div
                    v-for="(exp, i) in g.items"
                    :key="`${g.type}-${i}`"
                    class="appp-subsection"
                  >
                    <div class="appp-subsection-head">
                      <span class="appp-subsection-title">
                        {{ exp.company || `${g.label} ${i + 1}` }}
                        <span v-if="exp.title" class="appp-subsection-sub"> · {{ exp.title }}</span>
                      </span>
                      <button
                        class="appp-copy-section"
                        type="button"
                        @click="copySection(g.label, EXPERIENCE_FIELDS.map((f) => ({ label: f.label, value: String(exp?.[f.key] || '') })))"
                      >复制全部</button>
                    </div>
                    <div class="appp-fields">
                      <div
                        v-for="f in EXPERIENCE_FIELDS"
                        :key="f.key"
                        class="appp-field"
                        :class="{ empty: !exp?.[f.key], multiline: f.key === 'desc' }"
                      >
                        <span class="appp-field-label">{{ f.label }}</span>
                        <span class="appp-field-value">{{ exp?.[f.key] || '—' }}</span>
                        <button
                          v-if="exp?.[f.key]"
                          class="appp-field-copy"
                          type="button"
                          :aria-label="`复制${f.label}`"
                          @click="copyValue(String(exp?.[f.key]), f.label)"
                        >⧉</button>
                      </div>
                    </div>
                  </div>
                </div>

                <!-- 个人奖项 -->
              <div class="appp-section appp-section--full">
                <div class="appp-section-head">
                  <span class="appp-section-icon">★</span>
                    <span class="appp-section-title">个人奖项</span>
                    <button
                      v-if="selectedPack.pack?.awards"
                      class="appp-copy-section"
                      type="button"
                      @click="copyValue(String(selectedPack.pack?.awards || ''), '个人奖项')"
                    >复制</button>
                  </div>
                  <div class="appp-fields">
                    <div class="appp-field multiline" :class="{ empty: !selectedPack.pack?.awards }">
                      <span class="appp-field-value">{{ selectedPack.pack?.awards || '—' }}</span>
                    </div>
                  </div>
                </div>

                <!-- 社交账号 -->
                <div v-if="selectedPack.pack?.socials?.length" class="appp-section">
                  <div class="appp-section-head">
                    <span class="appp-section-icon">◍</span>
                    <span class="appp-section-title">社交账号（{{ selectedPack.pack.socials.length }}）</span>
                  </div>
                  <div
                    v-for="(s, i) in selectedPack.pack.socials"
                    :key="`soc-${i}`"
                    class="appp-subsection"
                  >
                    <div class="appp-subsection-head">
                      <span class="appp-subsection-title">{{ s.platform || `社交账号 ${i + 1}` }}</span>
                      <button
                        class="appp-copy-section"
                        type="button"
                        @click="copySection('社交账号', SOCIAL_FIELDS.map((f) => ({ label: f.label, value: String(s?.[f.key] || '') })))"
                      >复制全部</button>
                    </div>
                    <div class="appp-fields">
                      <div
                        v-for="f in SOCIAL_FIELDS"
                        :key="f.key"
                        class="appp-field"
                        :class="{ empty: !s?.[f.key] }"
                      >
                        <span class="appp-field-label">{{ f.label }}</span>
                        <span class="appp-field-value">{{ s?.[f.key] || '—' }}</span>
                        <button
                          v-if="s?.[f.key]"
                          class="appp-field-copy"
                          type="button"
                          :aria-label="`复制${f.label}`"
                          @click="copyValue(String(s?.[f.key]), f.label)"
                        >⧉</button>
                      </div>
                    </div>
                  </div>
                </div>

                <!-- 自我评价 -->
              <div class="appp-section appp-section--full">
                <div class="appp-section-head">
                  <span class="appp-section-icon">◇</span>
                    <span class="appp-section-title">自我评价</span>
                    <button
                      v-if="selectedPack.pack?.self_evaluation"
                      class="appp-copy-section"
                      type="button"
                      @click="copyValue(String(selectedPack.pack?.self_evaluation || ''), '自我评价')"
                    >复制</button>
                  </div>
                  <div class="appp-fields">
                    <div class="appp-field multiline" :class="{ empty: !selectedPack.pack?.self_evaluation }">
                      <span class="appp-field-value">{{ selectedPack.pack?.self_evaluation || '—' }}</span>
                    </div>
                  </div>
                </div>
              </div>
            </template>
          </template>
        </section>
      </div>

      <!-- toast -->
      <Transition name="appp-toast">
        <div v-if="toast" class="appp-toast">{{ toast }}</div>
      </Transition>
    </div>
  </PanelShell>
</template>

<style scoped>
.appp-root {
  position: relative;
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.appp-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 16px 28px 12px;
  border-bottom: 1px solid var(--gray-faint, #ece7dc);
  flex-shrink: 0;
  background: var(--paper, #fffdf7);
}
.appp-bar-left { display: flex; align-items: baseline; gap: 12px; }
.appp-bar-title {
  font-family: var(--font-serif-cn, serif);
  font-size: 20px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  margin: 0;
}
.appp-bar-stat {
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted, #888);
  letter-spacing: 0.08em;
}
.appp-bar-right { display: flex; align-items: center; gap: 8px; }

.appp-chip {
  padding: 7px 14px;
  border-radius: 7px;
  border: 1px solid var(--gray-faint, #ece7dc);
  background: var(--surface, #fff);
  color: var(--ink, #1a1a1a);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s;
}
.appp-chip:hover:not(:disabled) { border-color: var(--ink, #1a1a1a); }
.appp-chip:disabled { opacity: 0.5; cursor: not-allowed; }
.appp-chip-primary {
  background: var(--accent, #e64a1f);
  color: #fff;
  border-color: var(--accent, #e64a1f);
}
.appp-chip-primary:hover:not(:disabled) {
  background: #c93d18;
  border-color: #c93d18;
}

.appp-loading,
.appp-detail-loading,
.appp-detail-empty {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--muted, #888);
  font-size: 14px;
  padding: 40px;
}
.appp-error {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  color: #c0392b;
  font-size: 14px;
  padding: 40px;
}
.appp-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  text-align: center;
  color: var(--muted, #888);
  font-size: 14px;
  padding: 60px 24px;
  gap: 8px;
}
.appp-empty-sub {
  font-size: 12px;
  color: var(--muted, #aaa);
  line-height: 1.7;
  max-width: 480px;
}

.appp-body {
  flex: 1;
  display: flex;
  min-height: 0;
  overflow: hidden;
}

/* 左侧匹配卡片列表 */
.appp-list {
  width: 340px;
  flex-shrink: 0;
  overflow-y: auto;
  padding: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-right: 1px solid var(--gray-faint, #ece7dc);
  background: var(--bg, #faf8f3);
}
.appp-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 10px 12px;
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 8px;
  background: var(--paper, #fffdf7);
  cursor: pointer;
  transition: all 0.15s;
  text-align: left;
  font-family: var(--font-body);
  color: var(--ink, #1a1a1a);
}
.appp-item:hover {
  border-color: var(--accent, #e64a1f);
  background: var(--accent-soft, rgba(230, 74, 31, 0.06));
}
.appp-item.active {
  border-color: var(--accent, #e64a1f);
  border-left-width: 3px;
  background: var(--accent-soft, rgba(230, 74, 31, 0.06));
}
.appp-item-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
}
.appp-item-company {
  font-family: var(--font-serif-cn, serif);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1;
}
.appp-item-tag {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.05em;
  padding: 1px 6px;
  border-radius: 3px;
  flex-shrink: 0;
}
.appp-tag-done {
  color: #0e7c66;
  background: rgba(14, 124, 102, 0.1);
  border: 1px solid rgba(14, 124, 102, 0.3);
}
.appp-tag-fail {
  color: #c0392b;
  background: rgba(192, 57, 43, 0.1);
  border: 1px solid rgba(192, 57, 43, 0.3);
}
.appp-tag-gen {
  color: var(--accent, #e64a1f);
  background: var(--accent-soft, rgba(230, 74, 31, 0.08));
  border: 1px solid rgba(230, 74, 31, 0.3);
}
.appp-tag-idle {
  color: var(--muted, #888);
  background: var(--bg-deep, #f5f0e8);
  border: 1px solid var(--gray-faint, #ece7dc);
}
.appp-tag-filling {
  color: #b4641e;
  background: rgba(180, 100, 30, 0.1);
  border: 1px solid rgba(180, 100, 30, 0.3);
}
.appp-tag-method {
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 3px;
  flex-shrink: 0;
  font-weight: 500;
}
.appp-tag-method-auto {
  color: var(--accent, #e64a1f);
  background: rgba(230, 74, 31, 0.06);
  border: 1px solid rgba(230, 74, 31, 0.2);
}
.appp-tag-method-scr {
  color: #b4641e;
  background: rgba(180, 100, 30, 0.08);
  border: 1px solid rgba(180, 100, 30, 0.25);
}
.appp-item-position {
  font-size: 12px;
  color: var(--ink-soft, #555);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.appp-item-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted, #888);
}
.appp-item-count {
  color: var(--accent, #e64a1f);
  font-weight: 600;
}

/* 右侧详情 */
.appp-detail {
  flex: 1;
  overflow-y: auto;
  padding: 20px 28px 40px;
  min-width: 0;
  background: var(--bg, #faf8f3);
  display: flex;
  flex-direction: column;
}
.appp-detail-empty p {
  margin: 0;
}

/* 版本 tab 栏 */
.appp-version-tabs {
  display: flex;
  gap: 6px;
  padding-bottom: 14px;
  margin-bottom: 14px;
  border-bottom: 1px solid var(--gray-faint, #ece7dc);
  flex-wrap: wrap;
}
.appp-version-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  border-radius: 16px;
  border: 1px solid var(--gray-faint, #ece7dc);
  background: var(--paper, #fffdf7);
  color: var(--ink-soft, #555);
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s;
}
.appp-version-tab:hover {
  border-color: var(--accent, #e64a1f);
  color: var(--accent, #e64a1f);
}
.appp-version-tab.active {
  background: var(--accent-soft, rgba(230, 74, 31, 0.08));
  border-color: var(--accent, #e64a1f);
  color: var(--accent, #e64a1f);
  font-weight: 600;
}
.appp-version-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  flex-shrink: 0;
}
.dot-done { background: #0e7c66; }
.dot-fail { background: #c0392b; }
.dot-gen { background: var(--accent, #e64a1f); animation: appp-pulse 1.2s ease-in-out infinite; }
.dot-idle { background: var(--muted, #aaa); }
.dot-filling { background: #b4641e; }
@keyframes appp-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.4; }
}

.appp-detail-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--gray-faint, #ece7dc);
  margin-bottom: 16px;
}
.appp-detail-titles {
  flex: 1;
  min-width: 0;
}
.appp-detail-title {
  font-family: var(--font-serif-cn, serif);
  font-size: 16px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  margin: 0 0 4px;
  letter-spacing: 0.02em;
}
.appp-detail-sub {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: 0;
  font-family: var(--font-mono);
  font-size: 11px;
  color: var(--muted, #888);
}
.appp-detail-version {
  color: var(--accent, #e64a1f);
}
.appp-detail-time {
  color: var(--muted, #888);
}
.appp-detail-actions {
  display: flex;
  gap: 6px;
  flex-shrink: 0;
}

.appp-detail-fail {
  padding: 12px 16px;
  border-radius: 8px;
  background: rgba(192, 57, 43, 0.06);
  border: 1px solid rgba(192, 57, 43, 0.2);
  color: #c0392b;
  font-size: 13px;
  line-height: 1.6;
}
.appp-detail-gen {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 20px;
  color: var(--muted, #888);
  font-size: 13px;
}
.appp-detail-filling {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 16px 20px;
  border-radius: 8px;
  background: rgba(180, 100, 30, 0.06);
  border: 1px solid rgba(180, 100, 30, 0.25);
}
.appp-detail-filling-title {
  margin: 0;
  font-family: var(--font-serif-cn, serif);
  font-size: 14px;
  font-weight: 600;
  color: #b4641e;
  letter-spacing: 0.03em;
}
.appp-detail-filling-sub {
  margin: 0;
  font-size: 12px;
  color: var(--ink-soft, #555);
  line-height: 1.6;
}
.appp-detail-filling-meta {
  margin: 0;
  font-size: 11px;
  color: var(--muted, #888);
  font-family: var(--font-mono);
}
.appp-detail-filling .appp-section-extra-preview {
  margin-top: 8px;
  padding: 10px 12px;
  background: var(--paper, #fffdf7);
  border: 1px dashed rgba(180, 100, 30, 0.3);
  border-radius: 6px;
}
.appp-section-extra {
  border-left: 3px solid #b4641e;
  background: rgba(180, 100, 30, 0.03);
}
.appp-section-extra .appp-section-icon {
  color: #b4641e;
}
.appp-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid var(--gray-faint, #ece7dc);
  border-top-color: var(--accent, #e64a1f);
  border-radius: 50%;
  animation: appp-spin 0.8s linear infinite;
  flex-shrink: 0;
}
@keyframes appp-spin { to { transform: rotate(360deg); } }

.appp-sections {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 12px;
}
.appp-section--full {
  grid-column: 1 / -1;
}
.appp-section {
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 10px;
  background: var(--paper, #fffdf7);
  overflow: hidden;
}
.appp-section-head {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  background: var(--bg-deep, #f5f0e8);
  border-bottom: 1px solid var(--gray-faint, #ece7dc);
}
.appp-section-icon {
  font-size: 13px;
  color: var(--accent, #e64a1f);
  flex-shrink: 0;
}
.appp-section-title {
  font-family: var(--font-serif-cn, serif);
  font-size: 13px;
  font-weight: 600;
  color: var(--ink, #1a1a1a);
  letter-spacing: 0.02em;
  flex: 1;
}
.appp-copy-section {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.05em;
  padding: 2px 8px;
  border-radius: 3px;
  border: 1px solid var(--gray-faint, #ece7dc);
  background: var(--paper, #fffdf7);
  color: var(--accent, #e64a1f);
  cursor: pointer;
  transition: all 0.15s;
}
.appp-copy-section:hover {
  background: var(--accent-soft, rgba(230, 74, 31, 0.06));
  border-color: var(--accent, #e64a1f);
}
.appp-subsection {
  border-bottom: 1px dashed var(--gray-faint, #ece7dc);
}
.appp-subsection:last-child {
  border-bottom: none;
}
.appp-subsection-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 14px 4px;
}
.appp-subsection-title {
  font-family: var(--font-body);
  font-size: 12px;
  font-weight: 600;
  color: var(--ink-soft, #555);
}
.appp-subsection-sub {
  font-weight: 400;
  color: var(--muted, #888);
}
.appp-fields {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px 14px;
  padding: 10px 14px;
}
.appp-field {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 7px 30px 7px 10px;
  border-radius: 5px;
  background: var(--bg, #faf8f3);
  border: 1px solid transparent;
  font-size: 12.5px;
  line-height: 1.5;
}
.appp-field.empty {
  opacity: 0.55;
}
.appp-field.multiline {
  grid-column: 1 / -1;
  gap: 4px;
}
.appp-field-label {
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.05em;
  color: var(--muted, #aaa);
}
.appp-field-value {
  color: var(--ink, #1a1a1a);
  word-break: break-word;
  white-space: pre-wrap;
}
.appp-field-copy {
  position: absolute;
  top: 6px;
  right: 6px;
  width: 20px;
  height: 20px;
  border: 1px solid var(--gray-faint, #ece7dc);
  border-radius: 4px;
  background: var(--paper, #fffdf7);
  color: var(--muted, #888);
  cursor: pointer;
  font-size: 11px;
  display: flex;
  align-items: center;
  justify-content: center;
  transition: all 0.15s;
}
.appp-field-copy:hover {
  border-color: var(--accent, #e64a1f);
  color: var(--accent, #e64a1f);
  background: var(--accent-soft, rgba(230, 74, 31, 0.06));
}
.appp-field.multiline .appp-field-label {
  margin-bottom: 2px;
}

.appp-toast {
  position: fixed;
  bottom: 28px;
  left: 50%;
  transform: translateX(-50%);
  background: var(--ink, #1a1a1a);
  color: var(--paper, #fffdf7);
  padding: 9px 18px;
  border-radius: 20px;
  font-size: 13px;
  box-shadow: 0 4px 14px rgba(0, 0, 0, 0.2);
  z-index: 100;
}
.appp-toast-enter-active,
.appp-toast-leave-active {
  transition: opacity 0.2s, transform 0.2s;
}
.appp-toast-enter-from,
.appp-toast-leave-to {
  opacity: 0;
  transform: translate(-50%, 8px);
}
</style>
