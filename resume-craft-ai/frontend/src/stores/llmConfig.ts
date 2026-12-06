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
  needsKey: boolean
}

export const LLM_PRESETS: LLMPreset[] = [
  {
    id: 'deepseek',
    name: 'DeepSeek',
    baseUrl: 'https://api.deepseek.com/v1',
    model: 'deepseek-chat',
    needsKey: true,
  },
  {
    id: 'openai',
    name: 'OpenAI',
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
    needsKey: true,
  },
  {
    id: 'qwen',
    name: '通义千问 Qwen',
    baseUrl: 'https://dashscope.aliyuncs.com/compatible-mode/v1',
    model: 'qwen-plus',
    needsKey: true,
  },
  {
    id: 'kimi',
    name: 'Kimi (Moonshot)',
    baseUrl: 'https://api.moonshot.cn/v1',
    model: 'moonshot-v1-8k',
    needsKey: true,
  },
  {
    id: 'siliconflow',
    name: 'SiliconFlow',
    baseUrl: 'https://api.siliconflow.cn/v1',
    model: 'Qwen/Qwen2.5-72B-Instruct',
    needsKey: true,
  },
  {
    id: 'ollama',
    name: '本地 Ollama',
    baseUrl: 'http://localhost:11434/v1',
    model: 'qwen2.5:7b',
    needsKey: false,
  },
]

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '0.0.0.0', '::1', '[::1]'])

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

export function isLocalLlmUrl(raw: string): boolean {
  try {
    const host = new URL(raw.trim()).hostname.toLowerCase()
    return LOCAL_HOSTS.has(host) || host.endsWith('.local')
  } catch {
    return false
  }
}

export function isLlmConfigComplete(cfg: CustomLLMState): boolean {
  if (!cfg.enabled) return false
  if (!isValidHttpUrl(cfg.baseUrl)) return false
  if (!cfg.model.trim()) return false
  if (!cfg.apiKey.trim() && !isLocalLlmUrl(cfg.baseUrl)) return false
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
  return {
    'X-LLM-Base-URL': cfg.baseUrl.trim(),
    'X-LLM-API-Key': cfg.apiKey.trim() || 'ollama',
    'X-LLM-Model': cfg.model.trim(),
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
