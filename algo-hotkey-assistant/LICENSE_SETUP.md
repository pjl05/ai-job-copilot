# 许可证与平台模式接入说明

AlgoAssistant 现已默认开放 **「自定义 OpenAI 兼容模型」** 与 **「官方激活码（平台模式）」** 双模式：

- 选择 **自定义模型** 时，无需连接许可证服务器或输入激活码，桌面端直接向用户配置的 `Base URL`（如 DeepSeek、OpenAI、通义千问、硅基流动或本地 Ollama）发起请求。
- 选择 **平台激活码** 时，桌面端会向编译时注入的许可证服务兑换 `ALGO-...` 激活码，并由服务端代理转发 AI 请求。

## 编译注入许可证服务地址

本项目的产品标识为 `algo-assistant`。如需搭建并接入自己的许可证服务，可在 Rust 编译时通过 `LICENSE_SERVER_URL` 环境变量写入服务端地址：

PowerShell 示例：

```powershell
$env:LICENSE_SERVER_URL = "https://license.your-domain.com"
pnpm build
```

macOS / Linux 示例：

```bash
LICENSE_SERVER_URL="https://license.your-domain.com" pnpm build
```

> [!WARNING]
> 请勿使用默认占位地址 `https://license.example.com` 发布面向平台激活用户的正式安装包。`src-tauri/build.rs` 已声明 `cargo:rerun-if-env-changed=LICENSE_SERVER_URL`，更换环境变量后 Cargo 会自动重编译相关模块。

## 工作机制简述

1. 用户在配置窗口切换到 **「平台激活码」** 并输入 `ALGO-...` 激活码后，客户端调用 `/api/v1/activate` 完成设备绑定，获得 `license_token` 与 `access_token`。
2. 令牌保存在本地 `config.json`（`license_token`、`license_device_id`、`platform_api_token`）中，平台侧真实上游 API Key 仅配置在服务端 `.env`，不会下发到客户端。
3. 仅当当前配置为 `api_mode == "platform"` 时，启动校验与快捷键门禁才会要求许可证有效；当用户切换至 `personal`（自定义模型）模式且模型配置完整时，所有快捷键均可独立运行，不受许可证状态限制。
4. 如需在发行版中重新关闭自定义模型入口，只需将 `src-tauri/src/config.rs` 中的 `PLATFORM_ONLY_MODE` 设为 `true` 并重新编译即可。
