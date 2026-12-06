<script setup lang="ts">
/**
 * RegionListPanel — 区域列表（区域列表与AI对话 §六.3）
 *
 * 输入：resumeId + groups（from store）+ selectedRowKey
 * 输出：select / hover / archive 事件
 *
 * 显示逻辑：
 *   - 顶部 "历史对话" 分组：orphaned 条目（region 已 hard delete，chat 仍在）
 *   - 中间 "当前区域" 分组：active + archived-active 条目
 *
 * 行 hover → emit hover；click → emit select；hover 出现的 📦 按钮 → emit archive
 */
import { ref, computed } from 'vue'
import { useRegionChatStore } from '@/stores/regionChat'
import { REGION_TYPES } from '@/types/document'
import type { RegionListRow } from '@/types/regionChat'

const props = defineProps<{
  selectedRowKey: string | null
}>()

const emit = defineEmits<{
  select: [key: string]
  hover: [regionId: string | null]
  archive: [regionId: string]
  refresh: []
}>()

const store = useRegionChatStore()

const groups = computed(() => store.rowsBySource)

const hasAny = computed(() => {
  return (
    groups.value.active.length +
      groups.value['archived-active'].length +
      groups.value.orphaned.length >
    0
  )
})

// 归档确认弹窗状态
const showArchiveConfirm = ref(false)
const pendingArchiveRow = ref<RegionListRow | null>(null)

function colorOf(type: string): string {
  return REGION_TYPES.find((m) => m.type === type)?.color ?? '#6b7280'
}

function pageLabel(page: number): string {
  if (page < 0) return '—'
  return `P${page + 1}`
}

function onRowClick(row: RegionListRow) {
  console.log('[RegionListPanel] row clicked:', row.type_label, 'key:', row.key, 'region_id:', row.region_id, 'chat_id:', row.chat_id, 'isReadOnly:', row.isReadOnly)
  emit('select', row.key)
}

function onRowEnter(row: RegionListRow) {
  // orphan 没有 region 也无 PNG 高亮，但 region_id 仍可广播用于 store 同步
  emit('hover', row.region_id)
}
function onRowLeave() {
  emit('hover', null)
}

function onArchiveClick(row: RegionListRow, ev: Event) {
  ev.stopPropagation()
  if (!row.region_id || row.isReadOnly) return
  pendingArchiveRow.value = row
  showArchiveConfirm.value = true
}

function cancelArchive() {
  showArchiveConfirm.value = false
  pendingArchiveRow.value = null
}

async function confirmArchive() {
  if (!pendingArchiveRow.value?.region_id) {
    cancelArchive()
    return
  }
  const regionId = pendingArchiveRow.value.region_id
  cancelArchive()
  const res = await store.archiveRegion(regionId)
  if (res) {
    emit('refresh')
  }
}
</script>

