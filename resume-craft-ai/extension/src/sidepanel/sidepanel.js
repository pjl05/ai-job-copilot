/**
 * Side Panel 逻辑 —— FRESUME 网申包助手
 *
 * 架构：sidepanel ↔ background service worker（chrome.runtime.sendMessage）
 * 不直接调后端 API（CORS 由 background 绕过）。
 *
 * UI 流程（方案 A：顶部选择器 + 下方详情）：
 *   未登录 → 登录页
 *   已登录 → 匹配下拉选择 → 版本 tab → 8 类信息源 + 字段级复制
 */

import { Action } from '../shared/messages.js';
import { getSettings, updateSettings } from '../shared/storage.js';

// ===== 字段定义（与 ApplicationPackPanel.vue 对齐） =====

const BASIC_FIELDS = [
  { key: 'name', label: '姓名' },
  { key: 'gender', label: '性别' },
  { key: 'phone', label: '手机' },
  { key: 'email', label: '邮箱' },
  { key: 'birth', label: '出生日期' },
  { key: 'location', label: '所在地点' },
  { key: 'hometown', label: '家乡' },
  { key: 'nationality', label: '国籍' },
  { key: 'hukou', label: '户口' },
  { key: 'politics', label: '政治面貌' },
];

const EDUCATION_FIELDS = [
  { key: 'school', label: '学校' },
  { key: 'degree', label: '学历' },
  { key: 'major', label: '专业' },
  { key: 'start', label: '开始' },
  { key: 'end', label: '结束' },
  { key: 'gpa', label: 'GPA' },
];

const EXPERIENCE_FIELDS = [
  { key: 'company', label: '公司' },
  { key: 'title', label: '职位' },
  { key: 'start', label: '开始' },
  { key: 'end', label: '结束' },
  { key: 'desc', label: '描述' },
];

const SOCIAL_FIELDS = [
  { key: 'platform', label: '平台' },
  { key: 'account', label: '账号' },
];

const EXP_TYPE_LABEL = { work: '工作经历', project: '项目经历', internship: '实习经历' };

// ===== DOM 引用 =====

const $ = (id) => document.getElementById(id);
const els = {
  viewLogin: $('view-login'),
  viewMain: $('view-main'),
  // login
  loginForm: $('login-form'),
  email: $('email'),
  password: $('password'),
  loginError: $('login-error'),
  btnLogin: $('btn-login'),
  apiBaseValue: $('api-base-value'),
  linkEditApi: $('link-edit-api'),
  apiEditForm: $('api-edit-form'),
  apiBaseInput: $('api-base-input'),
  apiBaseSave: $('api-base-save'),
  apiBaseCancel: $('api-base-cancel'),
  apiSavedTip: $('api-saved-tip'),
  // main
  barStat: $('bar-stat'),
  btnRefresh: $('btn-refresh'),
  btnLogout: $('btn-logout'),
  matchSelect: $('match-select'),
  detailHead: $('detail-head'),
  versionTabs: $('version-tabs'),
  packContent: $('pack-content'),
  // toast
  toast: $('toast'),
};

// ===== 状态 =====

let packs = [];
let groups = [];
let selectedJobMatchingId = null;
let selectedPackId = null;
let selectedPack = null;
let loadingPacks = false;
let loadingDetail = false;
let pollTimer = null;

// ===== 消息封装 =====

async function send(action, payload = {}) {
  const resp = await chrome.runtime.sendMessage({ action, ...payload });
  if (!resp?.ok) throw new Error(resp?.error || '操作失败');
  return resp.data;
}

// ===== 初始化 =====

async function init() {
  bindEvents();
  await render();
}

function bindEvents() {
  els.loginForm.addEventListener('submit', onLogin);
  els.btnRefresh.addEventListener('click', onRefresh);
  els.btnLogout.addEventListener('click', onLogout);
  els.matchSelect.addEventListener('change', onSelectMatch);
  // 编辑后端地址
  els.linkEditApi.addEventListener('click', (e) => {
    e.preventDefault();
    openApiEdit();
  });
  els.apiBaseSave.addEventListener('click', onSaveApiBase);
  els.apiBaseCancel.addEventListener('click', closeApiEdit);
}

