import { computed, reactive } from 'vue'
import { defineStore } from 'pinia'

const STORAGE_KEY = 'fresume_llm_config'

export const LLM_DISPLAY_NAME_MAX_LENGTH = 64

export type LlmPresetId =
  | 'deepseek'
  | 'openai'
  | 'qwen'
  | 'kimi'
  | 'siliconflow'
  | 'custom'

export interface LlmConfigState {
  enabled: boolean
  /** 当前选择的预设 ID 或 `'custom'`（自定义模型） */
  presetId: string
  baseUrl: string
  apiKey: string
  model: string
  /** 是否开启完整 URL（开启后不自动补充 `/v1` 或 `/chat/completions`） */
  fullUrl: boolean
  /** 模型展示名称（可选，最多 64 字符；未设置时展示 `model`） */
  displayName: string
}

/** 兼容旧命名 */
export type CustomLLMState = LlmConfigState

export interface LLMPreset {
  id: string
  name: string
  baseUrl: string
  model: string
}

export const LLM_PRESETS: LLMPreset[] = [
  {
    id: 'deepseek',
    name: 'DeepSeek',
    baseUrl: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
  },
  {
    id: 'openai',
    name: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
  },
  {
    id: 'qwen',
    name: '通义千问 Qwen',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-plus',
  },
  {
    id: 'kimi',
    name: 'Kimi (Moonshot)',
    baseUrl: 'https://api.moonshot.cn/v1',
    model: 'moonshot-v1-8k',
  },
  {
    id: 'siliconflow',
    name: '硅基流动 SiliconFlow',
    baseUrl: 'https://api.siliconflow.cn/v1',
    model: 'Qwen/Qwen2.5-72B-Instruct',
  },
]

export function isValidHttpUrl(raw: string): boolean {
  const value = raw.trim()
  if (!value) return false
  try {
    const parsed = new URL(value)
    return (parsed.protocol === 'http:' || parsed.protocol === 'https:') && Boolean(parsed.hostname)
  } catch {
    return false
  }
}

export function isLlmConfigComplete(cfg: LlmConfigState): boolean {
  if (!cfg.enabled) return false
  if (!isValidHttpUrl(cfg.baseUrl)) return false
  if (!cfg.apiKey.trim()) return false
  if (!cfg.model.trim()) return false
  return true
}

export function getLlmDisplayName(
  cfg: Pick<LlmConfigState, 'displayName' | 'model'>,
): string {
  return cfg.displayName.trim() || cfg.model.trim()
}

export function inferLlmPresetId(
  cfg: Partial<Pick<LlmConfigState, 'presetId' | 'baseUrl' | 'model' | 'fullUrl'>>,
): string {
  if (
    typeof cfg.presetId === 'string' &&
    (cfg.presetId === 'custom' || LLM_PRESETS.some((p) => p.id === cfg.presetId))
  ) {
    return cfg.presetId
  }
  if (!cfg.fullUrl) {
    const baseUrl = (cfg.baseUrl || '').trim()
    const model = (cfg.model || '').trim()
    const matched = LLM_PRESETS.find((p) => p.baseUrl === baseUrl && p.model === model)
    if (matched) return matched.id
  }
  return 'custom'
}

function createEmptyState(): LlmConfigState {
  return {
    enabled: false,
    presetId: 'custom',
    baseUrl: '',
    apiKey: '',
    model: '',
    fullUrl: false,
    displayName: '',
  }
}

function loadFromStorage(): LlmConfigState {
  const empty = createEmptyState()
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return empty
    const parsed = JSON.parse(raw) as Partial<LlmConfigState>
    const baseUrl = typeof parsed.baseUrl === 'string' ? parsed.baseUrl : ''
    const apiKey = typeof parsed.apiKey === 'string' ? parsed.apiKey : ''
    const model = typeof parsed.model === 'string' ? parsed.model : ''
    const fullUrl = Boolean(parsed.fullUrl)
    const displayName =
      typeof parsed.displayName === 'string'
        ? parsed.displayName.slice(0, LLM_DISPLAY_NAME_MAX_LENGTH)
        : ''
    const presetId = inferLlmPresetId({
      presetId: parsed.presetId,
      baseUrl,
      model,
      fullUrl,
    })
    return {
      enabled: Boolean(parsed.enabled),
      presetId,
      baseUrl,
      apiKey,
      model,
      fullUrl,
      displayName,
    }
  } catch {
    return empty
  }
}

function persistToStorage(cfg: LlmConfigState): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg))
  } catch {
    // 忽略隐私模式下 localStorage 写入受限
  }
}

/**
 * 读取当前生效的自定义 AI 模型请求头。
 * 直接从 localStorage 读取，确保 axios 拦截器与 fetch SSE 均可在任意时机安全调用。
 */
export function getCustomLLMHeaders(): Record<string, string> {
  const cfg = loadFromStorage()
  if (!isLlmConfigComplete(cfg)) return {}
  const baseUrl = cfg.baseUrl.trim()
  const apiKey = cfg.apiKey.trim()
  const model = cfg.model.trim()
  if (!baseUrl || !apiKey || !model) return {}
  const headers: Record<string, string> = {
    'X-LLM-Base-URL': baseUrl,
    'X-LLM-API-Key': apiKey,
    'X-LLM-Model': model,
  }
  if (cfg.fullUrl) {
    headers['X-LLM-Full-URL'] = 'true'
  }
  return headers
}

export const useLlmConfigStore = defineStore('llmConfig', () => {
  const state = reactive<LlmConfigState>(loadFromStorage())

  const isActive = computed(() => isLlmConfigComplete(state))
  const displayLabel = computed(() => getLlmDisplayName(state))

  function saveConfig(next: {
    enabled: boolean
    presetId?: string
    baseUrl: string
    apiKey: string
    model: string
    fullUrl?: boolean
    displayName?: string
  }) {
    const baseUrl = next.baseUrl.trim()
    const apiKey = next.apiKey.trim()
    const model = next.model.trim()
    const fullUrl = Boolean(next.fullUrl)
    const displayName = (next.displayName || '').trim().slice(0, LLM_DISPLAY_NAME_MAX_LENGTH)
    const presetId = inferLlmPresetId({
      presetId: next.presetId,
      baseUrl,
      model,
      fullUrl,
    })

    state.enabled = next.enabled
    state.presetId = presetId
    state.baseUrl = baseUrl
    state.apiKey = apiKey
    state.model = model
    state.fullUrl = fullUrl
    state.displayName = displayName
    persistToStorage({ ...state })
  }

  function disableCustomModel() {
    state.enabled = false
    persistToStorage({ ...state })
  }

  function clearConfig() {
    Object.assign(state, createEmptyState())
    try {
      localStorage.removeItem(STORAGE_KEY)
    } catch {
      // ignore
    }
  }

  return {
    state,
    isActive,
    displayLabel,
    saveConfig,
    disableCustomModel,
    clearConfig,
  }
})