<template>
  <aside class="rlp">
    <!-- 顶部：标题 + 计数 -->
    <header class="rlp-head">
      <span class="rlp-title">区域列表</span>
      <span class="rlp-count">{{ store.activeRegions.length }}</span>
    </header>

    <!-- 主体 -->
    <div class="rlp-body">
      <template v-if="!hasAny">
        <div class="rlp-empty">
          <p class="rlp-empty-m">尚无区域</p>
          <p class="rlp-empty-sub">在左侧简历预览里拖框圈定区域，AI 会为每个区域建立独立对话。</p>
        </div>
      </template>

      <!-- 当前区域 -->
      <section v-if="groups.active.length || groups['archived-active'].length">
        <h4 class="rlp-group-title">
          当前区域
          <span class="rlp-group-count">{{ groups.active.length + groups['archived-active'].length }}</span>
        </h4>
        <div class="rlp-list">
          <div
            v-for="row in groups.active"
            :key="row.key"
            class="rlp-row"
            :class="{ active: props.selectedRowKey === row.key }"
            :style="{ borderLeftColor: colorOf(row.type) }"
            @click="onRowClick(row)"
            @mouseenter="onRowEnter(row)"
            @mouseleave="onRowLeave"
          >
            <span class="rlp-dot" :style="{ background: colorOf(row.type) }"></span>
            <span class="rlp-row-label">{{ row.type_label }}</span>
            <span class="rlp-row-meta">{{ pageLabel(row.page) }} · {{ row.paragraph_count }}段</span>
            <button
              class="rlp-archive"
              title="归档（保留只读历史）"
              @click="(ev) => onArchiveClick(row, ev)"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                <polyline points="21 8 21 21 3 21 3 8" />
                <rect x="1" y="3" width="22" height="5" />
                <line x1="10" y1="12" x2="14" y2="12" />
              </svg>
            </button>
          </div>
          <!-- archived-active：置灰、不可归档、不显示按钮 -->
          <div
            v-for="row in groups['archived-active']"
            :key="row.key"
            class="rlp-row archived"
            :class="{ active: props.selectedRowKey === row.key }"
            :style="{ borderLeftColor: colorOf(row.type) }"
            @click="onRowClick(row)"
            @mouseenter="onRowEnter(row)"
            @mouseleave="onRowLeave"
          >
            <span class="rlp-dot" :style="{ background: colorOf(row.type) }"></span>
            <span class="rlp-row-label">{{ row.type_label }}</span>
            <span class="rlp-row-meta">{{ pageLabel(row.page) }} · {{ row.paragraph_count }}段</span>
            <span class="rlp-archive-tag">已归档</span>
          </div>
        </div>
      </section>

      <!-- 孤立历史 -->
      <section v-if="groups.orphaned.length">
        <h4 class="rlp-group-title">
          历史对话
          <span class="rlp-group-count">{{ groups.orphaned.length }}</span>
        </h4>
        <p class="rlp-group-sub">对应区域已被删除，对话历史保留只读</p>
        <div class="rlp-list">
          <div
            v-for="row in groups.orphaned"
            :key="row.key"
            class="rlp-row archived"
            :class="{ active: props.selectedRowKey === row.key }"
            :style="{ borderLeftColor: colorOf(row.type) }"
            @click="onRowClick(row)"
            @mouseenter="onRowEnter(row)"
            @mouseleave="onRowLeave"
          >
            <span class="rlp-dot" :style="{ background: colorOf(row.type) }"></span>
            <span class="rlp-row-label">{{ row.type_label }}</span>
            <span class="rlp-row-meta">{{ row.chat?.id?.slice(0, 6) }}</span>
            <span class="rlp-archive-tag">已删</span>
          </div>
        </div>
      </section>

    </div>

    <!-- store 错误显示 -->
    <div v-if="store.error" class="rlp-error">{{ store.error }}</div>

    <!-- 归档确认弹窗 -->
    <Teleport to="body">
      <Transition name="fade">
        <div
          v-if="showArchiveConfirm"
          class="rlp-modal-mask"
          @click.self="cancelArchive"
        >
          <div class="rlp-modal sticker-sm">
            <header class="rlp-modal-head">
              <span class="mono-tag-accent mono-tag">§ Notice</span>
              <h2 class="rlp-modal-title font-display">确认 <em>归档区域？</em></h2>
            </header>
            <div class="rlp-modal-body">
              <p class="rlp-modal-text">
                归档「<em>{{ pendingArchiveRow?.type_label }}</em>」后，
                该区域对话将变为<em>只读历史</em>，
                可在『历史对话』分组里继续查看。
              </p>
              <p class="rlp-modal-sub mono-tag">
                如需恢复，可在历史对话中找到对应条目重新激活。
              </p>
            </div>
            <footer class="rlp-modal-foot">
              <button class="btn btn-ghost" @click="cancelArchive">取消</button>
              <button class="btn btn-primary btn-warn" @click="confirmArchive">
                确认归档 <span class="arrow">→</span>
              </button>
            </footer>
          </div>
        </div>
      </Transition>
    </Teleport>
  </aside>
</template>

<style scoped>
.rlp {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  border-right: 1px solid var(--gray-faint);
  background: var(--paper);
}

.rlp-head {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 14px 20px;
  border-bottom: 1px solid var(--gray-faint);
  position: relative;
}
.rlp-title {
  font-family: var(--font-serif-cn);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  letter-spacing: 0.05em;
  text-align: center;
}
.rlp-count {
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

.rlp-body {
  flex: 1;
  overflow-y: auto;
  padding: 12px 16px 16px;
}

.rlp-empty {
  text-align: center;
  padding: 40px 12px;
  color: var(--muted);
}
.rlp-empty-m {
  font-family: var(--font-serif-cn);
  font-size: 14px;
  font-weight: 600;
  color: var(--ink);
  margin: 0 0 6px;
}
.rlp-empty-sub {
  font-size: 12px;
  line-height: 1.6;
  margin: 0;
}

.rlp-group-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-family: var(--font-mono);
  font-size: 10px;
  letter-spacing: 0.18em;
  text-transform: uppercase;
  color: var(--muted);
  margin: 14px 4px 8px;
}
.rlp-group-count {
  font-size: 9px;
  color: var(--muted);
  background: var(--bg);
  padding: 1px 5px;
  border-radius: 2px;
  letter-spacing: 0.06em;
}
.rlp-group-sub {
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--muted);
  margin: -4px 4px 8px;
}

