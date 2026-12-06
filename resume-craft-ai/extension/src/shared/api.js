/**
 * FRESUME 后端 API 封装 —— 所有 HTTP 请求走这里。
 *
 * 认证：从 storage 取 token，放 Authorization: Bearer <token>
 * CORS：依赖 manifest 的 host_permissions 绕过（background service worker 发起）
 *
 * 401 处理：清 auth 缓存，抛 UnauthorizedError，由调用方引导重新登录。
 */

import { getSettings, getToken, clearAuth } from './storage.js';

export class ApiError extends Error {
  constructor(message, status, payload) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.payload = payload;
  }
}

export class UnauthorizedError extends ApiError {
  constructor(message = '登录已过期，请重新登录') {
    super(message, 401);
    this.name = 'UnauthorizedError';
  }
}

/**
 * 核心请求方法。仅由 background service worker 调用（绕过 CORS）。
 * @param {string} path 形如 '/api/v1/auth/login'
 * @param {object} opts { method, body, headers }
 */
export async function request(path, opts = {}) {
  const settings = await getSettings();
  const base = settings.apiBase.replace(/\/+$/, '');
  const url = base + path;

  const headers = { 'Content-Type': 'application/json', ...(opts.headers || {}) };
  const token = await getToken();
  if (token) headers.Authorization = `Bearer ${token}`;

  let resp;
  try {
    resp = await fetch(url, {
      method: opts.method || 'GET',
      headers,
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
  } catch (e) {
    throw new ApiError(`网络请求失败：${e.message}`, 0, null);
  }

  // 401 → 清 auth
  if (resp.status === 401) {
    await clearAuth();
    throw new UnauthorizedError();
  }

  let payload = null;
  const text = await resp.text();
  if (text) {
    try { payload = JSON.parse(text); } catch { payload = text; }
  }

  if (!resp.ok) {
    const msg = (payload && payload.detail) || `请求失败 (${resp.status})`;
    throw new ApiError(msg, resp.status, payload);
  }

  return payload;
}

// ===== 具体接口 =====

export async function login(email, password) {
  const data = await request('/api/v1/auth/login', {
    method: 'POST',
    body: { email, password },
  });
  // data: { user: {...}, token: { access_token, expires_in } }
  return data;
}

/**
 * 获取用户所有网申包列表（跨匹配）。
 * GET /api/v1/application-packs
 * @returns {Promise<Array>} ApplicationPackListItem[]
 */
export async function getApplicationPacks() {
  const data = await request('/api/v1/application-packs');
  return Array.isArray(data) ? data : [];
}

/**
 * 获取单个网申包详情（含 8 类信息源）。
 * GET /api/v1/application-packs/{id}
 * @param {string} packId
 * @returns {Promise<object>} ApplicationPackRead
 */
export async function getApplicationPack(packId) {
  return await request(`/api/v1/application-packs/${packId}`);
}

/**
 * 重新生成网申包（失败重试）。
 * POST /api/v1/job-matchings/{jobMatchingId}/application-packs/regenerate
 * @param {string} jobMatchingId
 * @returns {Promise<object>} 新建的 ApplicationPack
 */
export async function regeneratePack(jobMatchingId) {
  return await request(`/api/v1/job-matchings/${jobMatchingId}/application-packs/regenerate`, {
    method: 'POST',
  });
}
