# FResume（ResumeDNA）

AI 驱动的求职简历工作台：集成了**个人知识库、从 0 引导式生成简历、简历区域拆解与对话润色、岗位 JD 匹配与定向改写、面试指南生成、网申包自动提取及 Chrome 浏览器网申助手**。

本项目采用 **非商业个人使用协议**（[LICENSE](./LICENSE)）开源：**仅限个人自用、学习研究及无偿推荐给朋友自己使用，严禁用于任何形式的个人盈利或商业用途**；支持**平台默认模型配额模式**与**用户自带 API Key（BYOK）双模式**运行。

> 📘 **详细使用手册文档**：[飞书在线使用手册](https://lcnm792yr1ai.feishu.cn/wiki/YTy9wEgB9iu40Skr2iKcVvQgnLc)

---

## 一、项目架构

仓库为 Monorepo 结构，包含三个核心子工程与配套资源：

```text
resume-craft-ai/
├── frontend/          # Web 前端（Vue 3 + TypeScript + Vite + Pinia + PWA）
├── back/              # FastAPI 后端（SQLAlchemy Async + MySQL + Redis + LangChain）
├── extension/         # Chrome 扩展（Manifest V3 侧边栏网申包助手）
├── server_fonts/      # 服务端文档渲染字体资源（用于 LibreOffice PDF/图片转换）
└── LICENSE            # 非商业个人使用协议（仅限自用，禁止盈利）
```

### 1. Web 前端（`frontend/`）
- **技术栈**：Vue 3.5 + TypeScript + Vite 6 + Pinia + Vue Router + Tailwind CSS v4 + `vite-plugin-pwa`。
- **核心模块**：
  - 功能信息墙（`/wall`）、个人知识库（`/wall/knowledge`）、8 步引导式从 0 生成简历（`/onboarding/guided`）
  - 简历工作台（`/workspace`）：基于 `docx-preview` / `pdfjs-dist` 的原版预览、区域拆解对话、岗位匹配流水线（SSE 实时流式推送）、面试指南、网申包与投递记录册
  - 统一请求层：`axios` 全局拦截器（`src/main.ts`）与原生 `fetch` SSE 流封装（`src/utils/sse.ts`）
  - 用户菜单「AI 模型设置」：支持切换平台默认模型与自定义 OpenAI 兼容模型（配置仅保存在浏览器 `localStorage`）

### 2. FastAPI 后端（`back/`）
- **技术栈**：Python >= 3.11、FastAPI、SQLAlchemy 2.0 (aiomysql)、Redis、LangChain (`langchain-openai`)、PyMuPDF (`fitz`)、structlog。
- **核心能力**：
  - JWT 鉴权、演示账号只读保护（`DemoAccountMiddleware`）、滑动窗口限流（`RateLimitMiddleware`）
  - 订阅套餐与功能/调用配额体系（`QuotaMiddleware`、`feature_quota.py`、`trial_quota.py`）
  - 请求级自定义模型中间件（`CustomLLMMiddleware`）与 `ContextVar` 模型路由器（`app/llm/providers.py`）
  - 16 条 LangChain 业务链路（简历解析、区域拆解、逐段改写、1 页压缩、岗位匹配、面试指南、网申包抽取、岗位推荐等）

### 3. Chrome 扩展（`extension/`）
- 基于 Manifest V3 的「FRESUME 网申包助手」侧边栏扩展。
- 支持登录账号后在任意招聘网申页面侧边栏查看、检索并一键复制个人网申包字段；可在扩展设置页配置后端 API 地址。

---

## 二、外部依赖服务

完整功能依赖以下外部基础设施与工具：

| 服务 / 组件 | 用途说明 | 是否必需 |
| --- | --- | --- |
| **MySQL 8.0+** | 存储用户、简历、知识库、岗位匹配、面试指南、网申包、订阅订单等核心数据 | **必需** |
| **Redis** | 滑动窗口限流、AI 调用配额计数、功能日配额统计 | **必需** |
| **LibreOffice (`soffice`)** | 后端 `.docx` 转 PDF / 预览图渲染、PDF 上传转 `.docx` 解析链路 | **上传/导出链路必需** |
| **阿里云 OSS（含 RAM STS）** | 前端直传简历/JD 截图、后端读写文档与预览图 | **文件上传/预览/导出链路必需**（仅本地纯文本测试可暂不填） |
| **阿里云 OCR** | 识别岗位 JD 图片与网申截图中的文本内容（`ALIYUN_OCR_*`） | 图片识别必需（纯文本 JD 可跳过） |
| **阿里云智能语音交互（NLS）** | 简历分析追问语音输入与复盘录音文件识别（`ALIYUN_NLS_*`） | 可选 |
| **OpenAI 兼容云端 LLM 服务** | 平台默认模型（`.env` 配置 `LLM_*`）或用户前端自定义模型 | 二选一即可 |

---

## 三、双模式 AI 接入说明（平台配额 vs 用户自定义模型）

本项目保留完整的账号登录与订阅配额体系，同时支持用户自带主流云端大模型 API Key：

| 模式 | 适用场景 | 鉴权与配额行为 | 密钥存储位置 |
| --- | --- | --- | --- |
| **平台默认模型** | 托管部署、由运营方统一提供模型额度 | 使用后端 `.env` 中的 `LLM_API_KEY` / `LLM_MODEL`；受 `trial_quota` / `feature_quota` / `QuotaMiddleware` 约束 | 服务端环境变量 `.env` |
| **自定义 AI 模型（BYOK）** | 开源自部署或用户自带云端 API Key | 仍需正常登录鉴权（`get_current_user`）及演示账号/接口限流保护；当请求携带合法 `X-LLM-*` 请求头且后端 `CUSTOM_LLM_EXEMPT_QUOTA=true` 时，豁免平台 AI 调用与功能配额 | **仅保存在用户浏览器 `localStorage`**，不上传服务端入库 |

### 技术实现机制
1. **前端注入**：用户在右上角菜单打开 **「AI 模型设置」**，可选择预设（DeepSeek、OpenAI、通义千问 Qwen、Kimi、硅基流动 SiliconFlow）或点击 **「+ 自定义模型」** 配置任意 OpenAI 兼容端点（支持 `OpenAI Chat Completions 格式`、可选「模型展示名称」以及 **「完整 URL」** 开关——关闭时自动补充 `/v1` 与 `/chat/completions`，开启后按完整请求地址直连），并支持点击 **「测试连接」**（调用 `POST /api/v1/llm/test`）。请求地址、模型 ID 与 API 密钥均需填写非空值；启用后，前端同源 `axios` 请求与 `streamSSE` 流式请求会自动注入：
   - `X-LLM-Base-URL`
   - `X-LLM-API-Key`
   - `X-LLM-Model`
   - `X-LLM-Full-URL`（仅当开启「完整 URL」开关时注入 `'true'`）
2. **后端零侵入路由**：`CustomLLMMiddleware` 校验请求头合法性（请求地址必须为 `http://` 或 `https://`，`API Key` 与 `Model` 均不能为空，绝不写入日志）并解析 `X-LLM-Full-URL` 后写入 `contextvars.ContextVar`。当 `full_url=True` 时，后端不做自动 `/v1` 补全并通过拆分基址/query 或 `httpx` 请求钩子直连目标完整 URL；`get_llm()` 优先从按 `(api_key, base_url, model, full_url)` 缓存的客户端池返回实例，未设置时自动回退系统默认模型。
3. **非 DeepSeek 模型兼容**：仅当模型名包含 `deepseek` 时才附带 `extra_body={"thinking": {"type": "disabled"}}`，避免 OpenAI / Qwen / Kimi 等主流云端模型上游因非标字段返回 `400`。

---

## 四、本地开发步骤

### 1. 环境准备
- Python >= 3.11
- Node.js >= 20 & npm
- MySQL 8.0+ 与 Redis
- LibreOffice（macOS 可通过 `brew install --cask libreoffice`，Linux 安装 `libreoffice`，并建议安装 `server_fonts/` 中的字体避免中文渲染方框；若缺失会在启动日志打印警告并禁用 PDF 转文档链路）

### 2. 初始化数据库
在 MySQL 中创建数据库并导入完整表结构（`back/sql/right-resumedna.sql` 已包含 `resume_templates`、`user_profile_sources` 等全部最新表结构）：

```bash
mysql -u root -p -e "CREATE DATABASE resumedna CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
mysql -u root -p resumedna < back/sql/right-resumedna.sql
```

> **重要**：全新数据库只需导入 `back/sql/right-resumedna.sql`，**不要重复执行 `back/sql/0002_*.sql` ~ `back/sql/0009_*.sql` 历史增量脚本**（这些脚本仅用于旧版本数据库升级；后端启动时 `back/app/db/startup_migrations.py` 也会自动执行幂等迁移检查）。

### 3. 启动后端（`back/`）

> **依赖安装说明**：请使用 `pip install -r requirements.txt` 安装完整运行依赖（`back/pyproject.toml` 缺少 `python-docx`、`Pillow`、`python-dotenv`、`aliyun-python-sdk-*` 等包，**请勿使用 `pip install -e .`**）。

```bash
cd back
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# 编辑 .env：至少填写 DATABASE_URL、DATABASE_URL_SYNC、REDIS_URL、SECRET_KEY、ALLOWED_ORIGINS
# 本地开发建议设置 ENV=development、DEBUG=true（开启 /docs 接口文档）

uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

后端默认监听 `http://localhost:8000`：
- 健康检查：`GET http://localhost:8000/api/v1/health`
- 接口文档：`http://localhost:8000/docs`（仅当 `ENV` 不为 `production` 时启用）

### 4. 启动前端（`frontend/`）

```bash
cd frontend
npm install
npm run dev
```

前端默认监听 `http://localhost:5173`，已在 `frontend/vite.config.ts` 中配置 `/api` 代理至 `http://localhost:8000`。

构建生产产物：

```bash
cd frontend
npm run build
```

### 5. 加载 Chrome 扩展（可选，`extension/`）
1. 打开 Chrome 浏览器访问 `chrome://extensions/`，开启右上角 **「开发者模式」**。
2. 点击 **「加载已解压的扩展程序」**，选择仓库中的 `extension/` 目录。
3. 在扩展设置页将后端 API 地址配置为本地地址（默认 `http://localhost:8000`）或你的生产域名（需同步在 `extension/manifest.json` 的 `host_permissions` 中声明）。

---

## 五、环境变量说明（`back/.env.example`）

### 启动必填项与本地测试说明

| 变量名 | 是否必需 | 说明 | 示例 / 本地测试建议 |
| --- | --- | --- | --- |
| `DATABASE_URL` / `DATABASE_URL_SYNC` | **启动必需** | MySQL 8.0+ 异步（`aiomysql`）与同步（`pymysql`）连接串 | `mysql+aiomysql://root:密码@127.0.0.1:3306/resumedna` |
| `REDIS_URL` | **启动必需** | Redis 连接地址（用于限流、配额计数等） | 本地无密码：`redis://127.0.0.1:6379/0` |
| `SECRET_KEY` | **启动必需** | JWT 签名密钥（建议使用 `openssl rand -hex 32` 生成；`ENV=production` 时禁止默认占位值） | 随机 64 位 hex |
| `ALLOWED_ORIGINS` | **启动必需** | CORS 允许的来源（英文逗号分隔） | 本地开发填 `http://localhost:5173` 或 `*` |
| `ENV` / `DEBUG` | 建议本地调整 | 运行环境（`development` / `production`）与调试开关 | 本地开发建议 `development` / `true`（启用 `/docs`） |
| `ALIYUN_OSS_*` | **文件链路必需** | 阿里云 OSS Bucket、Endpoint、Region、AK/SK 与 RAM STS 角色 ARN（含 `ALIYUN_OSS_ACCESS_KEY_ID`、`ALIYUN_OSS_ACCESS_KEY_SECRET`、`ALIYUN_OSS_BUCKET`、`ALIYUN_OSS_ENDPOINT`、`ALIYUN_OSS_REGION`、`ALIYUN_OSS_STS_ROLE_ARN`） | 仅在测试简历/图片上传、预览渲染和导出时用到；本地纯文本链路（如登录、引导生成、纯文本匹配）测试时可暂不配置，后端可正常启动 |
| `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | AI 链路二选一 | 平台默认 OpenAI 兼容大模型配置（`LLM_PROVIDER` 支持 `deepseek` / `openai` / `qwen`）；留空时可登录后在前端「AI 模型设置」填写个人云端 Key | `https://api.deepseek.com` |
| `CUSTOM_LLM_EXEMPT_QUOTA` | 可选 | 用户启用自定义模型时是否豁免平台 AI 调用与功能配额 | `true` |
| `ALIYUN_OCR_*` | 可选 | 阿里云通用文字识别凭证与地域（用于图片 JD / 截图识别） | 纯文本 JD 测试可留空 |
| `ALIYUN_NLS_*` | 可选 | 阿里云智能语音交互 AppKey 与 RAM 子账号凭证（用于语音输入/复盘音频） | 不使用语音功能可留空 |
| `SUBSCRIPTION_QR_BASE_URL` | 可选 | 订阅弹窗收款二维码静态资源根路径（留空则不展示收款码） | 空 |
| `MOCK_MODE` | 可选 | 仅部分内部测试逻辑使用，真实联调请保持 `false` | `false` |
| `SENTRY_DSN` | 可选 | Sentry 错误监控 DSN | 空 |

前端可选环境变量（`frontend/.env` 或构建环境）：
- `VITE_API_BASE`：后端 API 前缀（生产默认 `/api`）
- `VITE_LEGACY_URL`：可选，配置后在登录页右上角显示旧版本入口链接；未配置时不显示。
