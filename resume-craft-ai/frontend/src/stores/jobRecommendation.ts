/**
 * Job recommendation store — V2 module 9 / task 9-5.
 *
 * Persistence model (dual-write):
 *   1. **Backend DB** (source of truth across devices/sessions):
 *      - GET  /api/v1/job-recommendations/me  → fetch latest record
 *      - POST /api/v1/job-recommendations     → runs LLM and persists
 *      - DELETE /api/v1/job-recommendations/me → clears cache
 *   2. **localStorage** (fast read so the result view paints
 *      instantly on page mount, no flash of the form):
 *      - written on every successful save
 *      - read once on store init to populate the in-memory ref
 *      - cleared on DELETE
 *
 * The contract for the result page stays the same: it reads
 * ``store.result`` and renders. The page itself doesn't need to
 * know whether the data came from cache or network — that's this
 * store's job.
 */
import { defineStore } from 'pinia'
import { ref } from 'vue'
import axios from 'axios'

const API_BASE = '/api/v1'
const STORAGE_KEY = 'job_recommendation_result'

export interface ReasoningNode {
  label: string
  text: string
  sub: string
  isAccent: boolean
}

export interface JobRecommendation {
  name: string
  stars: number
  evidence: string
  tip: string
  shortRole: string
  responsibilities: string[]
  pros: string[]
  cons: string[]
  forWho: string
  workNature: string
  entryLevel: string
  salary: string
  companies: string
}

export interface JobRecommendationPayload {
  jobs: JobRecommendation[]
  reasoning_path: ReasoningNode[]
  summary: string | null
}

export const useJobRecommendationStore = defineStore('jobRecommendation', () => {
  const result = ref<JobRecommendationPayload | null>(null)
  // tracks whether we've already attempted the network sync on
  // this mount — prevents duplicate GETs on every component
  // re-render. Caller flips it back to false after a delete.
  const hydratedFromServer = ref(false)
  const syncing = ref(false)

  function readLocalCache(): JobRecommendationPayload | null {
    if (typeof localStorage === 'undefined') return null
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return null
    try {
      return JSON.parse(raw) as JobRecommendationPayload
    } catch {
      // Corrupted JSON — drop it so we don't keep tripping over it.
      localStorage.removeItem(STORAGE_KEY)
      return null
    }
  }

  function writeLocalCache(payload: JobRecommendationPayload) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(payload))
    } catch {
      /* quota / private-mode — ignore, in-memory copy still works */
    }
  }

  function clearLocalCache() {
    try {
      localStorage.removeItem(STORAGE_KEY)
    } catch {
      /* ignore */
    }
  }

  /**
   * Populate ``result`` from localStorage only (synchronous, no
   * network). Safe to call multiple times — once hydrated, it
   * becomes a no-op until ``reset()``.
   */
  function loadFromStorage() {
    if (result.value) return
    result.value = readLocalCache()
  }

  /**
   * Fetch the user's latest persisted record from the backend and
   * overwrite the in-memory + localStorage copy. No-op if already
   * hydrated this mount (so multiple components can call it).
   *
   * A 404 (no record yet) is a normal state for first-time users
   * and is silently swallowed; we leave ``result`` as whatever
   * localStorage had.
   */
  async function syncFromServer() {
    if (hydratedFromServer.value || syncing.value) return
    syncing.value = true
    try {
      const res = await axios.get(`${API_BASE}/job-recommendations/me`)
      const payload = res.data as JobRecommendationPayload
      setResult(payload)
      hydratedFromServer.value = true
    } catch (e: unknown) {
      // 404 → user has no cached record yet; that's expected.
      const status = (e as { response?: { status?: number } })?.response?.status
      if (status !== 404) {
        // Network/server error — keep whatever local cache we had,
        // the page can still render from it. Don't spam console.
        // The 401 interceptor already handles auth failures.
      }
    } finally {
      syncing.value = false
      hydratedFromServer.value = true
    }
  }

  function setResult(payload: JobRecommendationPayload) {
    result.value = payload
    writeLocalCache(payload)
  }

  /**
   * Clear the user's record everywhere: in-memory ref, localStorage,
   * and the server. Used when the user explicitly chooses to
   * "重新分析" so the next page mount falls back to the form.
   */
  async function clear() {
    result.value = null
    clearLocalCache()
    hydratedFromServer.value = false
    try {
      await axios.delete(`${API_BASE}/job-recommendations/me`)
    } catch (e) {
      // Best-effort — local clear already succeeded. A 404 here
      // just means there was nothing on the server to clear.
      const status = (e as { response?: { status?: number } })?.response?.status
      if (status && status !== 404 && status !== 401) {
        // Re-throw so the caller can surface a toast if it wants.
        throw e
      }
    }
  }

  return {
    result,
    syncing,
    loadFromStorage,
    syncFromServer,
    setResult,
    clear,
  }
})