<script setup lang="ts">
/**
 * LlmSettingsModal — AI 模型设置弹窗
 *
 * 支持在「平台默认模型（使用账户额度）」与「自定义 AI 模型（自带 API Key）」之间切换。
 * 自定义模式下保留常见厂商预设并支持「+ 自定义模型」与「完整 URL」直连模式。
 * 用户填写的 API Key 仅保存在当前浏览器的 localStorage 中，不上传入库。
 */
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import axios from 'axios'
import {
  LLM_DISPLAY_NAME_MAX_LENGTH,
  LLM_PRESETS,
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
  presetId: llmStore.state.presetId || 'custom',
  baseUrl: llmStore.state.baseUrl,
  apiKey: llmStore.state.apiKey,
  model: llmStore.state.model,
  fullUrl: llmStore.state.fullUrl,
  displayName: llmStore.state.displayName,
})

const showApiKey = ref(false)
const testing = ref(false)
const testResult = ref<{ ok: boolean; text: string } | null>(null)
const formError = ref('')

const isCustomPresetSelected = computed(() => form.presetId === 'custom')

const effectiveUrlPreview = computed(() => {
  const raw = form.baseUrl.trim()
  if (!isValidHttpUrl(raw)) return ''
  if (form.fullUrl) return raw
  try {
    const parsed = new URL(raw)
    let path = parsed.pathname.replace(/\/+$/, '')
    if (path.endsWith('/chat/completions')) {
      path = path.slice(0, -'/chat/completions'.length).replace(/\/+$/, '')
    }
    if (!path) {
      path = '/v1'
    }
    return `${parsed.protocol}//${parsed.host}${path}/chat/completions`
  } catch {
    return ''
  }
})

function selectMode(useCustom: boolean) {
  form.enabled = useCustom
  formError.value = ''
  testResult.value = null
}

function applyPreset(preset: LLMPreset) {
  form.enabled = true
  form.presetId = preset.id
  form.baseUrl = preset.baseUrl
  form.model = preset.model
  form.fullUrl = false
  formError.value = ''
  testResult.value = null
}

function selectCustomPreset() {
  const wasPreset = form.presetId !== 'custom'
  if (wasPreset) {
    const matched = LLM_PRESETS.find((p) => p.id === form.presetId)
    if (
      matched &&
      !form.fullUrl &&
      form.baseUrl.trim() === matched.baseUrl &&
      form.model.trim() === matched.model
    ) {
      form.baseUrl = ''
      form.model = ''
      form.displayName = ''
      form.fullUrl = false
    }
  }
  form.enabled = true
  form.presetId = 'custom'
  formError.value = ''
  testResult.value = null
}

function syncPresetMatch() {
  if (form.fullUrl) {
    form.presetId = 'custom'
    return
  }
  const matched = LLM_PRESETS.find(
    (p) => p.baseUrl === form.baseUrl.trim() && p.model === form.model.trim(),
  )
  form.presetId = matched ? matched.id : 'custom'
}

function onDisplayNameInput(e: Event) {
  const target = e.target as HTMLInputElement
  if (target.value.length > LLM_DISPLAY_NAME_MAX_LENGTH) {
    form.displayName = target.value.slice(0, LLM_DISPLAY_NAME_MAX_LENGTH)
  }
}

