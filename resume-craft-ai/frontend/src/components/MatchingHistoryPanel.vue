<script setup lang="ts">
/**
 * MatchingHistoryPanel — 匹配模式中栏（区域编辑与匹配模式 §Phase C）
 *
 * 列出当前简历的匹配记录（GET /job-matchings?resume_id=X）。点击某条 →
 * emit('select', id)，右栏切到该匹配的内联对话；底部「+ 新建匹配」→
 * emit('select', null)，右栏切到 JD 输入态。两段式删除复用 jobMatching store。
 *
 * 样式与 RegionListPanel 对齐（同 CSS 变量、同 rlp-* 视觉语言）。
 */
import { onMounted, ref } from 'vue'
import { useJobMatchingStore, type JobMatching } from '@/stores/jobMatching'
import MatchingDetailModal from './MatchingDetailModal.vue'

const props = defineProps<{
  resumeId: string | null
  activeJobMatchingId: string | null
}>()

const emit = defineEmits<{
  select: [id: string | null]
  refresh: []
}>()

const jobStore = useJobMatchingStore()

const list = ref<JobMatching[]>([])
const loading = ref(false)
const error = ref('')

// 两段式删除
const deleteConfirmId = ref<string | null>(null)
const deletePendingId = ref<string | null>(null)
const deleteError = ref('')

// 详情悬浮窗
const detailOpen = ref(false)
const detailJm = ref<JobMatching | null>(null)

async function load() {
  if (!props.resumeId) return
  loading.value = true
  error.value = ''
  deleteConfirmId.value = null
  deletePendingId.value = null
  try {
    const all = await jobStore.listJobMatchings(props.resumeId)
    // 上传简历与匹配生成简历都是独立 Resume，历史直接按当前 resume_id 查询。
    list.value = all
    // 进入匹配模式时，若有匹配历史但未选中任何记录，默认选中第一个，
    // 使左侧预览区直接展示其生成版简历（而非空状态）。
    // 用户主动点「+ 新建匹配」时 activeJobMatchingId 也为 null，但那是
    // 用户意图，不会触发 load（仅 onMounted / 删除后 refresh 才 load）。
    if (props.activeJobMatchingId === null && list.value.length > 0) {
      emit('select', list.value[0].id)
    }
  } catch (e: unknown) {
    error.value = extractMsg(e, '加载匹配历史失败')
  } finally {
    loading.value = false
  }
}

onMounted(load)

function onRowClick(jm: JobMatching) {
  // 确认删除态下点击行主体 → 取消删除（而非切换选中，避免误操作）
  if (deleteConfirmId.value === jm.id) {
    if (deletePendingId.value) return // 删除进行中不响应
    deleteConfirmId.value = null
    deleteError.value = ''
    return
  }
  emit('select', jm.id)
}

function onNew() {
  emit('select', null)
}

function askDelete(jm: JobMatching, ev: Event) {
  ev.stopPropagation()
  deleteError.value = ''
  deleteConfirmId.value = jm.id
  deletePendingId.value = null
}

/** 取消删除：退出确认态，回到正常操作态。 */
function cancelDelete(ev: Event) {
  ev.stopPropagation()
  // 删除进行中不允许取消（避免请求已发出但前端状态错乱）
  if (deletePendingId.value) return
  deleteConfirmId.value = null
  deleteError.value = ''
}

/** 打开详情悬浮窗：列表项可能仅含摘要字段，需拉取完整 jm（含 job_content /
 *  requirement_summary / risk_analysis / strategy）后再打开。 */
async function onDetail(jm: JobMatching, ev: Event) {
  ev.stopPropagation()
  detailJm.value = jm
  detailOpen.value = true
  // 列表项可能缺 JD 原文 / 风险 / 策略等字段，补拉一次完整对象
  try {
    const full = await jobStore.fetchJobMatching(jm.id)
    detailJm.value = full
  } catch {
    // 拉失败也用列表项数据展示
  }
}

function closeDetail() {
  detailOpen.value = false
  detailJm.value = null
}

async function confirmDelete(jm: JobMatching, ev: Event) {
  ev.stopPropagation()
  if (deletePendingId.value) return
  deletePendingId.value = jm.id
  deleteError.value = ''
  try {
    await jobStore.deleteJobMatching(jm.id)
    list.value = list.value.filter((x) => x.id !== jm.id)
    deleteConfirmId.value = null
    // 若删的正是当前选中项，回到新建态
    if (props.activeJobMatchingId === jm.id) emit('select', null)
    emit('refresh')
  } catch (e: unknown) {
    deleteError.value = extractMsg(e, '删除失败')
    deleteConfirmId.value = null
  } finally {
    deletePendingId.value = null
  }
}

