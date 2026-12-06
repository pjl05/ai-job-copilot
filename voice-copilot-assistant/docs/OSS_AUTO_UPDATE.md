# face-assistant OSS 自动更新与外置模型发布手册

本项目从 `1.0.0` 开始采用：

```text
PyInstaller onedir
+ Inno Setup 安装器
+ SemVer
+ 阿里云 OSS 静态清单
+ Ed25519 签名校验
+ 外置 Whisper 模型
```

正式应用检查：

```text
https://oss.example.com/face-assistant/latest.json
```

首次启动检查模型：

```text
https://oss.example.com/face-assistant/models/small-1.json
```

## 1. 发布目录

```text
oss://your-bucket/face-assistant/
├── latest.json
├── models/
│   ├── latest.json
│   ├── small-1.json
│   └── small-1/
│       ├── small-1.zip
│       └── small-1.zip.sig
├── 1.0.0/
│   ├── FaceAssistant_1.0.0_x64-setup.exe
│   └── FaceAssistant_1.0.0_x64-setup.exe.sig
└── 1.0.1/
    └── ...
```

Bucket 只允许公共读，绝对不能公共写。`latest.json` 和
`models/latest.json` 建议设置 `Cache-Control: no-cache` 或 0～60 秒缓存；带
版本号的安装包和模型 ZIP 可以长期缓存。

## 2. Windows 构建机一次性准备

安装以下软件：

1. Python 3.11 x64，并启用 `py.exe`。
2. Inno Setup 6，确保存在 `ISCC.exe`。
3. 阿里云 `ossutil`，然后运行 `ossutil config` 配置只有该发布目录写权限的 RAM 凭据。
4. 把完整 faster-whisper small 模型放在项目的 `models\small`，并确认存在 `models\small\model.bin`。

不要把阿里云 AccessKey、签名私钥或私钥密码写进仓库。

> 发布阻塞项：当前 `licensing.py` 中的 `DEFAULT_SERVER_URL` 仍是
> `https://license.example.com`。正式构建前必须替换成真实的 HTTPS 许可证
> 服务地址，否则新用户无法激活。构建脚本会对此显示警告，但不会擅自替你
> 填写未知的生产地址。

## 3. 一次性生成 face-assistant 更新密钥

在 PowerShell 中进入项目目录：

```powershell
cd .\face-helper
```

设置一个足够长且永久保存的私钥密码：

```powershell
$env:FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD="你的强密码"
```

生成独立密钥：

```powershell
.\generate-update-keys.ps1
```

默认输出：

```text
.\secrets\face-assistant-update-private.pem
.\secrets\face-assistant-update-public.pem
```

- 私钥只放在可信构建机和离线备份中。
- 公钥用于正式构建，可以公开。
- 私钥、密码任意一个丢失，已安装客户端都无法验证以后签发的新版本。
- 不要与 AlgoAssistant 共用密钥。

## 4. 首次发布模型

模型和普通程序版本独立。第一次建议使用：

```text
small-1
```

先只生成文件、不上传：

```powershell
$env:FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD="你的强密码"

.\publish-model.ps1 `
  -PrivateKey ".\secrets\face-assistant-update-private.pem" `
  -ModelVersion "small-1" `
  -DryRun
```

检查：

```text
dist\model-release\small-1.zip
dist\model-release\small-1.zip.sig
dist\model-release\model-small-1.json
```

确认 ZIP 内部直接包含 `model.bin`、`tokenizer.json` 等模型文件，而不是包含整个项目目录。

确认无误后正式上传：

```powershell
.\publish-model.ps1 `
  -PrivateKey ".\secrets\face-assistant-update-private.pem" `
  -ModelVersion "small-1"
```

脚本会先上传 ZIP 和 `.sig`，最后上传 `models/latest.json`。
同时会永久保留 `models/small-1.json`；客户端实际读取这个版本化清单，保证
以后发布 `small-2` 时，旧安装包仍然可以下载自己要求的 `small-1`。

用浏览器确认下面两个地址可以匿名访问：

```text
https://oss.example.com/face-assistant/models/small-1.json
https://oss.example.com/face-assistant/models/small-1/small-1.zip
```

普通程序更新不需要再次执行此步骤。只有更换 Whisper 模型文件时，才把模型版本提升为 `small-2` 并重新发布。随后构建依赖新模型的应用时，给 `build-update.ps1` 增加 `-ModelVersion "small-2"`；客户端发现本地模型版本不匹配后才会下载新模型。

## 5. 设置应用版本号

应用版本的唯一来源是：

```text
version.py
```

例如：

```python
APP_VERSION = "1.0.0"
```

规则：

- 修复 Bug：`1.0.0 → 1.0.1`
- 新增功能：`1.0.0 → 1.1.0`
- 不兼容升级：`1.0.0 → 2.0.0`

`config.py` 中的 `config_version` 是配置文件迁移版本，不是应用版本，发布时不要修改它来代替 `APP_VERSION`。

## 6. 构建正式安装包

确保私钥密码仍在当前 PowerShell 会话中：

```powershell
$env:FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD="你的强密码"
```

运行：

```powershell
.\build-update.ps1 `
  -PublicKey ".\secrets\face-assistant-update-public.pem" `
  -PrivateKey ".\secrets\face-assistant-update-private.pem"
