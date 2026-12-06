<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import adminAxios from '@/utils/adminAxios'
import { toast } from '@/utils/toast'
import type { ResumeTemplate } from '@/stores/resumeTemplate'

type TemplateForm = {
  code: string
  name: string
  description: string
  category: string
  renderer_key: string
  status: 'DRAFT' | 'PUBLISHED' | 'ARCHIVED'
  sort_order: number
  supports_photo: boolean
  primary_color: string
  heading_color: string
  header_align: 'left' | 'center'
  margin_cm: number
}

const templates = ref<ResumeTemplate[]>([])
const loading = ref(false)
const saving = ref(false)
const editingId = ref<string | null>(null)
const showModal = ref(false)
const thumbnailFile = ref<File | null>(null)
const previewingId = ref<string | null>(null)

const emptyForm = (): TemplateForm => ({
  code: '', name: '', description: '', category: 'general', renderer_key: 'classic_single',
  status: 'DRAFT', sort_order: 0, supports_photo: true,
  primary_color: '#252525', heading_color: '#1a1a1a', header_align: 'center', margin_cm: 2,
})
const form = ref<TemplateForm>(emptyForm())
const title = computed(() => editingId.value ? '编辑简历模板' : '新建简历模板')

async function fetchTemplates() {
  loading.value = true
  try {
    const res = await adminAxios.get('/admin/resume-templates')
    templates.value = res.data
  } catch (e: any) {
    toast.error(e?.response?.data?.message || '模板加载失败')
  } finally {
    loading.value = false
  }
}

function openCreate() {
  editingId.value = null
  form.value = emptyForm()
  thumbnailFile.value = null
  showModal.value = true
}

function openEdit(item: ResumeTemplate) {
  const config = item.config_json || {}
  editingId.value = item.id
  form.value = {
    code: item.code,
    name: item.name,
    description: item.description || '',
    category: item.category,
    renderer_key: item.renderer_key,
    status: item.status as TemplateForm['status'],
    sort_order: item.sort_order,
    supports_photo: item.supports_photo,
    primary_color: String(config.primary_color || '#252525'),
    heading_color: String(config.heading_color || '#1a1a1a'),
    header_align: config.header_align === 'left' ? 'left' : 'center',
    margin_cm: Number(config.margin_cm || 2),
  }
  thumbnailFile.value = null
  showModal.value = true
}

function payload() {
  return {
    ...form.value,
    config_json: {
      primary_color: form.value.primary_color,
      heading_color: form.value.heading_color,
      section_line_color: form.value.primary_color,
      header_align: form.value.header_align,
      margin_cm: form.value.margin_cm,
    },
    primary_color: undefined,
    heading_color: undefined,
    header_align: undefined,
    margin_cm: undefined,
  }
}

