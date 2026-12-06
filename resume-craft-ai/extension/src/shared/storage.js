/**
 * chrome.storage.local 封装 —— 所有持久化数据走这里。
 *
 * 存储键约定：
 *   - auth:     { token, user, expiresAt }   登录态
 *   - settings: { apiBase, lang }             用户偏好
 *
 * 安全：token 存 chrome.storage.local（域隔离，不被宿主页面读取）。
 */

const KEYS = Object.freeze({
  AUTH: 'auth',
  SETTINGS: 'settings',
});

// ===== 通用 =====
async function get(key, defaultValue = null) {
  const obj = await chrome.storage.local.get(key);
  return obj[key] ?? defaultValue;
}

async function set(key, value) {
  await chrome.storage.local.set({ [key]: value });
}

async function remove(key) {
  await chrome.storage.local.remove(key);
}

// ===== Auth =====
export async function getAuth() {
  return get(KEYS.AUTH, null);
}

export async function setAuth(auth) {
  await set(KEYS.AUTH, auth);
}

export async function clearAuth() {
  await remove(KEYS.AUTH);
}

export async function getToken() {
  const auth = await getAuth();
  if (!auth || !auth.token) return null;
  // 过期检查（本地时间，宽松判断；后端 401 是最终裁判）
  if (auth.expiresAt && Date.now() > auth.expiresAt) return null;
  return auth.token;
}

// ===== Settings =====
// 默认后端地址（本地开发默认 http://localhost:8000，生产环境请在扩展设置页改为 https://your-domain.example.com）。
const DEFAULT_SETTINGS = Object.freeze({
  apiBase: 'http://localhost:8000',
  schemaVersion: 2,
});

export async function getSettings() {
  const stored = await get(KEYS.SETTINGS, {});

  // 一次性迁移：旧版本（schemaVersion<2 或缺失）存的是 localhost，
  // 强制升级为生产地址。迁移后写入 schemaVersion=2，之后用户若主动改回
  // localhost 也不会再被覆盖。
  if (!stored.schemaVersion || stored.schemaVersion < 2) {
    const next = { ...DEFAULT_SETTINGS, ...stored, apiBase: DEFAULT_SETTINGS.apiBase, schemaVersion: 2 };
    await set(KEYS.SETTINGS, next);
    return next;
  }

  return { ...DEFAULT_SETTINGS, ...stored };
}

export async function updateSettings(patch) {
  const cur = await getSettings();
  const next = { ...cur, ...patch };
  await set(KEYS.SETTINGS, next);
  return next;
}
