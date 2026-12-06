# AlgoAssistant

**桌面端刷题与技术问答效率助手** —— 复制题目或技术问题，按下全局快捷键，快速获取代码实现、技术问答或参考选项，提升日常刷题与学习效率。

## 核心特性

- **双模式 AI 接入**：
  - **自定义 OpenAI 兼容模型**：自由填写 `Base URL`、`API Key` 与 `Model` 名称，开箱支持 **DeepSeek / OpenAI / 通义千问 / 硅基流动 / 本地 Ollama** 等任意 OpenAI 兼容接口（本地 `localhost` / `127.0.0.1` 服务支持免填 API Key），**无需激活码即可启动和使用**。
  - **官方激活码（免配置即用）**：输入 `ALGO-...` 激活码后自动开通平台代理访问权限，无需申请第三方 API Key。
- **三条独立快捷键通道**：

| 场景通道 | 默认快捷键 | 默认模型（自定义 / 平台） | 交付方式 |
|---|---|---|---|
| 算法与编程题 | `Ctrl + Q` | `custom_model` / `deepseek-flash` | 写入剪贴板（支持分段复制，`Ctrl + E` 取下一段） |
| 通用技术问答 | `Ctrl + W` | `custom_model` / `deepseek-flash` | 写入剪贴板（支持分段复制，`Ctrl + Shift + E` 取下一段） |
| 客观选择题 | `Ctrl + R` | `custom_model` / `deepseek-flash` | 主屏右下角数字浮层提示（`A=1, B=2, C=3, D=4`），外观与位置可自定义 |

> 算法题与通用问答通道支持独立配置“一次复制”或“分段复制”（每段 `10～5000` 字符）。分段仅在本地拆分，不会影响模型生成结果；程序默认静默在系统托盘运行，不弹出系统通知。

## 快速开始

### 1. 模式一：自定义 OpenAI 兼容模型（推荐开源用户）

1. 启动程序后，在配置窗口顶部选择 **「自定义模型」**；
2. 点击常用预设快捷填充（`DeepSeek` / `OpenAI` / `硅基流动` / `Ollama (本地)`）或手动输入：
   - **Base URL**：例如 `https://api.deepseek.com/v1`、`https://api.openai.com/v1`、`https://dashscope.aliyuncs.com/compatible-mode/v1`、`https://api.siliconflow.cn/v1` 或 `http://localhost:11434/v1`（自动兼容省略 `/v1` 或带尾部 `/` 的写法）；
   - **API Key**：填入服务商密钥；使用本地 Ollama 等本机服务时可留空；
   - **Model 名称**：如 `deepseek-chat`、`gpt-4o-mini`、`qwen-plus`、`deepseek-ai/DeepSeek-V3`、`qwen2.5:7b` 等；
3. 选择算法题默认编程语言（默认 `Java`，支持 `Python` / `C++` / `Go` / `Rust` / `TypeScript` 等预设及自定义输入）；
4. 点击 **「保存并启动」**，窗口隐藏到系统托盘，即可使用快捷键。

### 2. 模式二：官方激活码（免配置即用）

1. 在配置窗口顶部切换到 **「平台激活码」**；
2. 输入管理员或平台提供的 `ALGO-...` 激活码并点击 **「激活」**；
3. 激活成功后点击 **「保存并启动」** 即可直接使用，无需配置个人 API Key。

## 打包与二次开发

### 环境依赖