function validateCustomForm(): string | null {
  if (!isValidHttpUrl(form.baseUrl)) {
    return form.fullUrl
      ? '请输入合法的 http:// 或 https:// 完整请求地址'
      : '请输入合法的 http:// 或 https:// 请求地址'
  }
  if (!form.model.trim()) {
    return '请填写模型 ID'
  }
  if (!form.apiKey.trim()) {
    return '请填写 API 密钥'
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
        full_url: form.fullUrl,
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

  const displayName = form.displayName.trim().slice(0, LLM_DISPLAY_NAME_MAX_LENGTH)
  llmStore.saveConfig({
    enabled: true,
    presetId: form.presetId,
    baseUrl: form.baseUrl,
    apiKey: form.apiKey,
    model: form.model,
    fullUrl: form.fullUrl,
    displayName,
  })
  const label = displayName || form.model.trim()
  toast.success(`已启用自定义模型：${label}`)
  emit('close')
}

function handleReset() {
  form.presetId = 'custom'
  form.baseUrl = ''
  form.apiKey = ''
  form.model = ''
  form.fullUrl = false
  form.displayName = ''
  formError.value = ''
  testResult.value = null
  llmStore.clearConfig()
  toast.success('已重置本地模型配置')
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
              <p class="llm-subtitle">切换平台默认配额或配置个人 OpenAI 兼容模型</p>
            </div>
            <button class="modal-close" aria-label="关闭" @click="emit('close')">✕</button>
          </div>

          <div class="modal-body llm-body">
            <div class="llm-privacy-note">
              <span class="llm-privacy-icon" aria-hidden="true">🔒</span>
              <span>
                您的 API 密钥<strong>仅保存在当前浏览器本地（localStorage）</strong>，不会上传至服务端数据库；仅在发起 AI 请求时通过请求头代理转发。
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
                <div class="llm-mode-desc">自带 API 密钥（支持主流预设与自定义端点）</div>
              </button>
            </div>

            <!-- 自定义配置表单 -->
            <template v-if="form.enabled">
              <div class="llm-presets">
                <span class="llm-presets-label">厂商预设与自定义</span>
                <div class="llm-presets-list">
                  <button
                    v-for="p in LLM_PRESETS"
                    :key="p.id"
                    type="button"
                    class="llm-preset-btn"
                    :class="{ 'is-selected': form.presetId === p.id }"
                    @click="applyPreset(p)"
                  >
                    {{ p.name }}
                  </button>
                  <button
                    type="button"
                    class="llm-preset-btn is-custom-btn"
                    :class="{ 'is-selected': isCustomPresetSelected }"
                    @click="selectCustomPreset"
                  >
                    + 自定义模型
                  </button>
                </div>
              </div>

              <div class="llm-form-panel">
                <!-- 1. API 格式 -->
                <div class="form-group">
                  <label class="form-label"><span class="req-star">*</span> API 格式</label>
                  <div class="llm-select-wrap">
                    <select class="input-paper llm-select" disabled aria-label="API 格式">
                      <option value="openai-chat" selected>OpenAI Chat Completions 格式</option>
                    </select>
                    <svg
                      class="llm-select-chevron"
                      viewBox="0 0 24 24"
                      fill="none"
                      stroke="currentColor"
                      stroke-width="2"
                      stroke-linecap="round"
                      stroke-linejoin="round"
                      aria-hidden="true"
                    >
                      <polyline points="6 9 12 15 18 9" />
                    </svg>
                  </div>
                </div>

                <!-- 2. 自定义请求地址 + 完整 URL 开关 -->
                <div class="form-group">
                  <div class="llm-label-row">
                    <label class="form-label" for="llm-base-url-input">
                      <span class="req-star">*</span> 自定义请求地址
                    </label>
                    <label class="llm-switch" title="开启后将按完整请求地址直接请求，不再自动补充 /v1 或 /chat/completions">
                      <input
                        v-model="form.fullUrl"
                        type="checkbox"
                        class="llm-switch-input"
                        @change="syncPresetMatch"
                      />
                      <span class="llm-switch-track" aria-hidden="true">
                        <span class="llm-switch-thumb"></span>
                      </span>
                      <span class="llm-switch-text">完整 URL</span>
                    </label>
                  </div>
                  <input
                    id="llm-base-url-input"
                    v-model="form.baseUrl"
                    type="url"
                    class="input-paper llm-field-input"
                    :placeholder="
                      form.fullUrl
                        ? 'https://api.example.com/v1/chat/completions'
                        : 'https://api.deepseek.com/v1'
                    "
                    @input="syncPresetMatch"
                  />
                  <p class="llm-field-hint">
                    关闭时会自动补充 <code>/chat/completions</code>；开启后按完整请求地址直接请求
                  </p>
                  <p v-if="effectiveUrlPreview" class="llm-url-preview">
                    实际请求地址：<code>{{ effectiveUrlPreview }}</code>
                  </p>
                </div>

                <!-- 3. 模型 ID -->
                <div class="form-group">
                  <label class="form-label" for="llm-model-id-input">
                    <span class="req-star">*</span> 模型 ID
                  </label>
                  <input
                    id="llm-model-id-input"
                    v-model="form.model"
                    type="text"
                    class="input-paper llm-field-input"
                    placeholder="例如 deepseek-chat / gpt-4o-mini / qwen-plus"
                    @input="syncPresetMatch"
                  />
                </div>

                <!-- 4. 模型展示名称 -->
                <div class="form-group">
                  <label class="form-label" for="llm-display-name-input">
                    模型展示名称 <span class="llm-optional">（可选，默认显示模型 ID）</span>
                  </label>
                  <div class="llm-counter-wrap">
                    <input
                      id="llm-display-name-input"
                      v-model="form.displayName"
                      type="text"
                      :maxlength="LLM_DISPLAY_NAME_MAX_LENGTH"
                      class="input-paper llm-field-input llm-counter-input"
                      :placeholder="form.model.trim() || '默认显示模型 ID'"
                      @input="onDisplayNameInput"
                    />
                    <span class="llm-char-count">
                      {{ form.displayName.length }}/{{ LLM_DISPLAY_NAME_MAX_LENGTH }}
                    </span>
                  </div>
                </div>

                <!-- 5. API 密钥 -->
                <div class="form-group">
                  <label class="form-label" for="llm-api-key-input">
                    <span class="req-star">*</span> API 密钥
                  </label>
                  <div class="llm-key-wrap">
                    <input
                      id="llm-api-key-input"
                      v-model="form.apiKey"
                      :type="showApiKey ? 'text' : 'password'"
                      class="input-paper llm-field-input llm-key-input"
                      placeholder="sk-..."
                      autocomplete="off"
                    />
                    <button
                      type="button"
                      class="llm-key-eye"
                      :aria-label="showApiKey ? '隐藏 API 密钥' : '显示 API 密钥'"
                      :title="showApiKey ? '隐藏密钥' : '显示密钥'"
                      @click="showApiKey = !showApiKey"
                    >
                      <svg
                        v-if="!showApiKey"
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="2"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z" />
                        <circle cx="12" cy="12" r="3" />
                      </svg>
                      <svg
                        v-else
                        viewBox="0 0 24 24"
                        fill="none"
                        stroke="currentColor"
                        stroke-width="2"
                        stroke-linecap="round"
                        stroke-linejoin="round"
                        aria-hidden="true"
                      >
                        <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94" />
                        <path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19" />
                        <path d="M14.12 14.12a3 3 0 1 1-4.24-4.24" />
                        <line x1="1" y1="1" x2="23" y2="23" />
                      </svg>
                    </button>
                  </div>
                </div>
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
                <span class="llm-test-hint">
                  连通性测试会发起一次真实请求，会消耗少量模型 Token
                </span>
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
              type="button"
              class="btn btn-ghost-line llm-reset-btn"
              @click="handleReset"
            >
              重置
            </button>
            <div class="llm-foot-right">
              <button type="button" class="btn btn-ghost-line llm-cancel-btn" @click="emit('close')">
                取消
              </button>
              <button type="button" class="btn btn-primary llm-save-btn" @click="handleSave">
                保存配置 <span class="arrow">→</span>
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
  max-width: 590px;
  max-height: 92vh;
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
  padding: 11px 14px;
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
  gap: 7px;
}

.llm-presets-label {
  font-size: 11.5px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.65);
}

