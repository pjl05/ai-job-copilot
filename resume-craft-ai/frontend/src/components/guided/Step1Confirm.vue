<script setup lang="ts">
/**
 * Step1Confirm —— 基础信息确认
 * --------------------------------------------------------------
 * 从 userProfileSource store 读取 4 类信息（基本/教育/奖项/社交），
 * 默认只读展示；点击「编辑」可就地修改，blur 时 PATCH /profile-source。
 *
 * profile 是唯一事实源（后端 service 在 Step2/5/8 直接从 DB 读，
 * 不缓存在 guided session），所以这里编辑直接写 profile-source。
 */
import { computed, reactive, ref, watch } from 'vue'
import { useUserProfileSourceStore } from '../../stores/userProfileSource'
import type { BasicBlock, EducationItem, SocialItem } from '../../stores/userProfileSource'
import MonthPicker from '../common/MonthPicker.vue'
import DayPicker from '../common/DayPicker.vue'

const store = useUserProfileSourceStore()

const editing = ref<'basic' | 'education' | 'awards' | 'socials' | null>(null)

// 本地编辑副本（进入编辑时从 store 拷贝，blur 时回写）
const basicDraft = reactive<BasicBlock>(emptyBasic())
const educationDraft = ref<EducationItem[]>([emptyEducation()])
const awardsDraft = ref('')
const socialsDraft = ref<SocialItem[]>([emptySocial()])

function emptyBasic(): BasicBlock {
  return { name: '', gender: '', birth: '', phone: '', email: '', location: '', hukou: '', politics: '', nationality: '', hometown: '' }
}
function emptyEducation(): EducationItem {
  return { school: '', degree: '', major: '', major_courses: '', start: '', end: '', gpa: '' }
}
function emptySocial(): SocialItem {
  return { platform: '', account: '', url: '' }
}

// 教育的「结束」字段支持 "至今" 语义。
// MonthPicker 不直接写 e.end，而是把"是否至今" 存在这个本地 map 里。
const eduEndPresent = reactive<Record<number, boolean>>({})

const profile = computed(() => store.source)

// —— 进入编辑：拷贝当前值 ——
function startEdit(block: 'basic' | 'education' | 'awards' | 'socials') {
  editing.value = block
  if (block === 'basic') {
    Object.assign(basicDraft, emptyBasic(), profile.value.basic)
  } else if (block === 'education') {
    const src = profile.value.education.length ? profile.value.education : [emptyEducation()]
    educationDraft.value = JSON.parse(JSON.stringify(src))
    // 把现有 "至今" 标记（end === '至今' / 'present' / 空但说明在校）
    // 翻译成本地 present 标志。约定：end 为空字符串视为未填；
    // 我们不在后端数据里额外加字段，所以只识别'至今' 字面量。
    for (let i = 0; i < educationDraft.value.length; i++) {
      const e = educationDraft.value[i]
      if (e.end === '至今' || e.end === 'present') {
        eduEndPresent[i] = true
        // 保留原 end 字符串用于兼容；若原本就是空，就置空
        if (e.end === 'present') e.end = ''
      } else {
        eduEndPresent[i] = false
      }
    }
  } else if (block === 'awards') {
    awardsDraft.value = profile.value.awards_text || ''
  } else if (block === 'socials') {
    socialsDraft.value = JSON.parse(JSON.stringify(profile.value.socials.length ? profile.value.socials : [emptySocial()]))
  }
}

async function saveBasic() {
  editing.value = null
  await store.patchBasic({ ...basicDraft })
}
async function saveEducation() {
  // 把 "至今" 标志写回成 end 字面量，过滤完全空的行
  const out = educationDraft.value.map((e, i) => {
    if (eduEndPresent[i]) {
      // "至今"：保留 e.end 原值（来自 v-model），但替换标记为字面量
      return { ...e, end: '至今' }
    }
    return e
  }).filter((e) => e.school || e.major)
  editing.value = null
  await store.patchEducation(out.length ? out : [emptyEducation()])
}
async function saveAwards() {
  editing.value = null
  await store.patchAwards(awardsDraft.value)
}
async function saveSocials() {
  const cleaned = socialsDraft.value.filter((s) => s.platform || s.account)
  editing.value = null
  await store.patchSocials(cleaned.length ? cleaned : [emptySocial()])
}

