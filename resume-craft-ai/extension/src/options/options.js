/**
 * Options 页逻辑 —— 配置 API 地址、查看登录态。
 */

import {
  getAuth, clearAuth,
  getSettings, updateSettings,
} from '../shared/storage.js';

const $ = (id) => document.getElementById(id);

// ===== 初始化 =====
async function init() {
  await loadSettings();
  await loadAuthState();
  bindEvents();
}

function bindEvents() {
  $('api-form').addEventListener('submit', onSaveApi);
  $('btn-logout').addEventListener('click', onLogout);
}

async function loadSettings() {
  try {
    const settings = await getSettings();
    $('api-base').value = settings.apiBase || 'http://localhost:8000';
  } catch (e) {
    $('api-base').value = 'http://localhost:8000';
  }
}

async function onSaveApi(e) {
  e.preventDefault();
  const val = $('api-base').value.trim().replace(/\/+$/, '');
  if (!val) return;
  try {
    await updateSettings({ apiBase: val });
    $('api-saved').hidden = false;
    setTimeout(() => { $('api-saved').hidden = true; }, 2000);
  } catch (err) {
    alert('保存失败：' + err.message);
  }
}

async function loadAuthState() {
  const el = $('auth-info');
  const btn = $('btn-logout');
  try {
    const auth = await getAuth();
    if (auth && auth.token) {
      el.innerHTML = `已登录：<span class="email">${escapeHtml(auth.user?.email || '')}</span>`;
      btn.hidden = false;
    } else {
      el.innerHTML = '<span class="offline">未登录（请在侧边栏中登录）</span>';
      btn.hidden = true;
    }
  } catch (e) {
    el.innerHTML = '<span class="offline">查询失败</span>';
  }
}

async function onLogout() {
  try {
    await clearAuth();
    await loadAuthState();
  } catch (e) {
    alert('退出失败：' + e.message);
  }
}

function escapeHtml(s) {
  return String(s).replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

init();
