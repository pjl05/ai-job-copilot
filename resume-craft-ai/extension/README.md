# FRESUME 投递助手浏览器插件

> 在大厂官网投递界面自动填充 FRESUME「个人填充库」数据，告别复制粘贴。

## 安装（开发模式）

1. 打开 Chrome / Edge，访问 `chrome://extensions/`
2. 右上角打开「开发者模式」
3. 点击「加载已解压的扩展程序」，选择本目录（`extension/`）
4. 扩展图标出现在工具栏，点击弹出登录窗口

## 配置后端地址

首次使用前，在扩展「设置」页配置 FRESUME 后端地址：

- 开发期：`http://localhost:8000`
- 生产期：`https://你的正式域名`

路径：点击扩展图标 → 右上角 ⚙ → 「后端地址」。

## 使用流程

1. **登录**：在扩展弹窗输入 FRESUME 账号密码（与主站同一账号）
2. **同步**：登录后自动拉取 QuickFill 数据；可点「🔄 刷新」手动更新
3. **填充**：
   - 打开大厂投递页面
   - 按 `Ctrl+Shift+F`，或点击扩展图标 → 「填充当前页面」
   - 插件自动识别表单字段并填入数据
4. **切换中/英**：弹窗右上角「中 / EN」切换，填表时用对应语言版本

## 快捷键

| 操作 | 快捷键 |
| ---- | ---- |
| 填充当前页面 | `Ctrl+Shift+F`（macOS: `Cmd+Shift+F`） |
| 打开弹窗 | `Ctrl+Shift+L`（macOS: `Cmd+Shift+L`） |

冲突时可在 `chrome://extensions/shortcuts` 自定义。

## 目录结构

```
extension/
├── manifest.json                  ← MV3 清单
├── icons/                         ← 图标（16/48/128）
├── src/
│   ├── background/
│   │   └── service-worker.js      ← 后台：同步/检测/快捷键/LLM 代理
│   ├── content/
│   │   ├── content.js             ← 注入页面：识别 + 填充协调
│   │   ├── matcher.js             ← 启发式识别引擎
│   │   ├── filler.js              ← DOM 填充执行器
│   │   └── keywords.js            ← 字段关键词词表
│   ├── popup/
│   │   ├── popup.html / .css / .js
│   ├── options/
│   │   ├── options.html / .css / .js
│   └── shared/
│       ├── api.js                 ← 后端 API 封装
│       ├── storage.js             ← chrome.storage 封装
│       ├── messages.js            ← 消息协议常量
│       └── quickfill-schema.js    ← QuickFill 字段路径定义
└── README.md
```

## 技术要点

### MV3 content script 的 ES module 限制

MV3 content script 不支持静态 `import`，本扩展用动态 `import()` 加载依赖：

```js
const matcher = await import(chrome.runtime.getURL('src/content/matcher.js'));
```

依赖文件已在 `manifest.web_accessible_resources` 中声明。

### React/Vue 受控组件兼容

填充时用 native setter 设置 value，再触发 `input` + `change` 事件，绕过 React 受控限制：

```js
const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
setter.call(el, value);
el.dispatchEvent(new Event('input', { bubbles: true }));
el.dispatchEvent(new Event('change', { bubbles: true }));
```

### CORS 绕过

扩展 background service worker 的请求带 `Origin: chrome-extension://<id>` 头。本扩展通过 `manifest.host_permissions` 声明后端域名，绕过 CORS，无需后端为每个扩展 ID 配置白名单。

## Phase 进度

| Phase | 范围 | 状态 |
| ---- | ---- | ---- |
| Phase 1 | 扩展骨架 + 登录 + 同步 + 启发式识别 + 基础填充 | ✅ 已完成 |
| Phase 2 | LLM 兜底接口 + 自动检测 + 快捷键 + 复合控件 | ✅ 已完成 |
| Phase 3 | 中英切换 + 字段纠正 + site_rules + 复合表格 + Options | ✅ 已完成 |

> 三个 Phase 全部完成，插件具备完整的「启发式识别 + LLM 兜底 + 用户纠正学习 + 多行表格填充」能力。

## 验证标准

- **Phase 1**：在 3 个不同大厂投递页手动触发，姓名/电话/邮箱/性别命中率 ≥ 80%
- **Phase 2**：整体字段命中率 ≥ 90%（含 LLM 兜底）
- **Phase 3**：用户纠正一次后，二次访问同站点命中率 = 100%

## 与主站的关系

- **复用**：`POST /api/v1/auth/login`、`GET /api/v1/quickfill`
- **新增（Phase 2）**：`POST /api/v1/quickfill/extension/llm-match`
- **不改动**：QuickFill 数据结构、用户表、认证逻辑、投递专区前端

详见 `doc/v3/投递助手浏览器插件设计文档.md`。