function addEducation() {
  educationDraft.value.push(emptyEducation())
}
function removeEducation(i: number) {
  educationDraft.value.splice(i, 1)
}
function addSocial() {
  socialsDraft.value.push(emptySocial())
}
function removeSocial(i: number) {
  socialsDraft.value.splice(i, 1)
}

// 确保首次加载
if (!store.loaded) {
  void store.fetchSource().catch(() => {})
}
</script>

<template>
  <div class="s1">
    <header class="s1-head">
      <h2 class="s1-title">确认你的个人信息</h2>
      <p class="s1-desc">这些信息来自你刚填写的个人资料，确认无误后继续。点击卡片可修改。</p>
    </header>

    <!-- 基本信息 -->
    <section class="s1-card" :class="{ editing: editing === 'basic' }">
      <div class="s1-card-head">
        <span class="mono-tag mono-tag-accent">01 · 基本信息</span>
        <button v-if="editing !== 'basic'" class="s1-edit" type="button" @click="startEdit('basic')">编辑</button>
      </div>
      <dl v-if="editing !== 'basic'" class="s1-grid">
        <div><dt>姓名</dt><dd>{{ profile.basic.name || '—' }}</dd></div>
        <div><dt>性别</dt><dd>{{ profile.basic.gender || '—' }}</dd></div>
        <div><dt>手机</dt><dd>{{ profile.basic.phone || '—' }}</dd></div>
        <div><dt>邮箱</dt><dd>{{ profile.basic.email || '—' }}</dd></div>
        <div><dt>所在地</dt><dd>{{ profile.basic.location || '—' }}</dd></div>
        <div><dt>出生日期</dt><dd>{{ profile.basic.birth || '—' }}</dd></div>
      </dl>
      <div v-else class="s1-form">
        <div class="s1-row">
          <label class="s1-field"><span>姓名</span><input v-model="basicDraft.name" class="s1-input" type="text"></label>
          <label class="s1-field"><span>性别</span>
            <select v-model="basicDraft.gender" class="s1-input"><option value="">不填</option><option>男</option><option>女</option></select>
          </label>
        </div>
        <div class="s1-row">
          <label class="s1-field"><span>手机</span><input v-model="basicDraft.phone" class="s1-input" type="tel"></label>
          <label class="s1-field"><span>邮箱</span><input v-model="basicDraft.email" class="s1-input" type="email"></label>
        </div>
        <div class="s1-row">
          <label class="s1-field"><span>所在地</span><input v-model="basicDraft.location" class="s1-input" type="text"></label>
          <label class="s1-field"><span>出生日期</span>
            <DayPicker v-model="basicDraft.birth" placeholder="选择出生日期" />
          </label>
        </div>
        <div class="s1-form-actions">
          <button class="s1-save" type="button" @click="saveBasic">保存</button>
        </div>
      </div>
    </section>

    <!-- 教育经历 -->
    <section class="s1-card" :class="{ editing: editing === 'education' }">
      <div class="s1-card-head">
        <span class="mono-tag mono-tag-accent">02 · 教育经历</span>
        <button v-if="editing !== 'education'" class="s1-edit" type="button" @click="startEdit('education')">编辑</button>
      </div>
      <div v-if="editing !== 'education'" class="s1-edu-list">
        <div v-for="(e, i) in profile.education" :key="i" class="s1-edu-item">
          <div class="s1-edu-school">{{ e.school || '—' }} · {{ e.degree || '—' }}</div>
          <div class="s1-edu-meta">{{ e.major || '—' }}　{{ e.start || '?' }} - {{ e.end || '?' }}</div>
          <div v-if="e.major_courses" class="s1-edu-courses">主修课程：{{ e.major_courses }}</div>
        </div>
      </div>
      <div v-else class="s1-form">
        <div v-for="(e, i) in educationDraft" :key="i" class="s1-edu-edit">
          <div class="s1-row">
            <label class="s1-field"><span>学校</span><input v-model="e.school" class="s1-input" type="text"></label>
            <label class="s1-field"><span>学历</span>
              <select v-model="e.degree" class="s1-input"><option value="">不填</option><option>大专</option><option>本科</option><option>硕士</option><option>博士</option></select>
            </label>
          </div>
          <div class="s1-row">
            <label class="s1-field"><span>专业</span><input v-model="e.major" class="s1-input" type="text"></label>
            <label class="s1-field"><span>GPA</span><input v-model="e.gpa" class="s1-input" type="text"></label>
          </div>
          <div class="s1-row">
            <label class="s1-field"><span>开始</span>
              <MonthPicker v-model="e.start" placeholder="选择起始年月" />
            </label>
            <label class="s1-field"><span>结束</span>
              <MonthPicker
                v-model="e.end"
                placeholder="选择结束年月"
                :allow-present="true"
                :present="!!eduEndPresent[i]"
                @update:present="(v) => { eduEndPresent[i] = v }"
              />
            </label>
          </div>
          <label class="s1-field s1-field-full"><span>主修课程</span><textarea v-model="e.major_courses" class="s1-input" rows="2"></textarea></label>
          <div class="s1-edu-toolbar">
            <button v-if="educationDraft.length > 1" class="s1-del" type="button" @click="removeEducation(i)">删除此条</button>
            <button class="s1-add" type="button" @click="addEducation">+ 新增</button>
          </div>
        </div>
        <div class="s1-form-actions">
          <button class="s1-save" type="button" @click="saveEducation">保存</button>
        </div>
      </div>
    </section>

    <!-- 个人奖项 -->
    <section class="s1-card" :class="{ editing: editing === 'awards' }">
      <div class="s1-card-head">
        <span class="mono-tag mono-tag-accent">03 · 个人奖项</span>
        <button v-if="editing !== 'awards'" class="s1-edit" type="button" @click="startEdit('awards')">编辑</button>
      </div>
      <p v-if="editing !== 'awards'" class="s1-awards-text">{{ profile.awards_text || '（暂无）' }}</p>
      <div v-else class="s1-form">
        <textarea v-model="awardsDraft" class="s1-input" rows="4" placeholder="奖学金、竞赛、荣誉等，逐行填写"></textarea>
        <div class="s1-form-actions">
          <button class="s1-save" type="button" @click="saveAwards">保存</button>
        </div>
      </div>
    </section>

    <!-- 社交账号 -->
    <section class="s1-card" :class="{ editing: editing === 'socials' }">
      <div class="s1-card-head">
        <span class="mono-tag mono-tag-accent">04 · 社交账号</span>
        <button v-if="editing !== 'socials'" class="s1-edit" type="button" @click="startEdit('socials')">编辑</button>
      </div>
      <div v-if="editing !== 'socials'" class="s1-social-list">
        <span v-for="(s, i) in profile.socials" :key="i" class="s1-social-chip">{{ s.platform }}：{{ s.account }}</span>
        <span v-if="!profile.socials.length" class="s1-empty">（暂无）</span>
      </div>
      <div v-else class="s1-form">
        <div v-for="(s, i) in socialsDraft" :key="i" class="s1-row">
          <label class="s1-field"><span>平台</span><input v-model="s.platform" class="s1-input" type="text" placeholder="微信 / QQ / GitHub"></label>
          <label class="s1-field"><span>账号</span><input v-model="s.account" class="s1-input" type="text"></label>
          <button v-if="socialsDraft.length > 1" class="s1-del-inline" type="button" @click="removeSocial(i)">删除</button>
        </div>
        <div class="s1-edu-toolbar">
          <button class="s1-add" type="button" @click="addSocial">+ 新增</button>
        </div>
        <div class="s1-form-actions">
          <button class="s1-save" type="button" @click="saveSocials">保存</button>
        </div>
      </div>
    </section>
  </div>
