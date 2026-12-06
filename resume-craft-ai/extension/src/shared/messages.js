/**
 * 消息协议常量 —— sidepanel ↔ background service worker 通信。
 *
 * 新架构（网申包快速复制，无自动化填充）：
 *   sidepanel → background: LOGIN / LOGOUT / GET_AUTH_STATE
 *                           GET_PACKS / GET_PACK_DETAIL / REGENERATE_PACK
 *                           GET_SETTINGS / SET_SETTINGS
 */

export const Action = Object.freeze({
  // 登录态
  LOGIN: 'login',
  LOGOUT: 'logout',
  GET_AUTH_STATE: 'get-auth-state',
  // 网申包
  GET_PACKS: 'get-packs',
  GET_PACK_DETAIL: 'get-pack-detail',
  REGENERATE_PACK: 'regenerate-pack',
  // 配置
  GET_SETTINGS: 'get-settings',
  SET_SETTINGS: 'set-settings',
});

export function ok(data) { return { ok: true, data }; }
export function fail(err) {
  const msg = err?.message || String(err);
  if (msg.includes('401') || err?.name === 'UnauthorizedError') {
    return { ok: false, error: '登录已过期，请重新登录', code: 401 };
  }
  return { ok: false, error: msg };
}