async function render() {
  try {
    const state = await send(Action.GET_AUTH_STATE);
    if (state.isLoggedIn) {
      await showMain();
    } else {
      showLogin();
    }
  } catch (e) {
    showLogin();
    console.warn('[FRESUME] 初始化失败:', e.message);
  }
}

function showLogin() {
  els.viewLogin.hidden = false;
  els.viewMain.hidden = true;
  cancelPoll();
  closeApiEdit();
  loadApiBaseDisplay();
}

async function loadApiBaseDisplay() {
  try {
    const s = await getSettings();
    if (els.apiBaseValue) els.apiBaseValue.textContent = s.apiBase;
  } catch {
    if (els.apiBaseValue) els.apiBaseValue.textContent = 'http://localhost:8000';
  }
}

async function openApiEdit() {
  try {
    const s = await getSettings();
    els.apiBaseInput.value = s.apiBase || 'http://localhost:8000';
  } catch {
    els.apiBaseInput.value = 'http://localhost:8000';
  }
  els.apiEditForm.hidden = false;
  els.apiSavedTip.hidden = true;
}

function closeApiEdit() {
  els.apiEditForm.hidden = true;
  els.apiSavedTip.hidden = true;
}

async function onSaveApiBase() {
  const val = els.apiBaseInput.value.trim().replace(/\/+$/, '');
  if (!val) {
    alert('请输入有效的后端地址');
    return;
  }
  try {
    await updateSettings({ apiBase: val });
    els.apiBaseValue.textContent = val;
    els.apiSavedTip.hidden = false;
    setTimeout(() => { closeApiEdit(); }, 800);
  } catch (err) {
    alert('保存失败：' + err.message);
  }
}

async function showMain() {
  els.viewLogin.hidden = true;
  els.viewMain.hidden = false;
  await loadPacks();
}

// ===== 登录/退出 =====

async function onLogin(e) {
  e.preventDefault();
  els.loginError.hidden = true;
  els.btnLogin.disabled = true;
  els.btnLogin.textContent = '登录中…';
  try {
    const email = els.email.value.trim();
    const password = els.password.value;
    await send(Action.LOGIN, { email, password });
    await showMain();
  } catch (err) {
    els.loginError.textContent = err.message || '登录失败';
    els.loginError.hidden = false;
  } finally {
    els.btnLogin.disabled = false;
    els.btnLogin.textContent = '登录';
  }
}

async function onLogout() {
  try {
    await send(Action.LOGOUT);
  } catch (e) { /* ignore */ }
  packs = [];
  groups = [];
  selectedJobMatchingId = null;
  selectedPackId = null;
  selectedPack = null;
  showLogin();
}

// ===== 加载网申包列表 =====

async function loadPacks() {
  loadingPacks = true;
  els.btnRefresh.disabled = true;
  els.btnRefresh.textContent = '刷新中…';
  try {
    packs = await send(Action.GET_PACKS);
    computeGroups();
    renderMatchSelect();
    // 首次加载：默认选中第一个匹配组的最新版本
    if (!selectedJobMatchingId && groups.length > 0) {
      selectedJobMatchingId = groups[0].job_matching_id;
      els.matchSelect.value = selectedJobMatchingId;
      await selectLatestPack();
    } else if (selectedJobMatchingId) {
      // 刷新后保持选中，但如果选中版本已不在列表（被替换），选最新
      const g = groups.find((x) => x.job_matching_id === selectedJobMatchingId);
      if (g && g.packs.length > 0) {
        const stillExists = g.packs.find((p) => p.id === selectedPackId);
        if (!stillExists) {
          await selectLatestPack();
        } else {
          renderVersionTabs();
          renderDetailHead();
        }
      } else {
        // 选中匹配已不存在，选第一个
        selectedJobMatchingId = groups.length > 0 ? groups[0].job_matching_id : null;
        els.matchSelect.value = selectedJobMatchingId || '';
        if (selectedJobMatchingId) await selectLatestPack();
        else renderEmpty();
      }
    } else if (groups.length === 0) {
      renderEmpty();
    }
    updateBarStat();
  } catch (e) {
    if (e.message.includes('401') || e.message.includes('登录')) {
      showLogin();
    } else {
      renderLoadError(e.message);
    }
  } finally {
    loadingPacks = false;
    els.btnRefresh.disabled = false;
    els.btnRefresh.textContent = '刷新';
  }
}