.rlp-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.rlp-row {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border: 1px solid var(--gray-faint);
  border-left-width: 3px;
  border-radius: 6px;
  background: var(--bg);
  cursor: pointer;
  transition: all 0.15s;
  position: relative;
}
.rlp-row:hover {
  background: var(--accent-soft);
  border-color: var(--ink);
}
.rlp-row.active {
  background: var(--accent-soft);
  border-color: var(--accent);
  border-left-width: 3px;
}
.rlp-row.archived {
  opacity: 0.55;
}
.rlp-row.archived.active {
  opacity: 0.85;
}
.rlp-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.rlp-row-label {
  font-family: var(--font-body);
  font-size: 13px;
  font-weight: 500;
  color: var(--ink);
  text-align: center;
  flex: 0 1 auto;
}
.rlp-row-meta {
  font-family: var(--font-mono);
  font-size: 10px;
  color: var(--muted);
  letter-spacing: 0.05em;
}
.rlp-archive {
  border: none;
  background: transparent;
  color: var(--muted);
  cursor: pointer;
  padding: 2px;
  border-radius: 4px;
  transition: all 0.15s;
  display: flex;
  align-items: center;
  justify-content: center;
}
.rlp-archive svg {
  width: 12px;
  height: 12px;
}
.rlp-archive:hover {
  background: var(--accent);
  color: #fff;
}
.rlp-archive-tag {
  font-family: var(--font-mono);
  font-size: 9px;
  letter-spacing: 0.05em;
  color: var(--muted);
  background: var(--bg);
  padding: 1px 5px;
  border-radius: 2px;
  border: 1px solid var(--gray-faint);
}

.rlp-action-section {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px dashed var(--gray-faint);
}
.rlp-action {
  width: 100%;
  padding: 7px;
  border: 1px solid var(--gray-faint);
  border-radius: 6px;
  background: var(--bg);
  font-family: var(--font-body);
  font-size: 12px;
  color: var(--accent);
  cursor: pointer;
  transition: all 0.15s;
}
.rlp-action:hover {
  background: var(--accent-soft);
  border-color: var(--accent);
}

.rlp-error {
  padding: 6px 16px;
  font-family: var(--font-body);
  font-size: 11px;
  color: var(--accent);
  background: var(--accent-soft);
  border-top: 1px solid var(--accent);
}

/* ===== 归档确认弹窗 ===== */
.rlp-modal-mask {
  position: fixed;
  inset: 0;
  z-index: 999;
  background: rgba(10, 14, 26, .6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 24px;
}
.rlp-modal {
  width: 100%;
  max-width: 460px;
  background: var(--bg);
  display: flex;
  flex-direction: column;
  border: 1px solid var(--ink);
  border-radius: 6px;
  box-shadow: 8px 8px 0 var(--ink);
}
.rlp-modal-head {
  padding: 26px 28px 18px;
  border-bottom: 1px solid var(--gray-faint);
}
.rlp-modal-title {
  margin: 10px 0 0;
  font-size: 22px;
  font-weight: 600;
  letter-spacing: -0.02em;
  color: var(--ink);
}
.rlp-modal-title em { font-style: italic; color: var(--accent); font-weight: 400; }
.rlp-modal-body { padding: 18px 28px 22px; }
.rlp-modal-text {
  font-size: 13.5px;
  line-height: 1.6;
  color: var(--ink);
  margin: 0 0 12px;
}
.rlp-modal-text em {
  font-family: var(--font-display);
  font-style: italic;
  color: var(--accent);
  font-weight: 500;
}
.rlp-modal-sub {
  color: var(--muted);
  font-size: 11.5px;
  line-height: 1.55;
  margin: 0;
}
.rlp-modal-foot {
  padding: 14px 28px 20px;
  border-top: 1px solid var(--gray-faint);
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
}

/* fade 过渡 */
.fade-enter-active,
.fade-leave-active {
  transition: opacity 0.25s ease;
}
.fade-enter-from,
.fade-leave-to {
  opacity: 0;
}
</style>