</template>

<style scoped>
.s1-head { margin-bottom: 24px; }
.s1-title {
  font-family: var(--font-serif-cn);
  font-size: 24px; font-weight: 600; color: var(--ink); margin: 0 0 8px;
}
.s1-desc { font-size: 14px; color: var(--muted); margin: 0; line-height: 1.6; }

.s1-card {
  background: var(--paper);
  border: 1px solid var(--line-soft);
  border-radius: var(--r-md);
  padding: 20px 22px;
  margin-bottom: 14px;
  transition: border-color 0.2s ease, box-shadow 0.2s ease;
}
.s1-card.editing {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px rgba(230, 74, 31, 0.08);
}
.s1-card-head {
  display: flex; align-items: center; justify-content: space-between;
  margin-bottom: 14px;
}
.s1-edit {
  padding: 4px 12px; border: 1px solid var(--line); border-radius: 999px;
  background: transparent; color: var(--muted); font-size: 12px; cursor: pointer;
  transition: all 0.2s ease;
}
.s1-edit:hover { border-color: var(--ink); color: var(--ink); }

.s1-grid {
  display: grid; grid-template-columns: 1fr 1fr; gap: 12px 24px; margin: 0;
}
.s1-grid > div { display: flex; flex-direction: column; gap: 2px; }
.s1-grid dt { font-size: 11px; color: var(--muted); font-family: var(--font-mono); letter-spacing: 0.1em; }
.s1-grid dd { font-size: 14px; color: var(--ink); margin: 0; }

