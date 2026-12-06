/**
 * Background Service Worker —— 业务层。
 *
 * 职责：
 *   1. 点击图标 → 打开 Side Panel（openPanelOnActionClick）
 *   2. 监听 sidepanel 消息（login/logout/packs/pack-detail/regenerate/settings）
 *   3. token 管理 + 401 自动清 auth
 *
 * MV3 注意：service worker 非持久化，事件驱动；所有状态走 chrome.storage。
 */

import { Action, ok, fail } from '../shared/messages.js';
import * as api from '../shared/api.js';
import {
  getAuth, setAuth, clearAuth,
  getSettings, updateSettings,
} from '../shared/storage.js';

// ===== 安装/启动：配置 Side Panel =====

chrome.runtime.onInstalled.addListener(() => {
  chrome.sidePanel
    .setPanelBehavior({ openPanelOnActionClick: true })
    .catch((e) => console.warn('[FRESUME] setPanelBehavior 失败:', e));
  console.log('[FRESUME] 扩展已安装');
});

chrome.runtime.onStartup.addListener(() => {
  chrome.sidePanel
    .setPanelBehavior({ openPanelOnActionClick: true })
    .catch((e) => console.warn('[FRESUME] setPanelBehavior 失败:', e));
});

// ===== 消息路由 =====

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  handle(msg, sender).then(
    (data) => sendResponse(ok(data)),
    (err) => {
      console.warn('[FRESUME] 消息处理失败:', msg.action, err);
      sendResponse(fail(err));
    },
  );
  return true;  // 异步响应
});

async function handle(msg, sender) {
  switch (msg.action) {
    // —— 登录态 ——
    case Action.LOGIN: {
      const { email, password } = msg;
      if (!email || !password) throw new Error('邮箱和密码不能为空');
      const data = await api.login(email, password);
      const expiresInSec = data.token?.expires_in || 86400;
      const auth = {
        token: data.token.access_token,
        user: data.user,
        expiresAt: Date.now() + expiresInSec * 1000,
      };
      await setAuth(auth);
      return { user: data.user };
    }

    case Action.LOGOUT: {
      await clearAuth();
      return {};
    }

    case Action.GET_AUTH_STATE: {
      const auth = await getAuth();
      if (!auth || !auth.token) return { isLoggedIn: false };
      const expired = auth.expiresAt && Date.now() > auth.expiresAt;
      if (expired) {
        await clearAuth();
        return { isLoggedIn: false };
      }
      return {
        isLoggedIn: true,
        user: auth.user,
      };
    }

    // —— 网申包 ——
    case Action.GET_PACKS: {
      return await api.getApplicationPacks();
    }

    case Action.GET_PACK_DETAIL: {
      const { packId } = msg;
      if (!packId) throw new Error('缺少 packId');
      return await api.getApplicationPack(packId);
    }

    case Action.REGENERATE_PACK: {
      const { jobMatchingId } = msg;
      if (!jobMatchingId) throw new Error('缺少 jobMatchingId');
      return await api.regeneratePack(jobMatchingId);
    }

    // —— 配置 ——
    case Action.GET_SETTINGS: {
      return await getSettings();
    }

    case Action.SET_SETTINGS: {
      const next = await updateSettings(msg.patch || {});
      return next;
    }

    default:
      throw new Error(`未知消息 action: ${msg.action}`);
  }
}
