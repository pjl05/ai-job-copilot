import { computed, reactive } from 'vue'
import { defineStore } from 'pinia'

const STORAGE_KEY = 'fresume_llm_config'

export interface CustomLLMState {
  enabled: boolean
  baseUrl: string
  apiKey: string
  model: string
}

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
    name: 'SiliconFlow',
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

export function isLlmConfigComplete(cfg: CustomLLMState): boolean {
  if (!cfg.enabled) return false
  if (!isValidHttpUrl(cfg.baseUrl)) return false
  if (!cfg.apiKey.trim()) return false
  if (!cfg.model.trim()) return false
  return true
}

function loadFromStorage(): CustomLLMState {
  const empty: CustomLLMState = { enabled: false, baseUrl: '', apiKey: '', model: '' }
  try {
    const raw = localStorage.getItem(STORAGE_KEY)
    if (!raw) return empty
    const parsed = JSON.parse(raw) as Partial<CustomLLMState>
    return {
      enabled: Boolean(parsed.enabled),
      baseUrl: typeof parsed.baseUrl === 'string' ? parsed.baseUrl : '',
      apiKey: typeof parsed.apiKey === 'string' ? parsed.apiKey : '',
      model: typeof parsed.model === 'string' ? parsed.model : '',
    }
  } catch {
    return empty
  }
}

function persistToStorage(cfg: CustomLLMState): void {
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
  return {
    'X-LLM-Base-URL': baseUrl,
    'X-LLM-API-Key': apiKey,
    'X-LLM-Model': model,
  }
}

export const useLlmConfigStore = defineStore('llmConfig', () => {
  const state = reactive<CustomLLMState>(loadFromStorage())

  const isActive = computed(() => isLlmConfigComplete(state))

  function saveConfig(next: CustomLLMState) {
    state.enabled = next.enabled
    state.baseUrl = next.baseUrl.trim()
    state.apiKey = next.apiKey.trim()
    state.model = next.model.trim()
    persistToStorage({ ...state })
  }

  function disableCustomModel() {
    state.enabled = false
    persistToStorage({ ...state })
  }

  function clearConfig() {
    state.enabled = false
    state.baseUrl = ''
    state.apiKey = ''
    state.model = ''
    try {
      localStorage.removeItem(STORAGE_KEY)
    } catch {
      // ignore
    }
  }

  return {
    state,
    isActive,
    saveConfig,
    disableCustomModel,
    clearConfig,
  }
})