.s1-edu-item { padding: 8px 0; border-bottom: 1px dashed var(--line-soft); }
.s1-edu-item:last-child { border-bottom: none; }
.s1-edu-school { font-size: 15px; font-weight: 600; color: var(--ink); }
.s1-edu-meta { font-size: 13px; color: var(--muted); margin-top: 2px; }
.s1-edu-courses { font-size: 12px; color: var(--ink-soft); margin-top: 4px; line-height: 1.5; }

.s1-awards-text { font-size: 14px; color: var(--ink-soft); line-height: 1.7; white-space: pre-wrap; margin: 0; }
.s1-empty { font-size: 13px; color: var(--gray-light); }

.s1-social-list { display: flex; flex-wrap: wrap; gap: 8px; }
.s1-social-chip {
  padding: 4px 10px; border: 1px solid var(--line); border-radius: 999px;
  font-size: 13px; color: var(--ink-soft); background: var(--bg);
}

.s1-form { display: flex; flex-direction: column; gap: 12px; }
.s1-row { display: flex; gap: 12px; align-items: flex-end; }
.s1-field { display: flex; flex-direction: column; gap: 4px; flex: 1; }
.s1-field-full { width: 100%; }
.s1-field > span { font-size: 11px; color: var(--muted); font-family: var(--font-mono); letter-spacing: 0.08em; }
.s1-input {
  width: 100%; padding: 10px 12px; border: 1px solid var(--line);
  border-radius: 4px; background: var(--bg); color: var(--ink);
  font-family: var(--font-body); font-size: 14px; outline: none;
  transition: border-color 0.2s ease;
}
.s1-input:focus { border-color: var(--accent); }
textarea.s1-input { resize: vertical; line-height: 1.6; }

.s1-edu-edit { padding: 12px; border: 1px dashed var(--line-soft); border-radius: 6px; }
.s1-edu-toolbar { display: flex; gap: 8px; margin-top: 8px; }
.s1-add, .s1-del {
  padding: 4px 12px; border: 1px solid var(--line); border-radius: 999px;
  background: transparent; font-size: 12px; cursor: pointer; color: var(--muted);
  transition: all 0.2s ease;
}
.s1-add:hover { border-color: var(--teal); color: var(--teal); }
.s1-del:hover { border-color: var(--accent); color: var(--accent); }
.s1-del-inline {
  padding: 10px 14px; border: 1px solid var(--line); border-radius: 4px;
  background: transparent; font-size: 12px; cursor: pointer; color: var(--muted);
  flex-shrink: 0;
}
.s1-del-inline:hover { border-color: var(--accent); color: var(--accent); }

.s1-form-actions { display: flex; justify-content: flex-end; margin-top: 4px; }
.s1-save {
  padding: 8px 20px; border: none; border-radius: 999px;
  background: var(--ink); color: var(--bg); font-size: 13px; cursor: pointer;
  transition: background 0.2s ease;
}
.s1-save:hover { background: var(--accent); }
</style>
