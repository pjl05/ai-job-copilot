# AlgoAssistant

**桌面端刷题与技术问答效率助手** —— 复制题目或技术问题，按下全局快捷键，快速获取代码实现、技术问答或参考选项，提升日常刷题与学习效率。

> 📘 **详细使用手册文档**：[飞书在线使用手册](https://lcnm792yr1ai.feishu.cn/wiki/HFgcwwQ3winH8hknxilc3xPpn5d)

## 核心特性

- **双模式 AI 接入**：
  - **自定义 OpenAI 兼容模型**：提供 **DeepSeek / OpenAI / 通义千问 / Kimi / 硅基流动** 常用预设及 **`+ 自定义模型`** 表单，支持 **「完整 URL」** 开关、自定义请求地址、模型 ID、可选模型展示名称（最多 64 字）与 API 密钥，开箱兼容任意 OpenAI Chat Completions 接口，**无需激活码即可启动和使用**。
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
2. 点击常用预设快捷填充（`DeepSeek` / `OpenAI` / `通义千问` / `Kimi` / `硅基流动`），或点击 **`+ 自定义模型`** 清空并填写自定义接口：
   - **`* API 格式`**：固定为 `OpenAI Chat Completions 格式`；
   - **`* 自定义请求地址`** 与右侧 **「完整 URL」** 开关：
     - 关闭 **「完整 URL」**（默认）：填入服务商基础地址（如 `https://api.deepseek.com/v1`、`https://api.openai.com/v1`、`https://dashscope.aliyuncs.com/compatible-mode/v1`、`https://api.moonshot.cn/v1`、`https://api.siliconflow.cn/v1`），程序会自动补充 `/v1/chat/completions` 或 `/chat/completions`；
     - 开启 **「完整 URL」**：直接按输入的原始完整地址发起请求（如自建网关、带路径或查询参数的完整端点），不再追加 `/v1` 或 `/chat/completions`；
   - **`* 模型 ID`**：如 `deepseek-chat`、`gpt-4o-mini`、`qwen-plus`、`moonshot-v1-8k`、`deepseek-ai/DeepSeek-V3` 等；
   - **`模型展示名称`（可选）**：最多 64 个字符（带 `0/64` 计数），留空时默认显示模型 ID；
   - **`* API 密钥`**：填入对应服务商的 API 密钥（支持点击显示/隐藏）；如需重新填写，可点击表单右下角 **「重置」** 按钮；
3. 选择算法题默认编程语言（默认 `Java`，支持 `Python` / `C++` / `Go` / `Rust` / `TypeScript` 等预设及自定义输入）；
4. 点击 **「保存并启动」**，窗口隐藏到系统托盘，即可使用快捷键。

### 2. 模式二：官方激活码（免配置即用）

1. 在配置窗口顶部切换到 **「平台激活码」**；
2. 输入管理员或平台提供的 `ALGO-...` 激活码并点击 **「激活」**；
3. 激活成功后点击 **「保存并启动」** 即可直接使用，无需配置个人 API Key。

## 打包与二次开发

### 环境依赖与平台说明

- **目标平台**：主要面向 **Windows 桌面端**，基于 **Tauri 2** 构建（`src-tauri/tauri.conf.json` 中 `bundle.icon` 配置为 `icons/icon.ico`，`targets` 为 `"all"`；如需在其他桌面平台打包，请按 Tauri 2 文档补充对应图标与平台依赖）。
- [Rust](https://www.rust-lang.org/tools/install)（stable 工具链，Edition 2021）
- [Node.js](https://nodejs.org/)（18+）与 [pnpm](https://pnpm.io/)（`package.json` 声明 `pnpm@11.19.0`，前端构建工具依赖 `@tauri-apps/cli ^2.0.0`）
- Windows 下开发与打包需安装 Microsoft Edge WebView2 与 Visual Studio C++ 构建工具（MSVC，参考 [Tauri 2 环境准备](https://v2.tauri.app/start/prerequisites/)）

### 本地开发

```bash
cd algo-hotkey-assistant
pnpm install          # 安装 @tauri-apps/cli 依赖
pnpm dev              # 执行 tauri dev，启动 Tauri 2 开发模式
```

> 修改根目录的 `setup.html` 或 `choice.html` 后，`src-tauri/build.rs` 会在下次构建时自动同步到 `dist/` 目录；提交仓库前也请保持根目录与 `dist/` 下对应 HTML 一致。

### 打包发行版

```bash
cd algo-hotkey-assistant
pnpm build            # 执行 tauri build，构建发行安装包
```

打包产物位于 `src-tauri/target/release/bundle/`（Windows 下默认生成 `nsis/`、`msi/` 安装包）。如需接入自建许可证服务，可在编译时通过 `LICENSE_SERVER_URL` 环境变量注入地址（详见 [LICENSE_SETUP.md](LICENSE_SETUP.md)）。

## 项目结构

```text
algo-hotkey-assistant/
├── src-tauri/
│   ├── src/
│   │   ├── main.rs          # 程序入口
│   │   ├── lib.rs           # Tauri 构建、全局快捷键、托盘与浮层控制
│   │   ├── config.rs        # AppConfig 配置持久化、URL 校验与旧版迁移
│   │   ├── deepseek.rs      # OpenAI 兼容客户端与三类场景 Prompt
│   │   └── license.rs       # 平台激活码兑换与在线校验客户端
│   ├── build.rs             # 构建前同步 HTML 到 dist/ 并注入 LICENSE_SERVER_URL
│   ├── Cargo.toml           # Rust 包名 algo-assistant，Tauri 2 依赖配置
│   ├── tauri.conf.json      # 产品名 AlgoAssistant、frontendDist 与打包配置
│   └── capabilities/
├── dist/                    # Tauri frontendDist 目录（含同步后的 HTML）
├── scripts/                 # 图标生成、校验与 HTML 同步辅助脚本
├── setup.html               # 配置窗口前端页面
├── choice.html              # 选择题答案浮层页面
├── package.json             # pnpm 脚本（dev / build / tauri）与 CLI 依赖
├── pnpm-lock.yaml
├── LICENSE                  # 非商业个人使用协议（仅限自用，禁止盈利）
├── LICENSE_SETUP.md         # 许可证与平台模式接入说明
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
  "custom_full_url": false,
  "custom_display_name": "",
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

本项目基于 [非商业个人使用协议](LICENSE) 开源：**仅限个人自用、学习研究及无偿推荐给朋友自己使用，严禁用于任何个人盈利或商业用途（包括倒卖源码/安装包/激活码或收费打包分发）。** 请仅在合法合规的学习、刷题训练与日常技术开发场景中使用本工具。
