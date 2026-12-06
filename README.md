# AI Job Copilot（AI 求职与效率工具全家桶）

一套覆盖**简历精修与网申投递、地图公司探索、桌面刷题问答、实时语音学习辅助**全链路场景的开源 AI 工具合集。

本项目所有模块均已支持 **双模式 AI 接入**：
- **自定义模型模式（BYOK）**：支持用户与开发者自由接入任意 **OpenAI 兼容接口**（DeepSeek、OpenAI、通义千问、Kimi、SiliconFlow，以及本地 **Ollama / vLLM / LM Studio** 等），配置仅保存在本地，零额外平台成本。
- **平台托管模式（可选）**：保留统一许可证服务器 / 平台配额接口，方便希望开箱即用、免配置的普通用户直接体验。

---

## 模块一览

| 目录 | 项目名称 | 定位与核心能力 | 核心技术栈 | 详细文档 |
|---|---|---|---|---|
| [`resume-craft-ai/`](./resume-craft-ai) | **简历求职工作台（FResume）** | 个人知识库、引导式简历生成、区域拆解润色、JD 匹配与定向改写、面试指南生成、Chrome 侧边栏网申包助手 | Vue 3 + TypeScript + FastAPI + MySQL + Redis + LangChain + Chrome MV3 | [查看文档](./resume-craft-ai/README.md) |
| [`company-radar-map/`](./company-radar-map) | **找公司雷达地图（Company Map）** | 基于高德地图的周边公司 POI 探索 PWA，支持 AI 分析公司业务方向与个人简历/求职意向匹配度 | Next.js (Vinext/Nitro) + TypeScript + 高德 JS API 2.0 + PWA | [查看文档](./company-radar-map/README.md) |
| [`algo-hotkey-assistant/`](./algo-hotkey-assistant) | **桌面刷题与问答效率助手（AlgoAssistant）** | 极轻量后台托盘应用，通过全局快捷键对算法题、技术问答题、选择题进行快速解析并自动分段复制或悬浮展示 | Rust + Tauri + Win32 / WebView | [查看文档](./algo-hotkey-assistant/README.md) |
| [`voice-copilot-assistant/`](./voice-copilot-assistant) | **实时语音识别与 AI 悬浮助手（Face Assistant）** | 本地 `faster-whisper` + VAD 实时语音识别（支持麦克风与系统回环音频），结合背景上下文生成简洁回答并悬浮显示 | Python + PyQt6 + faster-whisper + webrtcvad | [查看文档](./voice-copilot-assistant/README.md) |

---

## 仓库结构

```text
ai-job-copilot/
├── resume-craft-ai/           # Web 全栈简历工作台 + Chrome 浏览器扩展
├── company-radar-map/         # 基于地理位置的公司探索与匹配分析 PWA
├── algo-hotkey-assistant/     # Tauri 轻量桌面端刷题与问答效率助手
├── voice-copilot-assistant/   # 本地离线 ASR + 实时语音 AI 悬浮助手
├── LICENSE                    # MIT 开源协议
└── README.md
```

---

## 快速开始

四个子项目相互独立，请按需进入对应子目录并参考各自的 `README.md` 启动或构建：

1. **简历求职工作台**：见 [resume-craft-ai/README.md](./resume-craft-ai/README.md)（支持前端弹窗填写自定义 LLM，后台通过请求上下文无缝路由）。
2. **找公司雷达地图**：见 [company-radar-map/README.md](./company-radar-map/README.md)（支持服务端 `.env` 直连模型或前端「AI 设置」自定义模型，无需强依赖许可证服务）。
3. **桌面刷题与问答助手**：见 [algo-hotkey-assistant/README.md](./algo-hotkey-assistant/README.md)（首次启动即可切换「自定义模型」与「平台激活码」模式）。
4. **实时语音 AI 悬浮助手**：见 [voice-copilot-assistant/README.md](./voice-copilot-assistant/README.md)（支持本地 `models/small` 离线语音识别 + 一键「测试连接」自定义模型）。

---

## 合规与开源声明

- 本仓库内桌面端与语音辅助工具定位为**技术学习、刷题复盘、模拟面试与实时语音笔记辅助工具**，请遵守所在学校、企业及平台的相关规定合法合规使用。
- 本项目基于 [MIT License](./LICENSE) 开源；统一许可证/API 网关后端（`license-server`）不包含在本开源仓库中，开发者与个人用户可通过配置任意 OpenAI 兼容模型或本地 Ollama 完整使用所有功能。