async function save() {
  if (!form.value.name.trim() || (!editingId.value && !form.value.code.trim())) {
    toast.error('请填写模板名称和编码')
    return
  }
  saving.value = true
  try {
    const res = editingId.value
      ? await adminAxios.put(`/admin/resume-templates/${editingId.value}`, payload())
      : await adminAxios.post('/admin/resume-templates', payload())
    const id = res.data.id as string
    if (thumbnailFile.value) {
      const data = new FormData()
      data.append('file', thumbnailFile.value)
      await adminAxios.post(`/admin/resume-templates/${id}/thumbnail`, data)
    }
    showModal.value = false
    toast.success(editingId.value ? '模板已更新' : '模板已创建')
    await fetchTemplates()
  } catch (e: any) {
    toast.error(e?.response?.data?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

async function setDefault(item: ResumeTemplate) {
  try {
    await adminAxios.post(`/admin/resume-templates/${item.id}/set-default`)
    toast.success(`“${item.name}”已设为默认模板`)
    await fetchTemplates()
  } catch (e: any) {
    toast.error(e?.response?.data?.message || '设置失败')
  }
}

async function preview(item: ResumeTemplate) {
  previewingId.value = item.id
  try {
    const res = await adminAxios.post(`/admin/resume-templates/${item.id}/preview`)
    const url = res.data.preview_urls?.[0]
    if (url) window.open(url, '_blank')
    else toast.error('未生成预览图，请检查 LibreOffice 配置')
  } catch (e: any) {
    toast.error(e?.response?.data?.message || '预览生成失败')
  } finally {
    previewingId.value = null
  }
}

async function remove(item: ResumeTemplate) {
  if (!confirm(`确定删除草稿“${item.name}”吗？`)) return
  try {
    await adminAxios.delete(`/admin/resume-templates/${item.id}`)
    toast.success('模板已删除')
    await fetchTemplates()
  } catch (e: any) {
    toast.error(e?.response?.data?.message || '只有未使用的草稿模板可以删除')
  }
}

onMounted(fetchTemplates)
</script>

<template>
  <div class="templates-page">
    <header class="page-head">
      <div><h1>简历模板</h1><p>管理从 0 生成简历时可选的版式与展示顺序</p></div>
      <button class="primary" @click="openCreate">+ 新建模板</button>
    </header>

    <div v-if="loading" class="empty">正在加载…</div>
    <div v-else class="template-grid">
      <article v-for="item in templates" :key="item.id" class="template-card">
        <div class="cover">
          <img v-if="item.thumbnail_url" :src="item.thumbnail_url" :alt="item.name">
          <div v-else class="paper"><b>{{ item.name.slice(0, 1) }}</b><i></i><i></i><i></i></div>
          <span class="status" :class="item.status.toLowerCase()">{{ item.status }}</span>
        </div>
        <div class="card-body">
          <div class="name-row"><h3>{{ item.name }}</h3><span v-if="item.is_default">默认</span></div>
          <p>{{ item.description || '暂无说明' }}</p>
          <small>{{ item.code }} · {{ item.renderer_key }} · v{{ item.version }}</small>
          <div class="actions">
            <button @click="openEdit(item)">编辑</button>
            <button :disabled="previewingId === item.id" @click="preview(item)">{{ previewingId === item.id ? '生成中…' : '测试预览' }}</button>
            <button v-if="!item.is_default" @click="setDefault(item)">设为默认</button>
            <button v-if="item.status === 'DRAFT'" class="danger" @click="remove(item)">删除</button>
          </div>
        </div>
      </article>
    </div>

    <Teleport to="body">
      <div v-if="showModal" class="mask" @click.self="showModal = false">
        <div class="modal">
          <header><h2>{{ title }}</h2><button @click="showModal = false">×</button></header>
          <div class="form-grid">
            <label>模板名称<input v-model="form.name"></label>
            <label>模板编码<input v-model="form.code" :disabled="!!editingId" placeholder="business-blue"></label>
            <label class="wide">模板说明<input v-model="form.description"></label>
            <label>分类<input v-model="form.category"></label>
            <label>渲染器<select v-model="form.renderer_key"><option value="classic_single">经典单栏</option><option value="accent_single">强调色单栏</option><option value="compact_single">紧凑单栏</option></select></label>
            <label>状态<select v-model="form.status"><option value="DRAFT">草稿</option><option value="PUBLISHED">已发布</option><option value="ARCHIVED">已归档</option></select></label>
            <label>排序<input v-model.number="form.sort_order" type="number"></label>
            <label>主色<input v-model="form.primary_color" type="color"></label>
            <label>标题色<input v-model="form.heading_color" type="color"></label>
            <label>头部对齐<select v-model="form.header_align"><option value="center">居中</option><option value="left">左对齐</option></select></label>
            <label>页边距(cm)<input v-model.number="form.margin_cm" type="number" min="1" max="3" step="0.1"></label>
            <label>缩略图<input type="file" accept="image/png,image/jpeg,image/webp" @change="thumbnailFile = ($event.target as HTMLInputElement).files?.[0] || null"></label>
            <label class="check"><input v-model="form.supports_photo" type="checkbox">支持证件照</label>
          </div>
          <footer><button @click="showModal = false">取消</button><button class="primary" :disabled="saving" @click="save">{{ saving ? '保存中…' : '保存' }}</button></footer>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.templates-page { padding: 32px; color: #282620; }
.page-head { display: flex; justify-content: space-between; align-items: center; margin-bottom: 26px; }
.page-head h1 { margin: 0 0 6px; font-size: 28px; }.page-head p { margin: 0; color: #777269; }
button { border: 1px solid #d3cec4; border-radius: 7px; padding: 8px 12px; background: #fff; cursor: pointer; }
button:disabled { opacity: .55; cursor: not-allowed; }.primary { background: #292720; color: white; border-color: #292720; }.danger { color: #b24332; }
.template-grid { display: grid; grid-template-columns: repeat(auto-fill,minmax(270px,1fr)); gap: 18px; }
.template-card { overflow: hidden; background: white; border: 1px solid #ddd8ce; border-radius: 12px; box-shadow: 0 4px 16px rgba(0,0,0,.04); }
.cover { position: relative; height: 180px; background: #ece9e2; display: grid; place-items: center; }.cover img { width: 100%; height: 100%; object-fit: cover; object-position: top; }
.paper { width: 100px; height: 140px; padding: 16px; background: white; box-shadow: 0 4px 15px rgba(0,0,0,.13); }.paper b { display: block; text-align: center; font-size: 20px; margin-bottom: 15px; }.paper i { display:block; height: 4px; background:#dedbd4; margin:10px 0; border-left:16px solid #38352f; }
.status { position:absolute; right:10px; top:10px; padding:3px 8px; border-radius:99px; color:white; background:#807b72; font-size:10px; }.status.published{background:#26725f}.status.archived{background:#777}
.card-body { padding: 15px; }.name-row { display:flex; align-items:center; justify-content:space-between; gap:8px; }.name-row h3 { margin:0; }.name-row span{font-size:11px;color:#c24b2b}.card-body p{min-height:38px;color:#777269;font-size:13px}.card-body small{color:#99948b}.actions{display:flex;gap:7px;flex-wrap:wrap;margin-top:15px}
.empty { padding:50px;text-align:center;color:#777269 }.mask{position:fixed;inset:0;background:rgba(0,0,0,.45);display:grid;place-items:center;z-index:1200;padding:20px}.modal{width:min(720px,100%);max-height:90vh;overflow:auto;background:#f7f5f0;border-radius:14px;padding:22px}.modal>header,.modal>footer{display:flex;align-items:center;justify-content:space-between}.modal h2{margin:0}.modal>header button{border:0;background:transparent;font-size:24px}.form-grid{display:grid;grid-template-columns:1fr 1fr;gap:15px;margin:22px 0}.form-grid label{display:flex;flex-direction:column;gap:6px;font-size:13px}.form-grid input,.form-grid select{padding:9px;border:1px solid #d3cec4;border-radius:6px;background:white}.form-grid .wide{grid-column:1/-1}.form-grid .check{flex-direction:row;align-items:center}.modal>footer{justify-content:flex-end;gap:10px}
</style>
