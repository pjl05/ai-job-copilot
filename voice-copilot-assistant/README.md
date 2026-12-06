# face-assistant

开源实时语音识别与 AI 悬浮助手，面向模拟面试、技术学习与语音笔记等场景。

> 📘 **详细使用手册文档**：[飞书在线使用手册](https://lcnm792yr1ai.feishu.cn/wiki/UgBPwGYFIiHwdvkMhxacrTvrn0c)

程序支持在本地通过 Whisper 实时将麦克风或系统音频转为文字，并调用大语言模型生成简洁回答，以无边框悬浮文字形式置顶展示在屏幕上（Windows 10/11 下默认启用屏幕共享捕获排除与区域裁剪）。

## 核心特性

- **双音频源采集**：支持仅麦克风、仅系统声音（Windows WASAPI 回环），或双路同时采集（优先采纳系统声音并自动增益降噪）。
- **本地离线语音识别（ASR）**：基于 `faster-whisper` + `webrtcvad`，支持自定义专业术语热词，音频识别全程在本地完成。
- **双模式 AI 接入**：
  - **自定义 OpenAI 兼容模型**：支持 DeepSeek、OpenAI、通义千问（Qwen）、Kimi（Moonshot）、硅基流动（SiliconFlow）等常用预设，并提供「+ 自定义模型（手动配置）」与「完整 URL」开关，支持任意兼容 `OpenAI Chat Completions` 格式的云端或自定义端点，内置一键「测试连接」与「重置」。
  - **平台激活码模式**：支持通过一次性兑换码接入托管 API 服务，开箱即用，无需本地保存真实模型密钥。
- **背景预分析与上下文记忆**：支持预先分析个人资料、学习主题或岗位信息，自动提取专有名词热词与结构化参考依据，并在单次会话中保留近期问答上下文。
- **悬浮隐私显示**：Windows 10 (Build 19041+) / Windows 11 下使用 `SetWindowDisplayAffinity` 捕获排除与文字区域裁剪（fail-closed 保护），支持鼠标穿透与字号、颜色、行宽、位置实时预览调整。
- **全局快捷键控制**：默认使用 `Ctrl + Space` 开始/停止本轮语音采集，再次按下后统一合并识别并展示完整回答，避免口语停顿导致误触发。

## 双 AI 模式说明

### 1. 自定义 OpenAI 兼容模型（默认推荐）

适合已有个人云端模型 API Key 的用户：

1. 启动程序后，在引导窗口点击 **「使用自定义 AI 模型（OpenAI 兼容）」**（或进入托盘 `设置...`）。
2. 在「自定义 OpenAI 兼容模型」模式中可从常用预设快速填充（DeepSeek / OpenAI / 通义千问 / Kimi / 硅基流动），或选择 **「+ 自定义模型（手动配置）」** / 点击 **「重置」** 进入纯手动配置：
   - **API 格式**：只读显示 `OpenAI Chat Completions 格式`。
   - **自定义请求地址** + **完整 URL 开关**：例如 `https://api.deepseek.com/v1`、`https://api.openai.com/v1`、`https://dashscope.aliyuncs.com/compatible-mode/v1`、`https://api.moonshot.cn/v1`、`https://api.siliconflow.cn/v1`；关闭「完整 URL」时会自动补齐 `/v1/chat/completions`，开启「完整 URL」后则直接按填入的完整 `http://` 或 `https://` 端点地址请求。
   - **模型 ID**：例如 `deepseek-chat`、`gpt-4o-mini`、`qwen-plus`、`moonshot-v1-8k`、`Qwen/Qwen2.5-7B-Instruct` 等（必填）。
   - **模型展示名称**：可选，最长 64 字，未填时默认显示模型 ID。
   - **API 密钥**：对应服务商或自建网关的 API Key（必填，支持显示/隐藏）。
3. 可点击 **「测试连接」** 验证连通性（会发起一次真实请求，消耗少量模型 Token），确认后点击 **「保存」**。

### 2. 平台激活码模式（免配置）

适合使用托管服务、由管理员统一发放兑换码的用户：

1. 启动引导窗口或托盘 `设置...` 中选择 **「平台托管 API（使用激活码）」**。
2. 输入 `FACE-...` 格式激活码点击激活，即可同时开通访问权限与托管模型额度。
3. 可在设置面板随时查询剩余额度或更换激活码。

## 语音识别（ASR）本地模型准备

本仓库不包含数百 MB 的 Whisper 模型权重文件。通过源码直接运行时（普通源码运行未携带签名公钥，不会自动从 OSS 下载模型），请提前准备 `faster-whisper` 的 `small` 语音识别模型（CTranslate2 格式）：

1. **方式一：一键脚本下载（推荐，纯 Python 标准库实现，无需额外依赖）**
   - 默认优先从国内镜像 `hf-mirror.com` 下载，失败时自动回退至 HuggingFace 官方源，自动跳过已存在的完整文件：
     ```powershell
     python download_model.py
     # 如需强制走 HuggingFace 官方源：python download_model.py --source huggingface
     # 如需重新覆盖下载：python download_model.py --force
     ```
2. **方式二：手动下载放置**
   - 从 HuggingFace [`Systran/faster-whisper-small`](https://huggingface.co/Systran/faster-whisper-small) 或国内 ModelScope 下载完整目录（包含 `model.bin`、`config.json`、`tokenizer.json`、`vocabulary.txt`），放入 `models\small\`。
3. 确认模型文件放置结构如下：
   ```text
   voice-copilot-assistant\
   ├── main.py
   ├── download_model.py
   └── models\
       └── small\
           ├── config.json
           ├── model.bin
           ├── tokenizer.json
           └── vocabulary.txt
   ```
   - **源码运行目录（推荐）**：`<项目根目录>\models\small\model.bin`
   - **正式安装包目录**：安装版首次启动会按 `release_config.py` / 环境变量 `MODEL_MANIFEST_URL` 从 OSS 自动下载并校验签名，保存至 `%LOCALAPPDATA%\FaceHelper\models\small\model.bin`（并写入 `.model-version` 标记；手动放置源码运行请使用上面的项目内 `models\small\` 目录）。

## 快速开始（源码运行）

### 环境要求

- **操作系统与 Python**：因依赖 `pyaudiowpatch`（Windows WASAPI 系统回环音频采集）及 Win32 特性（`SetWindowDisplayAffinity` 捕获排除、窗口区域裁剪、`RegisterHotKey` 全局快捷键、`AppUserModelID` 等），完整运行需 **Windows 10/11 (Python 3.11+)**（推荐 Python 3.11 x64）。
- **语音识别模型**：已通过 `python download_model.py` 或手动方式准备好 `models\small\` 模型文件。
- **AI 服务**：准备好云端大模型 API Key（如 DeepSeek、OpenAI、通义千问、Kimi、硅基流动），或平台激活码。

### 安装依赖并启动（Windows PowerShell）

```powershell
cd voice-copilot-assistant
python -m venv venv
.\venv\Scripts\Activate.ps1

pip install -r requirements.txt
python download_model.py
python main.py
```

### 运行单元测试

以下核心逻辑测试不依赖 Win32/PyQt6 桌面环境，可在 Windows 或 macOS/Linux 上直接运行（完整发现测试在已安装全部依赖的 Windows 环境运行）：

```bash
python -m unittest tests/test_config.py tests/test_licensing.py tests/test_llm_client.py -v
```

## 常用配置与环境变量

| 变量名 | 用途 | 默认值 / 说明 |
| --- | --- | --- |
| `LICENSE_SERVER_URL` | 平台许可证服务地址（仅平台模式使用） | `https://license.example.com` |
| `UPDATE_MANIFEST_URL` | 应用更新清单 HTTPS 地址 | `https://oss.example.com/face-assistant/latest.json` |
| `MODEL_MANIFEST_URL` | 外置语音模型清单 HTTPS 地址 | `https://oss.example.com/face-assistant/models/small-1.json` |
| `OSS_DESTINATION` | 发布脚本 OSS 目标路径 | `oss://your-bucket/face-assistant` |
| `OSS_PUBLIC_BASE_URL` | 发布脚本公网基址 | `https://oss.example.com/face-assistant` |

## 项目结构

```text
├── main.py                 # 应用入口、启动引导与托盘控制
├── config.py               # 配置管理、版本迁移与双模式访问校验
├── licensing.py            # 平台激活码与额度校验
├── paths.py                # 开发环境与打包路径解析
├── release_config.py       # 更新与模型清单地址配置
├── asr/                    # faster-whisper 本地语音识别封装
├── audio/                  # 麦克风 / WASAPI 回环采集与 VAD 分段
├── core/                   # 音频-ASR-LLM 流水线与会话上下文
├── llm/                    # OpenAI 兼容流式客户端与平台网关封装
├── ui/                     # 设置面板、引导弹窗、背景分析与悬浮窗
├── scripts/                # 构建、Ed25519 签名与发布工具
├── docs/                   # OSS 自动更新与发布文档
└── tests/                  # 单元测试
```

## 相关文档

- [使用说明](使用说明.md)
- [用户使用手册](用户使用手册.md)
- [许可证接入说明](许可证接入说明.md)
- [OSS 自动更新与外置模型发布手册](docs/OSS_AUTO_UPDATE.md)

## 开源协议

本项目基于 [非商业个人使用协议](LICENSE) 开源：**仅限个人自用、学习研究及无偿推荐给朋友自己使用，严禁用于任何个人盈利或商业用途（包括倒卖源码/安装包/激活码、收费代部署或对外收费运营）。**
