<p align="center">
  <img src="./assets/logo.svg" width="140" alt="AI Job Copilot Logo">
</p>

<p align="center">
  <b>简体中文</b> · <a href="./README.en.md">English</a>
</p>

<p align="center">
  <a href="./LICENSE"><img alt="License" src="https://img.shields.io/badge/license-Non--Commercial-161616?style=flat-square&labelColor=161616"></a>
  <a href="https://github.com/pjl05/ai-job-copilot/stargazers"><img alt="GitHub Stars" src="https://img.shields.io/github/stars/pjl05/ai-job-copilot?style=flat-square&color=223BFF&labelColor=161616"></a>
  <img alt="BYOK" src="https://img.shields.io/badge/AI-OpenAI%20%7C%20DeepSeek%20%7C%20Qwen%20%7C%20Kimi-223BFF?style=flat-square&labelColor=161616">
  <img alt="Stack Web" src="https://img.shields.io/badge/Web-Vue3%20%2B%20FastAPI%20%2B%20Next.js-161616?style=flat-square&labelColor=161616">
  <img alt="Stack Desktop" src="https://img.shields.io/badge/Desktop-Rust%20Tauri%20%2B%20PyQt6%20Whisper-161616?style=flat-square&labelColor=161616">
</p>

<h1 align="center">AI Job Copilot：全链路开源 AI 求职与效率工具套件</h1>

<p align="center">
  <b>一套打通「简历精修与网申 → 公司探索 → 刷题问答 → 实时语音学习辅助」的全栈 AI 工具合集。</b><br>
  历经真实竞赛获奖与上线运营（累计服务 <b>6,000+</b> 用户）验证后全面开源，原生支持 <b>BYOK 自定义主流大模型</b> 与 <b>免配置托管激活码</b> 双轨运行。
</p>

<p align="center">
  <img src="./assets/hero-banner.jpg" width="100%"
       alt="AI Job Copilot 全景介绍：FResume 简历工作台、魔法图找公司、魔法笔刷题助手、魔法面语音助手">
</p>

## 快速直达

<p align="center">
  <a href="#1-resume-craft-ai-简历求职工作台"><img alt="FResume" src="https://img.shields.io/badge/01-简历求职工作台-223BFF?style=for-the-badge&labelColor=161616"></a>
  <a href="#2-company-radar-map-找公司雷达地图"><img alt="Company Map" src="https://img.shields.io/badge/02-找公司雷达地图-223BFF?style=for-the-badge&labelColor=161616"></a>
  <a href="#3-algo-hotkey-assistant-桌面刷题与问答助手"><img alt="AlgoAssistant" src="https://img.shields.io/badge/03-桌面刷题与问答助手-223BFF?style=for-the-badge&labelColor=161616"></a>
  <a href="#4-voice-copilot-assistant-实时语音-ai-悬浮助手"><img alt="Face Assistant" src="https://img.shields.io/badge/04-实时语音悬浮助手-223BFF?style=for-the-badge&labelColor=161616"></a>
</p>

<p align="center">
  <sub>四个子项目技术栈相互独立，可按需单独部署或运行；Web 端支持 <b>Windows / macOS / Linux / Docker / PWA</b>，桌面端针对 <b>Windows 10/11</b> 做了深度系统特性适配。</sub>
</p>

---

## 核心模块详解

### 1. `resume-craft-ai` —— 简历求职工作台

> **解决痛点**：传统 AI 改简历只会整段重写、格式全乱；网申填表反复复制粘贴耗时低效。

- **个人知识库 & 8 步引导建表**：从零梳理项目经历、技能栈与量化成果，生成结构化专业简历。
- **三级简历画布 & 区域对话润色**：左侧原版 PDF/DOCX 预览，右侧按模块拆解评分，支持针对单一经历多轮追问改写与一页纸智能压缩。
- **岗位 JD 匹配流水线（SSE 实时流）**：上传岗位截图或文本 JD，自动提取核心要求，输出匹配度评分、短板分析、定向改写建议及专属面试准备指南。
- **Chrome MV3 网申包助手**：自动抽取个人网申字段，在任意招聘官网侧边栏一键检索与复制填入。

