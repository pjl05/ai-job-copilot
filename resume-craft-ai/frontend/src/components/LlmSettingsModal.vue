<script setup lang="ts">
/**
 * LlmSettingsModal — AI 模型设置弹窗
 *
 * 支持在「平台默认模型（使用账户额度）」与「自定义 AI 模型（自带 API Key / 本地模型）」之间切换。
 * 用户填写的 API Key 仅保存在当前浏览器的 localStorage 中，不上传入库。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import axios from 'axios'
import {
  LLM_PRESETS,
  isLocalLlmUrl,
  isValidHttpUrl,
  useLlmConfigStore,
  type LLMPreset,
} from '@/stores/llmConfig'
import { toast } from '@/utils/toast'

const emit = defineEmits<{
  (e: 'close'): void
}>()

const llmStore = useLlmConfigStore()

const form = reactive({
  enabled: llmStore.state.enabled,
  baseUrl: llmStore.state.baseUrl,
  apiKey: llmStore.state.apiKey,
  model: llmStore.state.model,
})

const showApiKey = ref(false)
const testing = ref(false)
const testResult = ref<{ ok: boolean; text: string } | null>(null)
const formError = ref('')

const isLocal = computed(() => isLocalLlmUrl(form.baseUrl))

function selectMode(useCustom: boolean) {
  form.enabled = useCustom
  formError.value = ''
  testResult.value = null
}

function applyPreset(preset: LLMPreset) {
  form.enabled = true
  form.baseUrl = preset.baseUrl
  form.model = preset.model
  if (!preset.needsKey && !form.apiKey) {
    form.apiKey = ''
  }
  formError.value = ''
  testResult.value = null
}

function validateCustomForm(): string | null {
  if (!isValidHttpUrl(form.baseUrl)) {
    return '请输入合法的 http:// 或 https:// Base URL'
  }
  if (!form.model.trim()) {
    return '请填写模型名称（Model）'
  }
  if (!form.apiKey.trim() && !isLocal.value) {
    return '远程模型服务必须填写 API Key（本地 Ollama/vLLM 可留空）'
  }
  return null
}

async function handleTestConnection() {
  formError.value = ''
  testResult.value = null
  const err = validateCustomForm()
  if (err) {
    formError.value = err
    return
  }

  testing.value = true
  try {
    const { data } = await axios.post<{
      ok: boolean
      message: string
      model: string
      normalized_base_url: string
      latency_ms?: number | null
    }>(
      '/api/v1/llm/test',
      {
        base_url: form.baseUrl.trim(),
        api_key: form.apiKey.trim(),
        model: form.model.trim(),
      },
      { timeout: 25000 },
    )
    const latency = data.latency_ms != null ? ` · ${data.latency_ms}ms` : ''
    testResult.value = {
      ok: data.ok,
      text: `${data.message}${latency}（端点：${data.normalized_base_url}）`,
    }
  } catch (e: any) {
    const msg = e?.response?.data?.message || e?.message || '连接测试请求失败'
    testResult.value = { ok: false, text: msg }
  } finally {
    testing.value = false
  }
}

function handleSave() {
  formError.value = ''
  if (!form.enabled) {
    llmStore.disableCustomModel()
    toast.success('已切换为平台默认模型')
    emit('close')
    return
  }

  const err = validateCustomForm()
  if (err) {
    formError.value = err
    return
  }

  llmStore.saveConfig({
    enabled: true,
    baseUrl: form.baseUrl,
    apiKey: form.apiKey,
    model: form.model,
  })
  toast.success(`已启用自定义模型：${form.model.trim()}`)
  emit('close')
}

function handleClearAndUseDefault() {
  llmStore.clearConfig()
  toast.success('已清除本地配置并恢复平台默认模型')
  emit('close')
}

function onKeydown(e: KeyboardEvent) {
  if (e.key === 'Escape') emit('close')
}

onMounted(() => document.addEventListener('keydown', onKeydown))
onBeforeUnmount(() => document.removeEventListener('keydown', onKeydown))
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div class="modal-mask" @click.self="emit('close')">
        <div class="modal llm-modal" role="dialog" aria-modal="true" aria-labelledby="llm-modal-title">
          <div class="modal-head">
            <div>
              <h3 id="llm-modal-title" class="modal-title font-display">AI 模型设置</h3>
              <p class="llm-subtitle">切换平台默认配额或使用个人 OpenAI 兼容模型</p>
            </div>
            <button class="modal-close" aria-label="关闭" @click="emit('close')">✕</button>
          </div>

          <div class="modal-body llm-body">
            <div class="llm-privacy-note">
              <span class="llm-privacy-icon" aria-hidden="true">🔒</span>
              <span>
                您的 API Key <strong>仅保存在当前浏览器本地（localStorage）</strong>，不会上传至服务端数据库；仅在发起 AI 请求时通过请求头代理转发。
              </span>
            </div>

            <!-- 模式切换 -->
            <div class="llm-mode-grid">
              <button
                type="button"
                class="llm-mode-card"
                :class="{ 'is-active': !form.enabled }"
                @click="selectMode(false)"
              >
                <div class="llm-mode-title">平台默认模型</div>
                <div class="llm-mode-desc">使用服务端默认模型与账户配额</div>
              </button>
              <button
                type="button"
                class="llm-mode-card"
                :class="{ 'is-active': form.enabled }"
                @click="selectMode(true)"
              >
                <div class="llm-mode-title">自定义 AI 模型</div>
                <div class="llm-mode-desc">自带 API Key 或本地 Ollama（不消耗平台配额）</div>
              </button>
            </div>

            <!-- 自定义配置表单 -->
            <template v-if="form.enabled">
              <div class="llm-presets">
                <span class="llm-presets-label">常用预设</span>
                <div class="llm-presets-list">
                  <button
                    v-for="p in LLM_PRESETS"
                    :key="p.id"
                    type="button"
                    class="llm-preset-btn"
                    :class="{ 'is-selected': form.baseUrl.trim() === p.baseUrl && form.model.trim() === p.model }"
                    @click="applyPreset(p)"
                  >
                    {{ p.name }}
                  </button>
                </div>
              </div>

              <div class="form-group">
                <label class="form-label">Base URL（OpenAI 兼容接口地址）</label>
                <input
                  v-model="form.baseUrl"
                  type="url"
                  class="input-paper"
                  placeholder="例如 https://api.deepseek.com/v1 或 http://localhost:11434/v1"
                />
              </div>

              <div class="form-group">
                <label class="form-label">
                  API Key
                  <span v-if="isLocal" class="llm-label-hint">（本地地址可留空，将自动使用 ollama 占位）</span>
                </label>
                <div class="llm-key-wrap">
                  <input
                    v-model="form.apiKey"
                    :type="showApiKey ? 'text' : 'password'"
                    class="input-paper llm-key-input"
                    :placeholder="isLocal ? '本地模型可留空' : 'sk-...'"
                    autocomplete="off"
                  />
                  <button
                    type="button"
                    class="llm-key-toggle"
                    @click="showApiKey = !showApiKey"
                  >
                    {{ showApiKey ? '隐藏' : '显示' }}
                  </button>
                </div>
              </div>

              <div class="form-group">
                <label class="form-label">Model（模型名称）</label>
                <input
                  v-model="form.model"
                  type="text"
                  class="input-paper"
                  placeholder="例如 deepseek-chat / gpt-4o-mini / qwen-plus / qwen2.5:7b"
                />
              </div>

              <div class="llm-test-row">
                <button
                  type="button"
                  class="btn btn-ghost-line llm-test-btn"
                  :disabled="testing"
                  @click="handleTestConnection"
                >
                  {{ testing ? '测试连接中...' : '测试连接' }}
                </button>
              </div>

              <div
                v-if="testResult"
                class="llm-test-result"
                :class="testResult.ok ? 'is-ok' : 'is-err'"
              >
                {{ testResult.text }}
              </div>
              <div v-if="formError" class="error-message">{{ formError }}</div>
            </template>

            <div v-else class="llm-default-box">
              当前将使用平台服务端配置的默认 AI 模型，并按您的订阅/体验套餐配额进行统计。
            </div>
          </div>

          <div class="modal-foot llm-foot">
            <button
              v-if="llmStore.state.baseUrl || llmStore.state.apiKey || llmStore.state.model"
              type="button"
              class="btn btn-ghost-line llm-clear-btn"
              @click="handleClearAndUseDefault"
            >
              清空本地配置
            </button>
            <div class="llm-foot-right">
              <button type="button" class="btn btn-ghost-line" @click="emit('close')">取消</button>
              <button type="button" class="btn btn-primary" @click="handleSave">
                保存设置 <span class="arrow">→</span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>
</template>

<style scoped>
.modal-mask {
  position: fixed;
  inset: 0;
  z-index: 1050;
  background: rgba(10, 14, 26, 0.6);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.llm-modal {
  width: 100%;
  max-width: 560px;
  max-height: 90vh;
  display: flex;
  flex-direction: column;
  background: #fcf9f2;
  border: 1.5px solid rgba(42, 40, 37, 0.9);
  border-radius: 12px;
  box-shadow: 6px 6px 0 rgba(42, 40, 37, 0.9);
  overflow: hidden;
}

.modal-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  padding: 18px 22px 14px;
  border-bottom: 1px solid rgba(42, 40, 37, 0.1);
}

.modal-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: rgba(42, 40, 37, 0.95);
}

.llm-subtitle {
  margin: 4px 0 0;
  font-size: 12px;
  color: rgba(42, 40, 37, 0.58);
}

.modal-close {
  border: none;
  background: transparent;
  font-size: 16px;
  color: rgba(42, 40, 37, 0.55);
  cursor: pointer;
  padding: 4px 6px;
  border-radius: 6px;
}

.modal-close:hover {
  background: rgba(42, 40, 37, 0.08);
  color: rgba(42, 40, 37, 0.95);
}

.llm-body {
  padding: 16px 22px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.llm-privacy-note {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  padding: 10px 12px;
  border-radius: 8px;
  background: rgba(8, 145, 178, 0.08);
  border: 1px solid rgba(8, 145, 178, 0.22);
  font-size: 12px;
  line-height: 1.55;
  color: rgba(30, 41, 59, 0.88);
}

.llm-mode-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.llm-mode-card {
  text-align: left;
  padding: 12px 14px;
  border-radius: 8px;
  border: 1.5px solid rgba(42, 40, 37, 0.18);
  background: rgba(255, 255, 255, 0.7);
  cursor: pointer;
  transition: all 0.15s ease;
}

.llm-mode-card:hover {
  border-color: rgba(42, 40, 37, 0.5);
}

.llm-mode-card.is-active {
  border-color: rgba(42, 40, 37, 0.95);
  background: #ffffff;
  box-shadow: 3px 3px 0 rgba(42, 40, 37, 0.9);
}

.llm-mode-title {
  font-size: 13.5px;
  font-weight: 700;
  color: rgba(42, 40, 37, 0.92);
}

.llm-mode-desc {
  margin-top: 4px;
  font-size: 11.5px;
  line-height: 1.45;
  color: rgba(42, 40, 37, 0.6);
}

.llm-presets {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.llm-presets-label {
  font-size: 11.5px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.65);
}

.llm-presets-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.llm-preset-btn {
  padding: 4px 10px;
  font-size: 12px;
  border-radius: 999px;
  border: 1px solid rgba(42, 40, 37, 0.22);
  background: rgba(255, 255, 255, 0.8);
  color: rgba(42, 40, 37, 0.82);
  cursor: pointer;
  transition: all 0.14s;
}

.llm-preset-btn:hover {
  border-color: rgba(42, 40, 37, 0.7);
}

.llm-preset-btn.is-selected {
  background: rgba(42, 40, 37, 0.92);
  color: #fcf9f2;
  border-color: rgba(42, 40, 37, 0.92);
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.form-label {
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.85);
}

.llm-label-hint {
  font-weight: 400;
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.55);
}

.llm-key-wrap {
  display: flex;
  align-items: center;
  gap: 8px;
}

.llm-key-input {
  flex: 1;
}

.llm-key-toggle {
  padding: 8px 12px;
  font-size: 12px;
  border-radius: 6px;
  border: 1px solid rgba(42, 40, 37, 0.25);
  background: transparent;
  color: rgba(42, 40, 37, 0.78);
  cursor: pointer;
  white-space: nowrap;
}

.llm-key-toggle:hover {
  background: rgba(42, 40, 37, 0.06);
}

.llm-test-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.llm-test-btn {
  font-size: 12.5px;
  padding: 7px 14px;
}

.llm-test-result {
  padding: 9px 12px;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
}

.llm-test-result.is-ok {
  background: rgba(22, 163, 74, 0.1);
  border: 1px solid rgba(22, 163, 74, 0.3);
  color: #166534;
}

.llm-test-result.is-err {
  background: rgba(220, 38, 38, 0.08);
  border: 1px solid rgba(220, 38, 38, 0.28);
  color: #b91c1c;
}

.llm-default-box {
  padding: 14px;
  border-radius: 8px;
  background: rgba(42, 40, 37, 0.04);
  border: 1px dashed rgba(42, 40, 37, 0.2);
  font-size: 13px;
  line-height: 1.6;
  color: rgba(42, 40, 37, 0.72);
}

.error-message {
  font-size: 12.5px;
  color: #dc2626;
}

.llm-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 14px 22px;
  border-top: 1px solid rgba(42, 40, 37, 0.1);
  background: rgba(42, 40, 37, 0.02);
}

.llm-foot-right {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.llm-clear-btn {
  color: #dc2626;
  border-color: rgba(220, 38, 38, 0.35);
}

@media (max-width: 520px) {
  .llm-mode-grid {
    grid-template-columns: 1fr;
  }
}
</style>