async function onRefresh() {
  await loadPacks();
}

// ===== 分组 =====

function computeGroups() {
  const map = new Map();
  for (const p of packs) {
    if (!map.has(p.job_matching_id)) {
      map.set(p.job_matching_id, {
        job_matching_id: p.job_matching_id,
        company_name: p.company_name || '未命名公司',
        position_title: p.position_title || '未命名岗位',
        packs: [],
        latest: p,
        count: 0,
      });
    }
    const g = map.get(p.job_matching_id);
    g.packs.push(p);
    g.count += 1;
  }
  for (const g of map.values()) {
    g.packs.sort((a, b) => new Date(b.created_at) - new Date(a.created_at));
    g.latest = g.packs[0];
  }
  groups = Array.from(map.values()).sort(
    (a, b) => new Date(b.latest.updated_at) - new Date(a.latest.updated_at),
  );
}

function currentGroup() {
  return groups.find((g) => g.job_matching_id === selectedJobMatchingId) || null;
}

// ===== 渲染：匹配选择器 =====

function renderMatchSelect() {
  els.matchSelect.innerHTML = '';
  if (groups.length === 0) {
    const opt = document.createElement('option');
    opt.value = '';
    opt.textContent = '暂无网申包';
    opt.disabled = true;
    opt.selected = true;
    els.matchSelect.appendChild(opt);
    return;
  }
  for (const g of groups) {
    const opt = document.createElement('option');
    opt.value = g.job_matching_id;
    opt.textContent = `${g.company_name} · ${g.position_title}（${g.count}版）`;
    els.matchSelect.appendChild(opt);
  }
}

async function onSelectMatch() {
  selectedJobMatchingId = els.matchSelect.value || null;
  selectedPackId = null;
  selectedPack = null;
  cancelPoll();
  if (selectedJobMatchingId) {
    await selectLatestPack();
  } else {
    renderEmpty();
  }
}

async function selectLatestPack() {
  const g = currentGroup();
  if (!g || g.packs.length === 0) {
    renderEmpty();
    return;
  }
  await selectPack(g.packs[0].id);
}

// ===== 选择版本 =====

async function selectPack(packId) {
  if (selectedPackId === packId && selectedPack) return;
  selectedPackId = packId;
  selectedPack = null;
  cancelPoll();
  renderVersionTabs();
  renderDetailHead();
  await loadPackDetail(packId);
}

async function loadPackDetail(packId) {
  loadingDetail = true;
  renderDetailLoading();
  try {
    selectedPack = await send(Action.GET_PACK_DETAIL, { packId });
    renderDetailHead();
    renderPackContent();
    // 如果生成中，启动轮询
    if (selectedPack.status === 'PENDING' || selectedPack.status === 'GENERATING') {
      pollPack(packId);
    }
  } catch (e) {
    if (e.message.includes('401') || e.message.includes('登录')) {
      showLogin();
    } else {
      renderDetailError(e.message);
    }
  } finally {
    loadingDetail = false;
  }
}

// ===== 渲染：版本 tab =====

function renderVersionTabs() {
  const g = currentGroup();
  if (!g || g.packs.length <= 1) {
    els.versionTabs.hidden = true;
    els.versionTabs.innerHTML = '';
    return;
  }
  els.versionTabs.hidden = false;
  els.versionTabs.innerHTML = '';
  for (const p of g.packs) {
    const btn = document.createElement('button');
    btn.className = 'sp-tab' + (p.id === selectedPackId ? ' active' : '');
    btn.type = 'button';
    const dot = document.createElement('span');
    dot.className = `sp-tab-dot ${statusDotClass(p.status)}`;
    btn.appendChild(dot);
    btn.appendChild(document.createTextNode(p.version_label || '未命名'));
    btn.addEventListener('click', () => selectPack(p.id));
    els.versionTabs.appendChild(btn);
  }
}

// ===== 渲染：detail-head =====