📖 开发与部署文档：[**查看 `resume-craft-ai/README.md`**](./resume-craft-ai/README.md) · 📘 详细使用手册：[**飞书在线使用手册**](https://lcnm792yr1ai.feishu.cn/wiki/YTy9wEgB9iu40Skr2iKcVvQgnLc)

---

### 2. `company-radar-map` —— 找公司雷达地图

> **解决痛点**：求职只盯着大厂海投竞争激烈，想找周边中小公司或特定行业团队却不知从何筛起。

- **LBS + 高德地图 POI 雷达**：自动定位并检索周边名称或分类相关的企业 POI，直观呈现地理位置分布。
- **AI 公司洞察 & 岗位匹配**：点击任意公司即可调用 AI 分析主营业务类型、适合投递的技术栈/岗位方向，并结合个人简历给出匹配评估与收藏管理。
- **三模式灵活运行**：支持**服务端 `.env` 直连**、**浏览器端 BYOK 自定义模型**与**平台激活码模式**，无许可证服务器也可独立部署。

📖 开发与部署文档：[**查看 `company-radar-map/README.md`**](./company-radar-map/README.md) · 📘 详细使用手册：[**飞书在线使用手册**](https://lcnm792yr1ai.feishu.cn/wiki/YpUEw64gjiuwAkk85nochNBInag)

---

### 3. `algo-hotkey-assistant` —— 桌面刷题与问答效率助手

> **解决痛点**：在学习刷题或整理技术资料时，频繁切换浏览器与对话窗口打断思路。

- **Rust + Tauri 极轻量后台托盘**：无臃肿主窗口，静默驻留系统托盘，内存与启动开销极低。
- **三通道热键流**：
  - `Ctrl + Q`（算法题）：按指定语言生成完整题解代码并写入剪贴板，支持**整段复制或按字符数分段输出**（`Ctrl + E` 取下一段）。
  - `Ctrl + W`（通用技术问答）：快速整理简答、概念辨析与填空笔记。
  - `Ctrl + R`（选择解析）：右下角透明微浮层展示精简结果，支持字体、颜色、透明度与停留时长实时预览。

📖 编译打包与配置指南：[**查看 `algo-hotkey-assistant/README.md`**](./algo-hotkey-assistant/README.md) · 📘 详细使用手册：[**飞书在线使用手册**](https://lcnm792yr1ai.feishu.cn/wiki/HFgcwwQ3winH8hknxilc3xPpn5d)

---

### 4. `voice-copilot-assistant` —— 实时语音识别与 AI 悬浮助手

> **解决痛点**：模拟面试复盘、技术分享或外语/专业会议中，来不及手动整理语音要点与结构化参考思路。

- **全本地离线语音识别**：基于 `faster-whisper` + `webrtcvad`，支持麦克风、系统音频回环（Windows WASAPI）或双路采集，音频转写全程本地完成，保护隐私。
- **上下文背景记忆与热词提取**：预先分析个人资料、岗位描述或学习主题，自动提取专有名词热词提升识别准确率。
- **悬浮窗展示与热键控制**：`Ctrl + Space` 控制单轮采集与整合回答，支持字号、描边、行宽、透明度调节与一键「测试连接」。

📖 本地语音模型准备与运行指南：[**查看 `voice-copilot-assistant/README.md`**](./voice-copilot-assistant/README.md) · 📘 详细使用手册：[**飞书在线使用手册**](https://lcnm792yr1ai.feishu.cn/wiki/UgBPwGYFIiHwdvkMhxacrTvrn0c)

---

## 接入你自己的 AI 模型（BYOK）

四个项目在本次开源改造中均已完成 **OpenAI 兼容协议适配**，你可以在前端设置弹窗或桌面端配置界面中选择市场主流云端预设，或点击 **`+ 自定义模型`** 自由接入任意第三方兼容端点（支持 `OpenAI Chat Completions 格式`、`完整 URL` 开关直连非标端点、`模型展示名称` 与「测试连接」）：

| 支持的模型 / 服务 | Base URL 示例 | 推荐 Model 示例 | 说明 |
|---|---|---|---|
| **DeepSeek** | `https://api.deepseek.com/v1` | `deepseek-chat` | 性价比高，中文与代码能力均衡 |
| **OpenAI / 兼容网关** | `https://api.openai.com/v1` | `gpt-4o-mini` | 标准 OpenAI 接口及各类中转网关 |
| **阿里云百炼（通义千问）** | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` | 国内直连稳定 |
| **Moonshot (Kimi)** | `https://api.moonshot.cn/v1` | `moonshot-v1-8k` | 长文本与中文理解表现优秀 |
| **硅基流动（SiliconFlow）** | `https://api.siliconflow.cn/v1` | `Qwen/Qwen2.5-7B-Instruct` | 多款主流开源模型 API 聚合 |
| **+ 自定义模型** | 任意 `https://...`（可开 `完整 URL`） | 任意 `Model ID` | 支持直连自定义完整路径（不自动追加 `/chat/completions`） |

> 后端与客户端已针对第三方 OpenAI 兼容接口做了参数降级保护（如自动剥离非标准的 `thinking` / `reasoning_effort`、兼容空 `choices` 流式块及 Markdown JSON 代码块清洗），避免接非 DeepSeek 模型时出现 `400` 报错。

---

## 为什么提供双轨模式？

| 对比维度 | 开源自部署 / BYOK 模式 | 平台托管版（可选保留） |
|---|---|---|
| **目标用户** | 开发者、技术同学、喜欢自行配置 API Key 的用户 | 不想配环境、不想注册多平台 Key、追求开箱即用的非技术同学 |
| **模型费用** | 用户自备 API Key 按量直付服务商 | 使用平台聚合好的多方额度（激活码/订阅直接可用） |
| **隐私控制** | 简历、本地语音识别与 API Key 掌握在自己手里或本地浏览器 | 托管服务按平台隐私协议处理 |
| **部署门槛** | 需自行拉取代码、配置 `.env` 或桌面端运行环境 | 下载即用 / 浏览器直连 |
| **后端许可证网关** | 不强制依赖（可跳过激活直接进入工具） | 由开发者私有部署的 `license-server` 提供验证与发码 |

---

## 仓库结构

```text
ai-job-copilot/
├── resume-craft-ai/           # 简历求职工作台（frontend / back / extension / server_fonts）
├── company-radar-map/         # 找公司雷达地图（Next.js + Vinext/Nitro PWA）
├── algo-hotkey-assistant/     # 桌面刷题与问答效率助手（Rust + Tauri）
├── voice-copilot-assistant/   # 实时语音识别与 AI 悬浮助手（Python + PyQt6 + faster-whisper）
├── .gitignore
├── LICENSE                    # 非商业个人使用协议（仅限自用，禁止盈利）
└── README.md
```

---

## 快速开始

请先克隆仓库，再根据需要进入对应子目录启动：

```bash
git clone https://github.com/pjl05/ai-job-copilot.git
cd ai-job-copilot
```

<details>
<summary><b>1. 启动 resume-craft-ai（简历求职工作台）</b></summary>

```bash
# 1）初始化数据库（需要 MySQL 8.0+ 与 Redis）
mysql -u root -p -e "CREATE DATABASE resumedna CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
mysql -u root -p resumedna < resume-craft-ai/back/sql/right-resumedna.sql

# 2）启动后端（需要 Python 3.11+）
cd resume-craft-ai/back
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # 按注释填写数据库、Redis、SECRET_KEY、OSS 等配置
uvicorn app.main:app --reload --port 8000

# 3）启动前端（需要 Node.js 20+）
cd ../frontend
npm install
npm run dev
```

登录后在右上角用户菜单打开 **「AI 模型设置」**，即可切换到自定义 OpenAI 兼容模型并点击「测试连接」。

</details>

<details>
<summary><b>2. 启动 company-radar-map（找公司雷达地图）</b></summary>

```bash
cd company-radar-map
cp .env.example .env.local   # 填写 AMAP_JS_KEY、AMAP_SECURITY_CODE 与可选 OPENAI_API_KEY
npm ci
npm run dev
```

也可不在 `.env.local` 填 AI Key，启动后直接在网页端设置面板填入你的 `Base URL / API Key / Model`（存在浏览器本地 `localStorage`）。

</details>

<details>
<summary><b>3. 运行或打包 algo-hotkey-assistant（桌面刷题助手）</b></summary>

```bash
# 需要 Rust 工具链与 Node.js 18+ / pnpm（推荐 Windows 构建或运行）
cd algo-hotkey-assistant
pnpm install
pnpm dev                      # 开发运行（等价于 cargo run）
# pnpm build                  # 打包安装程序
```

</details>

<details>
<summary><b>4. 运行 voice-copilot-assistant（实时语音 AI 悬浮助手）</b></summary>

```bash
# 完整音频捕获与悬浮窗隐私保护需 Windows 10/11 + Python 3.11+
cd voice-copilot-assistant
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python download_model.py      # 一键下载 Whisper small 模型到 models/small（优先国内镜像）
python main.py
```

首次启动在引导窗点击 **「使用自定义 AI 模型（OpenAI 兼容）」**，填入模型配置并测试连接即可进入。

</details>

---

## 常见问题（FAQ）

**我的 API Key 会上传到原作者服务器吗？**  
不会。在自定义模型模式下，桌面端配置仅保存在本机配置文件中，Web 端配置仅保存在你浏览器的 `localStorage`（仅向当前自部署后端透传以发起模型请求，不会入库或打印到日志）。

**没有自己的服务器或云存储，只跑单机版推荐先体验哪几个项目？**  
- **最轻量上手**：`company-radar-map`（只需申请免费的高德 JS API Key + 任意大模型 Key 即可本地跑通）、`algo-hotkey-assistant` 和 `voice-copilot-assistant`（只需大模型 Key 即可桌面运行，无需 MySQL/Redis）。  
- **完整全栈体验**：`resume-craft-ai` 功能最全，需要配合 MySQL、Redis、LibreOffice 与阿里云 OSS（详见其子目录 `README.md`）。

**为什么项目已经上线变现过还要开源？**  
四个项目自 2026 年 7 月启动，经历竞赛获奖与秋招上线后，希望能把整套全栈工程实践（Web 全栈、浏览器扩展、LBS PWA、Rust 桌面端、Python 本地语音管道）沉淀出来，帮助更多开发者学习 AI 应用落地；同时保留平台配置兼容能力，方便后续继续迭代生态。

**桌面端与语音工具的合规使用边界是什么？**  
`algo-hotkey-assistant` 与 `voice-copilot-assistant` 定位为**技术刷题练习、模拟面试复盘与实时语音笔记辅助工具**，请严格遵守所在学校、招聘单位及考试平台的相关规定。

---

## 开源说明与使用协议（必读）

本项目基于 [非商业个人使用协议](./LICENSE) 开源，**仅限个人学习、自用及无偿推荐给朋友自己使用，严禁用于任何个人盈利或商业用途**：

- **✅ 允许使用**：
  - 自己拉取源码、本地部署或编译后个人使用；
  - 用于个人学习、技术研究或二次开发自用；
  - **无偿**将仓库分享、推荐给朋友或同学自己使用。
- **❌ 严禁行为**：
  - 严禁直接或变相**倒卖源码、安装包、镜像或激活码**进行个人盈利；
  - 严禁基于本项目搭建**收费网站 / SaaS 服务**、提供**收费代部署 / 代安装**，或打包进**付费社群 / 付费课程**售卖；
  - 严禁去除原作者标识后二次包装对外售卖。

> 如果这套工具对你学习 AI 全栈开发或求职准备有帮助，欢迎点一颗 **Star ⭐** 支持并无偿分享给需要的朋友！如需商业合作或企业授权，请联系原作者获取书面许可。