.llm-presets-list {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.llm-preset-btn {
  padding: 5px 11px;
  font-size: 12px;
  font-weight: 500;
  border-radius: 999px;
  border: 1px solid rgba(42, 40, 37, 0.22);
  background: rgba(255, 255, 255, 0.88);
  color: rgba(42, 40, 37, 0.85);
  cursor: pointer;
  transition: all 0.14s ease;
}

.llm-preset-btn:hover {
  border-color: rgba(42, 40, 37, 0.72);
}

.llm-preset-btn.is-custom-btn {
  border-style: dashed;
  border-color: rgba(8, 145, 178, 0.55);
  color: #0e7490;
  background: rgba(8, 145, 178, 0.05);
  font-weight: 600;
}

.llm-preset-btn.is-selected {
  background: rgba(42, 40, 37, 0.94);
  color: #fcf9f2;
  border-style: solid;
  border-color: rgba(42, 40, 37, 0.94);
}

.llm-form-panel {
  display: flex;
  flex-direction: column;
  gap: 13px;
  padding: 14px 15px;
  border-radius: 10px;
  background: rgba(255, 255, 255, 0.72);
  border: 1px solid rgba(42, 40, 37, 0.14);
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.form-label {
  font-size: 12.5px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.88);
}

.req-star {
  color: #dc2626;
  margin-right: 2px;
}

.llm-optional {
  font-weight: 400;
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.52);
}

