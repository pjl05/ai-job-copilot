import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import axios from 'axios'

export interface ResumeTemplate {
  id: string
  code: string
  name: string
  description: string | null
  category: string
  renderer_key: string
  config_json: Record<string, unknown>
  thumbnail_url: string | null
  status: string
  is_default: boolean
  sort_order: number
  supports_photo: boolean
  version: number
}

export const useResumeTemplateStore = defineStore('resumeTemplate', () => {
  const templates = ref<ResumeTemplate[]>([])
  const loading = ref(false)
  const loaded = ref(false)
  const selectedTemplateId = ref<string | null>(null)

  const selectedTemplate = computed(
    () => templates.value.find((item) => item.id === selectedTemplateId.value) || null,
  )

  async function loadTemplates(force = false) {
    if (loaded.value && !force) return
    loading.value = true
    try {
      const res = await axios.get('/api/v1/resume-templates')
      templates.value = res.data as ResumeTemplate[]
      if (!templates.value.some((item) => item.id === selectedTemplateId.value)) {
        selectedTemplateId.value =
          templates.value.find((item) => item.is_default)?.id || templates.value[0]?.id || null
      }
      loaded.value = true
    } finally {
      loading.value = false
    }
  }

  return { templates, loading, loaded, selectedTemplateId, selectedTemplate, loadTemplates }
})