function renderDetailHead() {
  const g = currentGroup();
  if (!g) {
    els.detailHead.hidden = true;
    return;
  }
  const item = g.packs.find((p) => p.id === selectedPackId) || g.latest;
  els.detailHead.hidden = false;
  els.detailHead.innerHTML = `
    <span class="sp-dh-title">${esc(g.company_name)}</span>
    <span class="sp-dh-sep">·</span>
    <span class="sp-dh-pos">${esc(g.position_title)}</span>
    <span class="sp-dh-tag sp-dh-tag-${statusTagKey(item.status)}">${esc(statusLabel(item.status))}</span>
    <span class="sp-dh-meta">${esc(item.version_label || '')} · ${esc(formatTime(item.updated_at))}</span>
  `;
}

// ===== 渲染：信息区 =====

function renderDetailLoading() {
  els.packContent.innerHTML = '<div class="sp-loading">加载中…</div>';
}

function renderDetailError(msg) {
  els.packContent.innerHTML = `<div class="sp-load-error">加载失败：${esc(msg)}</div>`;
}

function renderEmpty() {
  els.detailHead.hidden = true;
  els.versionTabs.hidden = true;
  els.versionTabs.innerHTML = '';
  els.packContent.innerHTML = `
    <div class="sp-empty">
      <p>尚未生成任何岗位网申包。</p>
      <p>在「简历专区 → 岗位匹配」中上传 JD 生成适配简历后，<br/>将自动生成对应岗位的网申包。</p>
    </div>`;
}

function renderPackContent() {
  if (!selectedPack) {
    renderDetailLoading();
    return;
  }
  // 生成中 / 失败状态特殊处理
  const status = selectedPack.status;
  if (status === 'PENDING' || status === 'GENERATING') {
    els.packContent.innerHTML = `
      <div class="sp-gen-state">
        <div class="sp-spinner"></div>
        <p>网申包生成中，请稍候…</p>
      </div>`;
    return;
  }
  if (status === 'FAILED') {
    els.packContent.innerHTML = `
      <div class="sp-fail-state">
        <p>生成失败：${esc(selectedPack.error_message || '未知错误')}</p>
        <button class="sp-btn" type="button" id="btn-regenerate">重新生成</button>
      </div>`;
    $('btn-regenerate').addEventListener('click', onRegenerate);
    return;
  }
  if (status !== 'DONE') {
    return;
  }
  // DONE：渲染 8 类信息源
  const pack = selectedPack.pack || {};
  let html = '<div class="sp-sections">';
  // 1. 基本信息
  html += renderBasicSection(pack.basic || {});
  // 2. 教育经历
  html += renderListSection('教育经历', 'education', pack.education || [], EDUCATION_FIELDS, (it) => it.school || '未命名');
  // 3-5. 经历（按类型分组）
  const exps = pack.experience || [];
  for (const t of ['work', 'project', 'internship']) {
    const items = exps.filter((e) => (e.type || 'work') === t);
    if (items.length) {
      html += renderExperienceSection(EXP_TYPE_LABEL[t] || t, items);
    }
  }
  // 6. 个人奖项
  html += renderTextSection('个人奖项', pack.awards || '');
  // 7. 社交账号
  html += renderListSection('社交账号', 'socials', pack.socials || [], SOCIAL_FIELDS, (it) => it.platform || '未命名');
  // 8. 自我评价
  html += renderTextSection('自我评价', pack.self_evaluation || '');
  html += '</div>';
  els.packContent.innerHTML = html;
  // 绑定复制按钮
  bindCopyButtons();
}

/** 基本信息 section（跨两列，字段 grid） */
function renderBasicSection(basic) {
  const fields = BASIC_FIELDS.map((f) => {
    const val = basic[f.key] || '';
    return renderFieldCard(f.label, val);
  }).join('');
  return `
    <div class="sp-section sp-section--full">
      <div class="sp-section-head">
        <span>基本信息</span>
        <button class="sp-section-copy" type="button" data-copy-section="basic">复制全部</button>
      </div>
      <div class="sp-section-body" style="display:grid;grid-template-columns:1fr 1fr;gap:4px">
        ${fields}
      </div>
    </div>`;
}

