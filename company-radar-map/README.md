# 找公司（Company Map）

一个以地图为主界面的开源 PWA 求职辅助工具：获取用户定位后，自动搜索附近公司 POI；点击公司后，通过 AI 生成公司主营方向、适合专业/岗位方向以及个人简历匹配度分析。

> 📘 **详细使用手册文档**：[飞书在线使用手册](https://lcnm792yr1ai.feishu.cn/wiki/YpUEw64gjiuwAkk85nochNBInag)

## 三种 AI 运行模式

本项目支持以下三种灵活的 AI 接入方式，可按部署需求任选其一或同时启用：

1. **服务端环境变量直连（开源自部署零激活码）**
   - 在服务端 `.env.local` / 环境变量中配置 `OPENAI_API_KEY`（可选配合 `OPENAI_BASE_URL` 与 `OPENAI_MODEL`）。
   - 用户打开网页即可直接进入地图并使用全部 AI 分析功能，无需激活码，真实 API Key 仅保存在服务端。
2. **浏览器端自定义模型（BYOK 云端模型）**
   - 无需在服务端配置任何 AI 密钥。用户在引导页或地图左下角 **「AI 设置」** 中自行填写兼容 OpenAI 协议云端服务的请求地址、模型 ID 与 API 密钥（三项均必填），可选填写**模型展示名称**（最多 64 字，默认显示模型 ID）。
   - 内置 **DeepSeek**、**OpenAI**、**通义千问 Qwen**、**硅基流动 SiliconFlow**、**Kimi** 快捷预设，也可点击 **`+ 自定义模型`** 添加并保存多个自定义模型配置，在预设与已保存配置间自由切换。
   - 支持 **`完整 URL`** 开关（请求头 `X-LLM-Full-URL: true`）：关闭时自动补全 `/chat/completions`，开启时按填写的完整地址原样发起请求，兼容非标准路径的 OpenAI 兼容网关或中转服务。配置仅保存在当前浏览器 `localStorage`，请求时通过服务端代理安全转发。
3. **统一许可证平台付费模式（可选）**
   - 在服务端配置 `LICENSE_SERVER_URL`，由统一许可证后台托管平台模型（`deepseek-flash`）。
   - 用户通过输入管理员提供的 `CMAP-...` 激活码绑定设备，在额度内使用地图与 AI 分析服务。

## 环境要求

- **Node.js**：`>= 22.13.0`（见 `package.json` 中的 `engines.node`）
- **高德开放平台账号**：需创建 **Web 端（JS API）** 应用以获取 Key 与安全密钥

## 本地运行

1. 复制 `.env.example` 为 `.env.local`：

```bash
cp .env.example .env.local
```

2. 编辑 `.env.local`，填写高德地图配置（**两者均必填**，否则 `/api/config` 返回 `configured: false`，地图无法加载）：
   - 在高德开放平台控制台创建 **Web 端（JS API）** Key，填入 `AMAP_JS_KEY` 和对应的 `AMAP_SECURITY_CODE`。
3. 按需在 `.env.local` 中选择 AI 模式配置：
   - **自部署直连**：填写 `OPENAI_API_KEY`、`OPENAI_BASE_URL`（默认 `https://api.deepseek.com/v1`）和 `OPENAI_MODEL`（默认 `deepseek-chat`）；
   - **纯前端 BYOK**：不填写 `OPENAI_API_KEY` 与 `LICENSE_SERVER_URL`，启动后直接在页面填写自己的云端模型 `Base URL`、`API Key` 与 `Model`；
   - **许可证平台模式**：填写 `LICENSE_SERVER_URL`。
4. 安装依赖并启动开发服务器：

```bash
npm ci
npm run dev
```

开发模式通过 `vinext dev` 启动（监听 `0.0.0.0:5173`），启动后在浏览器访问 `http://localhost:5173` 即可体验地图与 AI 分析。  
定位在移动端通常要求 HTTPS；本机 `localhost` 可直接用于开发测试。

## 环境变量

| 变量 | 用途 | 默认值 | 是否下发浏览器 |
| --- | --- | --- | --- |
| `AMAP_JS_KEY` | 加载高德 JS API 2.0（必填） | - | 是 |
| `AMAP_SECURITY_CODE` | 高德 JS API 安全密钥（必填） | - | 是 |
| `OPENAI_API_KEY` | 服务端直连 OpenAI 兼容接口密钥（亦兼容 `CUSTOM_LLM_API_KEY`） | 空 | **否**（仅服务端） |
| `OPENAI_BASE_URL` | 服务端直连接口 Base URL（亦兼容 `CUSTOM_LLM_BASE_URL`） | `https://api.deepseek.com/v1` | **否**（仅服务端） |
| `OPENAI_MODEL` | 服务端直连默认模型名称（亦兼容 `CUSTOM_LLM_MODEL`） | `deepseek-chat` | **否**（仅服务端） |
| `LICENSE_SERVER_URL` | 可选：统一许可证后台 HTTPS 地址 | 空 | **否**（仅服务端） |

> `/api/config` 仅向浏览器返回高德地图配置（`key`、`securityCode`、`configured`）及布尔标识 `hasServerLlm`、`hasLicenseServer`，绝不会泄露服务端 API Key 或上游接口地址。

## 构建与生产启动

```bash
npm ci
npm run build
```

生产构建使用 Vinext + Nitro（`node_server` 预设），入口文件为 `.output/server/index.mjs`，不依赖 Wrangler、workerd 或服务器的 GLIBC 新版本。

本地验证生产产物时，可执行：

```bash
# Node 默认不会自动读取 .env.local，可通过 --env-file 加载环境变量
node --env-file=.env.local .output/server/index.mjs
# 或注入环境变量后使用：
# PORT=3000 npm run start
```

> `npm run start` 默认执行 `node .output/server/index.mjs`，默认监听 `3000` 端口（可通过 `HOST` 与 `PORT` 环境变量覆盖）。请确保运行进程能够读取到 `AMAP_JS_KEY`、`AMAP_SECURITY_CODE` 等环境变量。

## Node 项目部署（宝塔 / 自建服务器）

服务器需要 Node.js 22.13 或更高版本。在项目目录执行：

```bash
npm ci
npm run build
```

以宝塔 Node 项目为例，可使用以下配置：

```text
项目目录：/www/wwwroot/company-map
启动命令：npm run start
端口：8787
Node 版本：22
```

同时配置环境变量（以服务端直连模式为例）：

```env
NODE_ENV=production
HOST=127.0.0.1
PORT=8787
AMAP_JS_KEY=your_amap_js_key
AMAP_SECURITY_CODE=your_amap_security_code
OPENAI_API_KEY=sk-your-api-key
OPENAI_BASE_URL=https://api.deepseek.com/v1
OPENAI_MODEL=deepseek-chat
```

启动后将网站根路径反向代理到 `http://127.0.0.1:8787`，关闭代理缓存，并为正式域名启用 HTTPS。每次更新代码后重新执行 `npm ci && npm run build`，再重启 Node 项目。

PWA 清单位于 `public/manifest.webmanifest`，Service Worker 位于 `public/sw.js`。地图底图与实时 POI 查询需要联网。

## 开源协议

本项目基于 [非商业个人使用协议](./LICENSE) 开源：**仅限个人自用、学习研究及无偿推荐给朋友自己使用，严禁用于任何个人盈利或商业用途（包括倒卖源码、收费代部署或对外收费运营）。**