function companyOf(jm: JobMatching): string {
  return jm.company_name?.trim() || '未命名公司'
}
function positionOf(jm: JobMatching): string {
  return jm.position_title?.trim() || '未命名岗位'
}
function dateLabel(iso: string): string {
  try {
    return new Date(iso).toLocaleString('zh-CN', { hour12: false })
  } catch {
    return ''
  }
}
function extractMsg(e: unknown, fallback: string): string {
  if (e && typeof e === 'object' && 'response' in e) {
    const err = e as { response?: { data?: { detail?: string; message?: string } } }
    return err.response?.data?.detail || err.response?.data?.message || fallback
  }
  if (e instanceof Error) return e.message
  return fallback
}

defineExpose({ load })
</script>

<template>
  <aside class="mhp">
    <!-- 顶部：标题 + 计数 -->
    <header class="mhp-head">
      <span class="mhp-title">匹配历史</span>
      <span class="mhp-count">{{ list.length }}</span>
    </header>

    <!-- 主体 -->
    <div class="mhp-body">
      <!-- 操作（顶部）：匹配历史再多，也一眼能找到新建入口 -->
      <section class="mhp-action-section">
        <button class="mhp-action" @click="onNew">+ 新建匹配</button>
      </section>

      <div v-if="loading" class="mhp-loading">加载中…</div>
      <div v-else-if="error" class="mhp-error">
        {{ error }}
        <button @click="load">重试</button>
      </div>
      <template v-else-if="list.length">
        <div
          v-for="jm in list"
          :key="jm.id"
          class="mhp-row"
          :class="{
            active: activeJobMatchingId === jm.id,
            confirm: deleteConfirmId === jm.id,
          }"
          @click="onRowClick(jm)"
        >
          <div class="mhp-row-main">
            <p class="mhp-row-title">
              <span class="mhp-company">{{ companyOf(jm) }}</span>
              <span class="mhp-div">·</span>
              <span class="mhp-position">{{ positionOf(jm) }}</span>
            </p>
            <p class="mhp-row-meta">
              <span class="mhp-date">{{ dateLabel(jm.created_at) }}</span>
              <span v-if="jm.status === 'FAILED'" class="mhp-failed">失败</span>
            </p>
          </div>
          <span v-if="jm.status === 'DONE' && jm.match_score != null" class="mhp-score">
            {{ jm.match_score }}
          </span>
          <span v-else class="mhp-score is-empty">—</span>

          <!-- 操作按钮组：删除确认态时隐藏详情按钮 -->
          <div
            v-if="deleteConfirmId !== jm.id"
            class="mhp-row-actions"
            @click.stop
          >
            <button
              class="mhp-act mhp-detail"
              title="查看匹配详情"
              @click="(ev) => onDetail(jm, ev)"
            >详情</button>
            <button
              class="mhp-act mhp-del"
              title="删除"
              @click="(ev) => askDelete(jm, ev)"
            >删除</button>
          </div>
          <!-- 确认删除态：确认 + 取消 并排 -->
          <div
            v-else
            class="mhp-row-actions mhp-row-actions-confirm"
            @click.stop
          >
            <button
              class="mhp-act mhp-del is-confirm"
              :disabled="deletePendingId === jm.id"
              @click="(ev) => confirmDelete(jm, ev)"
            >{{ deletePendingId === jm.id ? '删除中…' : '确认删除' }}</button>
            <button
              class="mhp-act mhp-cancel"
              title="取消删除"
              :disabled="deletePendingId === jm.id"
              @click="cancelDelete"
            >取消</button>
          </div>
        </div>
        <div v-if="deleteError" class="mhp-del-error">{{ deleteError }}</div>
      </template>
      <div v-else class="mhp-empty">
        <p class="mhp-empty-m">暂无匹配记录</p>
        <p class="mhp-empty-sub">在右侧粘贴岗位 JD 或上传截图，开始第一次匹配分析。</p>
      </div>
    </div>

    <!-- 详情悬浮窗：三栏（原简历 / JD 信息 / 适配简历） -->
    <MatchingDetailModal
      :open="detailOpen"
      :jm="detailJm"
      :resume-id="resumeId"
      @close="closeDetail"
    />
  </aside>
</template>

<style scoped>
.mhp {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  border-right: 1px solid var(--gray-faint);
  background: var(--paper);
}

.mhp-head {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--gray-faint);
  position: relative;
}
.mhp-title {
  font-family: var(--font-serif-cn);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.05em;
}
.mhp-count {
  position: absolute;
  right: 20px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  letter-spacing: 0.1em;
  background: var(--bg);
  padding: 1px 6px;
  border-radius: 3px;
}