/** 列表型 section（教育/社交） */
function renderListSection(title, sectionKey, items, fields, headFn) {
  if (!items.length) return '';
  const itemsHtml = items.map((it) => {
    const fieldRows = fields.map((f) => {
      const val = it[f.key] || '';
      return `<div class="sp-list-field"><b>${esc(f.label)}</b>：${val ? esc(val) : '<span class="sp-field-value-empty">—</span>'}</div>`;
    }).join('');
    return `
      <div class="sp-list-item">
        <div class="sp-list-item-head">${esc(headFn(it))}</div>
        <div class="sp-list-fields">${fieldRows}</div>
      </div>`;
  }).join('');
  return `
    <div class="sp-section">
      <div class="sp-section-head">
        <span>${esc(title)}</span>
        <button class="sp-section-copy" type="button" data-copy-section="${esc(sectionKey)}">复制全部</button>
      </div>
      <div class="sp-section-body">${itemsHtml}</div>
    </div>`;
}

/** 经历型 section（跨两列，含描述长文本） */
function renderExperienceSection(title, items) {
  const itemsHtml = items.map((it) => {
    const head = `${it.company || '未命名'} · ${it.title || ''}`;
    const meta = [it.start, it.end].filter(Boolean).join(' - ');
    const desc = it.desc || '';
    return `
      <div class="sp-list-item">
        <div class="sp-list-item-head">${esc(head)}</div>
        ${meta ? `<div class="sp-list-field" style="margin-bottom:3px">${esc(meta)}</div>` : ''}
        ${desc ? `<div class="sp-list-field" style="line-height:1.6">${esc(desc)}</div>` : ''}
      </div>`;
  }).join('');
  return `
    <div class="sp-section sp-section--full">
      <div class="sp-section-head">
        <span>${esc(title)}</span>
        <button class="sp-section-copy" type="button" data-copy-section="exp-${esc(title)}">复制全部</button>
      </div>
      <div class="sp-section-body">${itemsHtml}</div>
    </div>`;
}

/** 长文本 section（奖项/自我评价，跨两列） */
function renderTextSection(title, text) {
  if (!text) return '';
  return `
    <div class="sp-section sp-section--full">
      <div class="sp-section-head">
        <span>${esc(title)}</span>
        <button class="sp-section-copy" type="button" data-copy-section="text-${esc(title)}">复制全部</button>
      </div>
      <div class="sp-section-body">
        <div class="sp-text-block">${esc(text)}</div>
      </div>
    </div>`;
}

/** 单个字段卡片（标签在上、值在下、复制按钮右上角） */
function renderFieldCard(label, value) {
  const hasVal = !!value;
  return `
    <div class="sp-field-card">
      <div class="sp-field-label-mini">${esc(label)}</div>
      <div class="sp-field-value ${hasVal ? '' : 'sp-field-value-empty'}">${hasVal ? esc(value) : '—'}</div>
      <button class="sp-field-copy" type="button" data-copy-value="${esc(value)}" data-copy-label="${esc(label)}" title="复制${esc(label)}">⧉</button>
    </div>`;
}

// ===== 复制 =====

function bindCopyButtons() {
  // 字段级复制
  els.packContent.querySelectorAll('.sp-field-copy').forEach((btn) => {
    btn.addEventListener('click', () => {
      const val = btn.dataset.copyValue || '';
      const label = btn.dataset.copyLabel || '';
      copyValue(val, label);
    });
  });
  // 区段级复制
  els.packContent.querySelectorAll('.sp-section-copy').forEach((btn) => {
    btn.addEventListener('click', () => {
      const sectionKey = btn.dataset.copySection;
      copySection(sectionKey);
    });
  });
}

async function copyValue(val, label) {
  if (!val) {
    showToast(`${label}为空`);
    return;
  }
  try {
    await navigator.clipboard.writeText(val);
  } catch {
    fallbackCopy(val);
  }
  showToast(`已复制：${label}`);
}

