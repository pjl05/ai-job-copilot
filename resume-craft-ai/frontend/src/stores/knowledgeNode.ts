/** Canonical personal knowledge store. */
import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'

export type KnowledgeCategory =
  | 'internship' | 'work' | 'project' | 'campus' | 'practice' | 'skill'

export interface KnowledgeEntry {
  id: string
  category: KnowledgeCategory
  label: string
  content: string
  position_x: number | null
  position_y: number | null
  source_count: number
  created_at: string
  updated_at: string
}

export interface KnowledgeConflict {
  id: string
  existing_entry_id: string
  existing_category: KnowledgeCategory
  existing_label: string
  existing_content: string
  candidate_category: KnowledgeCategory
  candidate_label: string
  candidate_content: string
  candidate_source_type: string
  source_resume_id: string | null
  source_resume_name: string | null
  similarity_score: number
  status: string
  created_at: string
}

export interface KnowledgeOverview {
  entries: KnowledgeEntry[]
  conflicts: KnowledgeConflict[]
  pending_conflict_count: number
}

export const CATEGORY_META: Record<KnowledgeCategory, { label: string; color: string }> = {
  internship: { label: '实习经历', color: '#cb5b35' },
  work: { label: '工作经历', color: '#536a8a' },
  project: { label: '项目经历', color: '#55715f' },
  campus: { label: '校园经历', color: '#8a6687' },
  practice: { label: '实践经历', color: '#8a6b4f' },
  skill: { label: '个人技术 / 技能', color: '#3e7291' },
}

export const useKnowledgeNodeStore = defineStore('knowledgeNode', () => {
  const overview = ref<KnowledgeOverview>({ entries: [], conflicts: [], pending_conflict_count: 0 })
  const loading = ref(false)
  const loaded = ref(false)
  const entries = computed(() => overview.value.entries)
  const conflicts = computed(() => overview.value.conflicts)
  const pendingCount = computed(() => overview.value.pending_conflict_count)

  async function fetchAll() {
    loading.value = true
    try {
      const { data } = await axios.get<KnowledgeOverview>(`${API_BASE}/knowledge/overview`)
      overview.value = data
      loaded.value = true
    } finally {
      loading.value = false
    }
  }

  async function create(payload: { category: KnowledgeCategory; content: string }) {
    const { data } = await axios.post(`${API_BASE}/knowledge/entries`, payload)
    await fetchAll()
    return data as { status: 'created' | 'conflict' | 'merged_skill' }
  }

  async function update(entryId: string, content: string) {
    await axios.patch(`${API_BASE}/knowledge/entries/${entryId}`, { content })
    await fetchAll()
  }

  async function remove(entryId: string) {
    await axios.delete(`${API_BASE}/knowledge/entries/${entryId}`)
    await fetchAll()
  }

  async function saveLayout(items: Array<{ id: string; x: number; y: number }>) {
    await axios.patch(`${API_BASE}/knowledge/layout`, { items })
  }

  async function resolveConflict(
    conflictId: string,
    action: 'merge' | 'keep_existing' | 'keep_candidate' | 'not_duplicate',
  ) {
    await axios.post(`${API_BASE}/knowledge/conflicts/${conflictId}/resolve`, { action })
    await fetchAll()
  }

  return {
    overview, entries, conflicts, pendingCount, loading, loaded,
    fetchAll, create, update, remove, saveLayout, resolveConflict,
  }
})
