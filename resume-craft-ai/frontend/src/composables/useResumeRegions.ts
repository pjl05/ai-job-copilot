/**
 * useResumeRegions — 用户框选区域的状态 + 持久化 + 命中计算（区域框选方案 §六/§七）
 *
 * 取代 useResumeSections 的自动识别：区域由用户在 PNG 上拖框圈定，每个区域
 * 绑定其覆盖的 text_blocks 对应的 paragraph_indices（回填阶段用）。
 *
 * - regions：当前区域列表（Ref）
 * - setRegions：从 GET 文档数据初始化（null → 空列表，触发首次框选）
 * - addRegion / removeRegion：本地增删
 * - computeParagraphIndices：rect ∩ text_blocks → paragraph_index 去重
 * - saveRegions / clearRegions：PUT / DELETE 持久化
 */
import { ref } from 'vue'
import axios from 'axios'
import type { ResumeRegion, TextBlockItem } from '@/types/document'

const API_BASE = '/api/v1'

/** 生成区域 id（crypto.randomUUID 不可用时回退）。 */
function newRegionId(): string {
  if (typeof crypto !== 'undefined' && 'randomUUID' in crypto) {
    return crypto.randomUUID()
  }
  return 'r_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 8)
}

export function useResumeRegions() {
  const regions = ref<ResumeRegion[]>([])
  const saving = ref(false)
  const error = ref('')

  /** 从 GET 文档数据初始化区域（null/undefined → 空列表）。 */
  function setRegions(list: ResumeRegion[] | null | undefined) {
    regions.value = list ? list.map((r) => ({ ...r })) : []
  }

  /** 新建一个区域并加入列表，返回新区域（id 自动生成）。
   *  新区域永未归档，deleted_at 固定为 null（不强制调用方传）。 */
  function addRegion(region: Omit<ResumeRegion, 'id' | 'deleted_at'>): ResumeRegion {
    const full: ResumeRegion = { ...region, id: newRegionId(), deleted_at: null }
    regions.value.push(full)
    return full
  }

  /** 删除指定 id 的区域。 */
  function removeRegion(id: string) {
    regions.value = regions.value.filter((r) => r.id !== id)
  }

  /**
   * 命中计算：矩形（PNG 像素坐标）覆盖了哪些 text_blocks，返回去重排序的
   * paragraph_index 列表。矩形与 block 相交即算命中（非完全包含），这样用户
   * 框住标题行 + 内容行的混合也能把对应段落都绑上。
   */
  function computeParagraphIndices(
    page: number,
    rect: { x0: number; y0: number; x1: number; y1: number },
    textBlocks: TextBlockItem[],
  ): number[] {
    const hit = new Set<number>()
    for (const b of textBlocks) {
      if (b.page !== page) continue
      if (b.paragraph_index == null) continue
      // 矩形相交判定：rect 与 block 在 x/y 两轴都有重叠区间
      if (rect.x0 < b.x1 && rect.x1 > b.x0 && rect.y0 < b.y1 && rect.y1 > b.y0) {
        hit.add(b.paragraph_index)
      }
    }
    return [...hit].sort((a, b) => a - b)
  }

  /** PUT 持久化当前区域列表（覆盖式）。前端"完成"/"保存"调用。 */
  async function saveRegions(resumeId: string): Promise<void> {
    saving.value = true
    error.value = ''
    try {
      await axios.put(`${API_BASE}/documents/${resumeId}/regions`, {
        regions: regions.value,
      })
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } }; message?: string }
      error.value = err?.response?.data?.detail || err?.message || '保存区域失败'
      throw e
    } finally {
      saving.value = false
    }
  }

  /** DELETE 清空区域（重新框选）。 */
  async function clearRegions(resumeId: string): Promise<void> {
    saving.value = true
    error.value = ''
    try {
      await axios.delete(`${API_BASE}/documents/${resumeId}/regions`)
      regions.value = []
    } catch (e: unknown) {
      const err = e as { response?: { data?: { detail?: string } }; message?: string }
      error.value = err?.response?.data?.detail || err?.message || '清除区域失败'
      throw e
    } finally {
      saving.value = false
    }
  }

  return {
    regions,
    saving,
    error,
    setRegions,
    addRegion,
    removeRegion,
    computeParagraphIndices,
    saveRegions,
    clearRegions,
  }
}
