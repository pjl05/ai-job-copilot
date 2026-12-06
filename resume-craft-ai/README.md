# FResume（ResumeDNA）

AI 驱动的求职简历工作台：集成了**个人知识库、从 0 引导式生成简历、简历区域拆解与对话润色、岗位 JD 匹配与定向改写、面试指南生成、网申包自动提取及 Chrome 浏览器网申助手**。

本项目采用 **MIT License** 开源，支持**平台默认模型配额模式**与**用户自带 API Key / 本地模型（BYOK）双模式**运行。

---

## 一、项目架构

仓库为 Monorepo 结构，包含三个核心子工程与配套资源：

```text
Last-FResume/
├── frontend/          # Web 前端（Vue 3 + TypeScript + Vite + Pinia + PWA）
├── back/              # FastAPI 后端（SQLAlchemy Async + MySQL + Redis + LangChain）
├── extension/         # Chrome 扩展（Manifest V3 侧边栏网申包助手）
├── server_fonts/      # 服务端文档渲染字体资源（用于 LibreOffice PDF/图片转换）
└── LICENSE            # MIT 开源协议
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
| **阿里云 OSS（含 RAM STS）** | 前端直传简历/JD 截图、后端读写文档与预览图 | **文件上传链路必需** |
| **阿里云 OCR** | 识别岗位 JD 图片与网申截图中的文本内容（`ALIYUN_OCR_*`） | 图片识别必需（纯文本 JD 可跳过） |
| **阿里云智能语音交互（NLS）** | 简历分析追问语音输入与复盘录音文件识别（`ALIYUN_NLS_*`） | 可选 |
| **OpenAI 兼容 LLM 服务** | 平台默认模型（`.env` 配置 `LLM_*`）或用户前端自定义模型 | 二选一即可 |

---

## 三、双模式 AI 接入说明（平台配额 vs 用户自定义模型）

本项目保留完整的账号登录与订阅配额体系，同时支持用户自带 API Key 或本地大模型：

| 模式 | 适用场景 | 鉴权与配额行为 | 密钥存储位置 |
| --- | --- | --- | --- |
| **平台默认模型** | 托管部署、由运营方统一提供模型额度 | 使用后端 `.env` 中的 `LLM_API_KEY` / `LLM_MODEL`；受 `trial_quota` / `feature_quota` / `QuotaMiddleware` 约束 | 服务端环境变量 `.env` |
| **自定义 AI 模型（BYOK）** | 开源自部署或用户自带 Key / 本地 Ollama | 仍需正常登录鉴权（`get_current_user`）及演示账号/接口限流保护；当请求携带合法 `X-LLM-*` 请求头且后端 `CUSTOM_LLM_EXEMPT_QUOTA=true` 时，豁免平台 AI 调用与功能配额 | **仅保存在用户浏览器 `localStorage`**，不上传服务端入库 |

### 技术实现机制
1. **前端注入**：用户在右上角菜单打开 **「AI 模型设置」**，可选择预设（DeepSeek、OpenAI、通义千问 Qwen、Kimi、SiliconFlow、本地 Ollama）或自定义任意 OpenAI 兼容端点，并支持点击 **「测试连接」**（调用 `POST /api/v1/llm/test`）。启用后，前端同源 `axios` 请求与 `streamSSE` 流式请求会自动注入：
   - `X-LLM-Base-URL`
   - `X-LLM-API-Key`（本地地址 `localhost` / `127.0.0.1` 留空时自动以 `ollama` 占位）
   - `X-LLM-Model`
2. **后端零侵入路由**：`CustomLLMMiddleware` 校验请求头合法性（必须为 `http://` 或 `https://`，绝不写入日志）后写入 `contextvars.ContextVar`。`get_llm()` 优先从按 `(api_key, base_url, model)` 缓存的客户端池返回实例，未设置时自动回退系统默认模型。
3. **非 DeepSeek 模型兼容**：仅当模型名包含 `deepseek` 时才附带 `extra_body={"thinking": {"type": "disabled"}}`，避免 OpenAI / Qwen / Kimi / Ollama 等上游因非标字段返回 `400`。

---

## 四、本地开发步骤

### 1. 环境准备
- Python >= 3.11
- Node.js >= 20 & npm
- MySQL 8.0+ 与 Redis
- LibreOffice（macOS 可通过 `brew install --cask libreoffice`，Linux 安装 `libreoffice`，并建议安装 `server_fonts/` 中的字体避免中文渲染方框）

### 2. 初始化数据库
在 MySQL 中创建数据库并导入初始表结构与增量迁移 SQL：

```bash
mysql -u root -p -e "CREATE DATABASE resumedna CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
mysql -u root -p resumedna < back/sql/right-resumedna.sql
```

> 注：请按需要依次执行 `back/sql/0002_*.sql` ~ `back/sql/0009_*.sql`（`back/app/db/startup_migrations.py` 也会在启动时处理部分启动迁移）。

### 3. 启动后端（`back/`）

```bash
cd back
python3 -m venv .venv
source .venv/bin/activate
pip install -e .

cp .env.example .env
# 编辑 .env，填写数据库、Redis、SECRET_KEY、OSS 等配置

uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

后端默认监听 `http://localhost:8000`，开发环境下接口文档位于 `http://localhost:8000/docs`。

### 4. 启动前端（`frontend/`）

```bash
cd frontend
npm install
npm run dev
```

前端默认监听 `http://localhost:5173`，已在 `vite.config.ts` 中配置 `/api` 代理至 `http://localhost:8000`。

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

| 变量名 | 说明 | 示例 / 默认值 |
| --- | --- | --- |
| `ENV` / `DEBUG` | 运行环境（`development` / `production`）与调试开关 | `production` / `false` |
| `ALLOWED_ORIGINS` | CORS 允许的来源（逗号分隔） | `http://localhost:5173` |
| `SECRET_KEY` | JWT 签名密钥（生产环境必须使用 `openssl rand -hex 32` 生成） | 随机 64 位 hex |
| `DATABASE_URL` / `DATABASE_URL_SYNC` | MySQL 异步（`aiomysql`）与同步（`pymysql`）连接串 | `mysql+aiomysql://...` |
| `REDIS_URL` | Redis 连接地址 | `redis://127.0.0.1:6379/0` |
| `ALIYUN_OSS_*` | 阿里云 OSS Bucket、Endpoint、Region、AK/SK 与 RAM STS 角色 ARN | 参见 `back/.env.example` |
| `ALIYUN_OCR_*` | 阿里云通用文字识别凭证与地域（用于图片 JD / 截图识别） | 可选 |
| `ALIYUN_NLS_*` | 阿里云智能语音交互 AppKey 与 RAM 子账号凭证（用于语音输入） | 可选 |
| `LLM_PROVIDER` / `LLM_BASE_URL` / `LLM_MODEL` / `LLM_API_KEY` | 平台默认 OpenAI 兼容大模型配置；留空时可完全依赖前端自定义模型 | `https://api.deepseek.com` |
| `CUSTOM_LLM_EXEMPT_QUOTA` | 用户启用自定义模型时是否豁免平台 AI 调用与功能配额 | `true` |
| `SUBSCRIPTION_QR_BASE_URL` | 订阅弹窗收款二维码静态资源根路径（留空则不展示收款码） | 空 |
| `MOCK_MODE` | 是否启用链路的静态 Mock 数据模式 | `false` |

前端可选环境变量（`frontend/.env` 或构建环境）：
- `VITE_API_BASE`：后端 API 前缀（生产默认 `/api`）
- `VITE_LEGACY_URL`：可选，配置后在登录页右上角显示旧版本入口链接；未配置时不显示。