async function copySection(sectionKey) {
  if (!selectedPack?.pack) return;
  const pack = selectedPack.pack;
  let lines = [];
  let title = '';
  if (sectionKey === 'basic') {
    title = '基本信息';
    const basic = pack.basic || {};
    for (const f of BASIC_FIELDS) {
      if (basic[f.key]) lines.push(`${f.label}：${basic[f.key]}`);
    }
  } else if (sectionKey === 'education') {
    title = '教育经历';
    for (const it of (pack.education || [])) {
      for (const f of EDUCATION_FIELDS) {
        if (it[f.key]) lines.push(`${f.label}：${it[f.key]}`);
      }
      lines.push('');
    }
  } else if (sectionKey === 'socials') {
    title = '社交账号';
    for (const it of (pack.socials || [])) {
      for (const f of SOCIAL_FIELDS) {
        if (it[f.key]) lines.push(`${f.label}：${it[f.key]}`);
      }
      lines.push('');
    }
  } else if (sectionKey && sectionKey.startsWith('exp-')) {
    title = sectionKey.slice(4);
    const typeKey = Object.keys(EXP_TYPE_LABEL).find((k) => EXP_TYPE_LABEL[k] === title) || 'work';
    for (const it of (pack.experience || []).filter((e) => (e.type || 'work') === typeKey)) {
      lines.push(`${it.company || ''} · ${it.title || ''}`);
      if (it.start || it.end) lines.push(`${it.start || ''} - ${it.end || ''}`);
      if (it.desc) lines.push(it.desc);
      lines.push('');
    }
  } else if (sectionKey && sectionKey.startsWith('text-')) {
    title = sectionKey.slice(5);
    if (title === '个人奖项' && pack.awards) lines.push(pack.awards);
    if (title === '自我评价' && pack.self_evaluation) lines.push(pack.self_evaluation);
  }
  if (!lines.filter(Boolean).length) {
    showToast(`${title}为空`);
    return;
  }
  const text = lines.filter(Boolean).join('\n');
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    fallbackCopy(text);
  }
  showToast(`已复制${title}（${lines.filter(Boolean).length} 项）`);
}

function fallbackCopy(text) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand('copy'); } catch { /* ignore */ }
  ta.remove();
}

// ===== 重新生成（失败重试） =====

async function onRegenerate() {
  if (!selectedPackId) return;
  const g = currentGroup();
  if (!g) return;
  showToast('已开始重新生成…');
  try {
    await send(Action.REGENERATE_PACK, { jobMatchingId: selectedJobMatchingId });
    await loadPacks();
    // 选中该匹配组下最新包
    const freshG = currentGroup();
    if (freshG && freshG.packs.length > 0) {
      await selectPack(freshG.packs[0].id);
    }
  } catch (e) {
    showToast(`重新生成失败：${e.message}`);
  }
}

// ===== 状态轮询 =====

function cancelPoll() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
}

async function pollPack(packId) {
  cancelPoll();
  pollTimer = setTimeout(async () => {
    try {
      const data = await send(Action.GET_PACK_DETAIL, { packId });
      // 更新列表中对应项的状态
      const idx = packs.findIndex((p) => p.id === packId);
      if (idx >= 0) {
        packs[idx] = { ...packs[idx], status: data.status, updated_at: data.updated_at };
      }
      // 若是当前选中的包，更新详情 + 重新渲染
      if (selectedPackId === packId) {
        selectedPack = data;
        renderDetailHead();
        renderPackContent();
      }
      if (data.status === 'PENDING' || data.status === 'GENERATING') {
        pollPack(packId);
      }
    } catch {
      // 网络错误 → 继续轮询
      pollPack(packId);
    }
  }, 2500);
}

// ===== 工具 =====

function updateBarStat() {
  els.barStat.textContent = `${groups.length} 个匹配 · ${packs.length} 个包`;
}

function statusLabel(s) {
  return { DONE: '已生成', FAILED: '失败', PENDING: '排队中', GENERATING: '生成中' }[s] || s;
}

function statusTagKey(s) {
  return { DONE: 'done', FAILED: 'fail', PENDING: 'gen', GENERATING: 'gen' }[s] || 'done';
}

function statusDotClass(s) {
  return { DONE: 'dot-done', FAILED: 'dot-fail', PENDING: 'dot-gen', GENERATING: 'dot-gen' }[s] || 'dot-done';
}

function formatTime(iso) {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleString('zh-CN', {
      month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    });
  } catch {
    return '';
  }
}

function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

// ===== toast =====

let toastTimer = null;
function showToast(text) {
  els.toast.textContent = text;
  els.toast.hidden = false;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { els.toast.hidden = true; }, 1600);
}

// ===== 启动 =====

init();