.llm-field-input {
  padding: 10px 12px;
  font-size: 13.5px;
  background: #ffffff;
  border-radius: 6px;
}

.llm-select-wrap {
  position: relative;
  display: flex;
  align-items: center;
}

.llm-select {
  padding: 10px 34px 10px 12px;
  font-size: 13.5px;
  border-radius: 6px;
  appearance: none;
  background: rgba(42, 40, 37, 0.04);
  color: rgba(42, 40, 37, 0.88);
  cursor: not-allowed;
  opacity: 1;
}

.llm-select-chevron {
  position: absolute;
  right: 11px;
  width: 15px;
  height: 15px;
  color: rgba(42, 40, 37, 0.45);
  pointer-events: none;
}

.llm-label-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.llm-switch {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  cursor: pointer;
  user-select: none;
}

.llm-switch-input {
  position: absolute;
  opacity: 0;
  width: 0;
  height: 0;
}

.llm-switch-track {
  position: relative;
  width: 34px;
  height: 19px;
  border-radius: 999px;
  background: rgba(42, 40, 37, 0.22);
  transition: background 0.18s ease;
}

.llm-switch-thumb {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 15px;
  height: 15px;
  border-radius: 50%;
  background: #ffffff;
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.2);
  transition: transform 0.18s ease;
}

.llm-switch-input:checked + .llm-switch-track {
  background: #0891b2;
}

.llm-switch-input:checked + .llm-switch-track .llm-switch-thumb {
  transform: translateX(15px);
}

.llm-switch-text {
  font-size: 12px;
  font-weight: 600;
  color: rgba(42, 40, 37, 0.78);
}

.llm-field-hint {
  margin: 0;
  font-size: 11.5px;
  line-height: 1.45;
  color: rgba(42, 40, 37, 0.56);
}

.llm-field-hint code,
.llm-url-preview code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  font-size: 11px;
  padding: 1px 4px;
  border-radius: 4px;
  background: rgba(42, 40, 37, 0.06);
  color: rgba(42, 40, 37, 0.85);
}

.llm-url-preview {
  margin: 0;
  font-size: 11px;
  line-height: 1.45;
  color: #0e7490;
  word-break: break-all;
}

.llm-counter-wrap,
.llm-key-wrap {
  position: relative;
  display: flex;
  align-items: center;
}

.llm-counter-input {
  padding-right: 54px;
}

.llm-char-count {
  position: absolute;
  right: 11px;
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.45);
  pointer-events: none;
  font-variant-numeric: tabular-nums;
}

.llm-key-input {
  padding-right: 40px;
}

.llm-key-eye {
  position: absolute;
  right: 6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  padding: 0;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: rgba(42, 40, 37, 0.55);
  cursor: pointer;
}

.llm-key-eye:hover {
  background: rgba(42, 40, 37, 0.07);
  color: rgba(42, 40, 37, 0.9);
}

.llm-key-eye svg {
  width: 16px;
  height: 16px;
}

.llm-test-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.llm-test-btn {
  font-size: 12.5px;
  padding: 8px 14px;
}

.llm-test-hint {
  font-size: 11.5px;
  color: rgba(42, 40, 37, 0.56);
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
  padding: 13px 22px;
  border-top: 1px solid rgba(42, 40, 37, 0.1);
  background: rgba(42, 40, 37, 0.02);
}

.llm-foot-right {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-left: auto;
}

.llm-reset-btn,
.llm-cancel-btn {
  padding: 9px 16px;
  font-size: 13px;
}

.llm-save-btn {
  padding: 10px 20px;
  font-size: 13.5px;
}

@media (max-width: 540px) {
  .llm-mode-grid {
    grid-template-columns: 1fr;
  }
}
</style>