```

脚本会依次：

1. 检查密钥和私钥密码。
2. 安装项目构建依赖。
3. 把 OSS 清单地址和公钥临时嵌入应用。
4. 从 `version.py` 生成 Windows EXE 版本资源。
5. 使用 PyInstaller 生成不含模型的 `dist\face-assistant`。
6. 使用 Inno Setup 压缩为当前用户安装包。
7. 使用 Ed25519 私钥签名安装包。
8. 删除临时生成的公钥配置源码。

输出：

```text
dist\installer\FaceAssistant_1.0.0_x64-setup.exe
dist\installer\FaceAssistant_1.0.0_x64-setup.exe.sig
```

不要把 `dist\face-assistant` 直接发送给用户。用户收到的是 `dist\installer` 中的安装程序。

## 7. 发布前测试

发布前至少在一台没有开发环境的 Windows 10/11 x64 电脑上测试：

1. 双击安装器是否能安装到 `%LOCALAPPDATA%\Programs\FaceAssistant`。
2. 是否不要求管理员权限。
3. 首次激活是否正常。
4. 是否弹出模型下载提示。
5. 模型下载是否显示进度。
6. 下载完成后 `%LOCALAPPDATA%\FaceHelper\models\small\model.bin` 是否存在。
7. 麦克风、系统声音、托盘、快捷键和覆盖层是否正常。
8. `_internal` 中是否不再包含 `models\small`。
9. 退出再启动时是否不会重复下载模型。
10. 托盘“检查更新...”是否能正常访问 OSS；首版尚未发布清单时提示 404 属于预期。

## 8. 生成并检查应用清单

先执行 dry-run：

```powershell
.\publish-update.ps1 `
  -Notes "首次支持自动更新和外置语音模型" `
  -DryRun
```

检查生成文件：

```text
dist\update\latest.json
```

确认：

- `version` 与 `version.py` 一致；
- URL 使用 HTTPS；
- URL 中版本目录和文件名正确；
- `signature` 非空；
- `sha256` 为 64 位十六进制字符串；
- `size` 与安装包大小一致；
- 更新说明没有敏感信息。

## 9. 正式发布应用

安装包完成测试以后运行：

```powershell
.\publish-update.ps1 `
  -Notes "首次支持自动更新和外置语音模型"
```

脚本发布顺序固定为：

1. 上传安装包。
2. 上传安装包 `.sig`。
3. 最后覆盖根目录 `latest.json`。

最后打开：

```text
https://oss.example.com/face-assistant/latest.json
```

并把其中安装包 URL 复制到浏览器，确认可以直接下载。

## 10. 第一个自动更新版本

现有用户使用的是 ZIP/文件夹版本，旧程序没有更新代码，因此无法自动发现新安装版。

首次迁移必须：

1. 把 `FaceAssistant_1.0.0_x64-setup.exe` 手动发给现有用户。
2. 让用户安装并从桌面或开始菜单启动。
3. 让用户完成一次模型下载。
4. 确认新版正常后删除原来的解压目录，避免以后误启动旧 EXE。

从这个安装版开始，后续才可以自动更新。

## 11. 以后每次发布程序

固定步骤：

1. 修改代码。
2. 运行测试。
3. 修改 `version.py`，必须提升版本号。
4. 设置私钥密码环境变量。
5. 运行 `build-update.ps1`。
6. 在测试电脑安装并验证新安装包。
7. 运行 `publish-update.ps1 -DryRun` 检查清单。
8. 运行 `publish-update.ps1` 正式上传。
9. 检查 OSS 公网 URL。
10. 用已安装的旧版本点击“检查更新...”，完成一次真实升级测试。

示例：

```powershell
# 1. 把 version.py 从 1.0.0 修改为 1.0.1

$env:FACE_ASSISTANT_SIGNING_PRIVATE_KEY_PASSWORD="你的强密码"

.\build-update.ps1 `
  -PublicKey ".\secrets\face-assistant-update-public.pem" `
  -PrivateKey ".\secrets\face-assistant-update-private.pem"

.\publish-update.ps1 `
  -Notes "修复音频设备切换问题"
```

## 12. 客户端行为

正式安装版启动后：

1. 初始化托盘和业务功能。
2. 等待约 3 秒。
3. 后台请求 `latest.json`。
4. 没有新版时保持静默。
5. 启动检查遇到断网或 OSS 故障时保持静默，不影响主要功能。
6. 发现更高 SemVer 时显示版本号和更新说明。
7. 用户确认后下载到 `%LOCALAPPDATA%\FaceHelper\updates`。
8. 校验文件大小、SHA-256 和 Ed25519 签名。
9. 验证通过后启动安装器并退出旧程序。
10. 安装器清理旧 `_internal`、写入新版并重新启动。

手动“检查更新...”会明确显示已是最新版或失败原因。

## 13. 数据目录

不会被程序更新覆盖的数据都位于：

```text
%LOCALAPPDATA%\FaceHelper\
├── config.json
├── logs\app.log
├── models\small\...
└── updates\...
```

卸载应用默认不会删除这里。需要彻底清理时必须先确认激活令牌和模型不再需要，然后由用户手动删除。

## 14. 必须长期牢记

1. 每次程序发布必须提升 `version.py`。
2. 永远使用同一套 face-assistant 私钥；不要重新生成替换。
3. 私钥只放在可信构建电脑和离线备份中。
4. 模型先于首个安装包发布，否则新用户无法完成首次启动。
5. 安装包测试通过后再发布 `latest.json`。
6. OSS 只能公共读，绝不能公共写。
7. Ed25519 更新签名不能替代 Windows Authenticode 代码签名；正式商用建议同时购买和配置代码签名证书。