.mhp-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px 16px 16px;
}

.mhp-loading,
.mhp-error {
  text-align: center;
  padding: 24px 12px;
  color: var(--muted);
  font-size: 12px;
}
.mhp-error button {
  margin-left: 8px;
  color: var(--accent);
  background: transparent;
  border: none;
  cursor: pointer;
  font-size: 12px;
}

.mhp-empty {
  text-align: center;
  padding: 40px 12px;
  color: var(--muted);
}
.mhp-empty-m {
  font-family: var(--font-serif-cn);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 6px;
}
.mhp-empty-sub {
  font-size: 12px;
  line-height: 1.6;
  margin: 0;
}

.mhp-row {
  display: grid;
  grid-template-columns: 1fr auto auto;
  gap: 10px;
  align-items: center;
  padding: 9px 10px;
  border: 1px solid var(--gray-faint);
  border-left-width: 3px;
  border-radius: 6px;
  background: var(--bg);
  cursor: pointer;
  transition: all 0.15s;
  margin-bottom: 4px;
}
/* 删除确认态：隐藏操作组，腾出空间给确认按钮 */
.mhp-row.confirm {
  grid-template-columns: 1fr auto auto;
}
.mhp-row:hover {
  background: var(--accent-soft);
  border-color: var(--ink);
}
.mhp-row.active {
  background: var(--accent-soft);
  border-color: var(--accent);
}
.mhp-row.confirm {
  border-color: #c0392b;
  background: rgba(192, 57, 43, 0.04);
}

.mhp-row-main {
  min-width: 0;
}
.mhp-row-title {
  margin: 0 0 2px;
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.mhp-company { font-weight: 600; }
.mhp-div { color: var(--muted); margin: 0 4px; }
.mhp-position { color: var(--ink-soft); }
.mhp-row-meta {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 8px;
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  letter-spacing: 0.05em;
}
.mhp-failed {
  color: #c0392b;
  font-weight: 600;
}

.mhp-score {
  font-family: var(--font-mono);
  font-size: 15px;
  font-weight: 700;
  color: var(--accent);
  min-width: 28px;
  text-align: center;
}
.mhp-score.is-empty {
  font-size: 12px;
  color: var(--muted);
  font-weight: 400;
}

/* 操作按钮组：详情 + 删除并排，详情在左、删除在右 */
.mhp-row-actions {
  display: flex;
  gap: 4px;
  align-items: center;
}
.mhp-act {
  border: 1px solid var(--gray-faint);
  background: transparent;
  border-radius: 4px;
  padding: 4px 8px;
  cursor: pointer;
  color: var(--muted);
  font-size: 11px;
  transition: all 0.15s;
  white-space: nowrap;
}
/* 详情按钮：默认中性灰，hover 转为强调色（区别于删除按钮的红色） */
.mhp-detail:hover {
  border-color: var(--accent);
  color: var(--accent);
  background: var(--accent-soft);
}
.mhp-del {
  border: 1px solid var(--gray-faint);
  background: transparent;
  border-radius: 4px;
  padding: 4px 8px;
  cursor: pointer;
  color: var(--muted);
  font-size: 11px;
  transition: all 0.15s;
}
.mhp-del:hover {
  border-color: #c0392b;
  color: #c0392b;
}
.mhp-del.is-confirm {
  background: #c0392b;
  border-color: #c0392b;
  color: #fff;
}
.mhp-del.is-confirm:disabled { opacity: 0.6; cursor: not-allowed; }
/* 取消按钮：中性灰，hover 加深，与红色确认按钮形成对比 */
.mhp-cancel {
  border: 1px solid var(--gray-faint);
  background: var(--bg);
  color: var(--ink-soft);
}
.mhp-cancel:hover:not(:disabled) {
  border-color: var(--ink);
  color: var(--ink);
}
.mhp-cancel:disabled { opacity: 0.6; cursor: not-allowed; }
.mhp-del-error {
  margin-top: 8px;
  font-size: 11px;
  color: #c0392b;
}

/* 操作区块：固定在列表顶部（位置已从底部迁移），与标题相邻 */
.mhp-action-section {
  margin-bottom: 12px;
}
.mhp-action {
  width: 100%;
  padding: 8px;
  border: 1px solid var(--accent);
  border-radius: 6px;
  background: #fff7ed; /* 浅橙底，突出 CTA */
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 600;
  color: var(--accent);
  cursor: pointer;
  transition: all 0.15s;
}
.mhp-action:hover {
  background: var(--accent-soft);
  border-color: var(--accent);
}

@keyframes mhp-pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.6; transform: scale(0.85); }
}
</style>