- [Rust](https://www.rust-lang.org/tools/install)（stable 工具链）
- [Node.js](https://nodejs.org/)（18+）与 [pnpm](https://pnpm.io/)
- Windows 下打包安装包需安装 Microsoft Edge WebView2 与 Visual Studio C++ 构建工具（参考 [Tauri 2 环境准备](https://v2.tauri.app/start/prerequisites/)）

### 本地开发

```bash
cd algo-assistant
pnpm install          # 安装 Tauri CLI
pnpm dev              # 启动 Tauri 开发模式（等价于在 src-tauri 下执行 cargo run）
```

> 修改根目录的 `setup.html` 或 `choice.html` 后，`src-tauri/build.rs` 会在下次 `cargo run` / `cargo build` 时自动同步到 `dist/` 目录；提交仓库前也请保持根目录与 `dist/` 下对应 HTML 一致。

### 打包发行版

```bash
cd algo-assistant
pnpm build            # 等价于 pnpm tauri build
```

打包产物位于 `src-tauri/target/release/bundle/`。如需接入自建许可证服务，可在编译时通过 `LICENSE_SERVER_URL` 环境变量注入地址（详见 [LICENSE_SETUP.md](LICENSE_SETUP.md)）。

## 项目结构

```text
algo-assistant/
├── src-tauri/
│   ├── src/
│   │   ├── main.rs          # 程序入口
│   │   ├── lib.rs           # Tauri 构建、全局快捷键、托盘与浮层控制
│   │   ├── config.rs        # AppConfig 配置持久化、URL 校验与旧版迁移
│   │   ├── deepseek.rs      # OpenAI 兼容客户端与三类场景 Prompt
│   │   └── license.rs       # 平台激活码兑换与在线校验客户端
│   ├── build.rs             # 构建前同步 HTML 到 dist/ 并注入 LICENSE_SERVER_URL
│   ├── Cargo.toml
│   ├── tauri.conf.json
│   └── capabilities/
├── dist/                    # Tauri frontendDist 目录（含同步后的 HTML）
├── setup.html               # 配置窗口前端页面
├── choice.html              # 选择题答案浮层页面
├── LICENSE                  # MIT License
└── USER_GUIDE.md            # 详细用户使用手册
```

## 配置文件说明

配置文件路径：
- **Windows**：`%APPDATA%\AlgoAssistant\config.json`
- **macOS**：`~/Library/Application Support/AlgoAssistant/config.json`
- **Linux**：`~/.config/AlgoAssistant/config.json`

配置示例（自定义模型模式）：

```json
{
  "deepseek_api_key": "sk-...",
  "base_url": "https://api.deepseek.com/v1",
  "custom_model": "deepseek-chat",
  "api_mode": "personal",
  "algo": {
    "hotkey": "CommandOrControl+Q",
    "model": "deepseek-flash",
    "prompt_kind": "algo",
    "language": "Java",
    "segmented": true,
    "chunk_size": 500,
    "next_chunk_hotkey": "CommandOrControl+E"
  },
  "qa": {
    "hotkey": "CommandOrControl+W",
    "model": "deepseek-flash",
    "prompt_kind": "qa"
  },
  "choice": {
    "hotkey": "CommandOrControl+R",
    "model": "deepseek-flash",
    "prompt_kind": "choice"
  },
  "choice_display": {
    "font_size": 9,
    "color": "#000000",
    "opacity": 0.58,
    "duration_ms": 2000,
    "offset_x": 0,
    "offset_y": 2
  },
  "qa_segmented": false,
  "qa_chunk_size": 500,
  "qa_next_chunk_hotkey": "CommandOrControl+Shift+E"
}
```

- 可在 `config.json` 中自定义各通道的 `hotkey`、`prompt_kind`、`language` 等参数，重启生效；
- 也支持通过环境变量 `DEEPSEEK_API_KEY` 覆盖个人密钥，或通过 `ALGO_ASSISTANT_CONFIG` 指定配置文件路径。

## 托盘菜单与安全说明

- **左键单击托盘图标**：切换配置窗口显示 / 隐藏
- **托盘右键菜单**：**设置与模型配置** / **关于** / **退出**
- **安全提醒**：请勿将包含个人 `API Key` 或平台 `license_token` / `platform_api_token` 的 `config.json` 上传至公开仓库或分享给他人。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。请仅在合法合规的学习、刷题训练与日常技术开发场景中使用本工具。
