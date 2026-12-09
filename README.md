# 吴老师远程输入

手机秒变电脑的**键盘 + 麦克风**：同一局域网内，手机打字/说话，文字直接进入电脑当前焦点窗口。床上、沙发上躺着的场景神器。

![平台](https://img.shields.io/badge/platform-Android%20%2B%20Windows-blue) ![语音识别](https://img.shields.io/badge/ASR-本地离线-green) ![许可](https://img.shields.io/badge/license-MIT-lightgrey) ![下载](https://img.shields.io/badge/下载-v2.2-blue?logo=github)

## 下载（v2.2 成品，免构建）

- 手机端 APK：[WuInput-Phone-v2.2.apk](https://github.com/sloverwudi/wu-remote-input/releases/download/v2.2/WuInput-Phone-v2.2.apk)
- 电脑端安装包：[WuInput-Setup.zip](https://github.com/sloverwudi/wu-remote-input/releases/download/v2.2/WuInput-Setup.zip)
- 全部版本：[Releases 页面](https://github.com/sloverwudi/wu-remote-input/releases)

## 功能

- **打字输入**：手机输入框打字 → 一键上屏电脑（剪贴板 + Ctrl+V，通吃浏览器/聊天窗/编辑器）
- **语音输入**：按住说话，边说边回显，说完自动上屏；**完全本地离线识别**，不依赖任何云端 API，断网也能用
- **语音指令**：说"换行""回车""删除"直接执行对应按键
- **方向键行**：Home / ← / ↑ / ↓ / → / End，躺着改稿子
- **扫码配对**：电脑端信息窗显示二维码（IP + 配对码），手机扫一下自动连接，换 WiFi / 换办公地点秒重连
- **自动发现**：UDP 广播，同一 WiFi 自动找到电脑
- **托盘常驻**：Windows 托盘图标（绿=手机在线 / 红=离线），看门狗 30 秒自动拉起挂掉的服务

## 组成

| 目录 | 内容 |
| --- | --- |
| `android/` | 手机端 App（Java，无第三方 UI 框架，APK 约 3MB） |
| `pc/` | 电脑端服务（Python + PyInstaller 打包为 exe，含一键安装脚本） |

## 电脑端安装（Windows）

1. 下载 [WuInput-Setup.zip](https://github.com/sloverwudi/wu-remote-input/releases/download/v2.2/WuInput-Setup.zip)（见上方"下载"）或自行打包（见下）
2. 解压后双击 `install.bat`，UAC 弹窗点"是"
3. 自动完成：安装到 `C:\WuInput` → 放行防火墙端口（18555/18556/18557）→ 创建开机自启 → 启动服务与看门狗

> **语音模型**：安装包不含模型。首次使用语音时程序会自动从 hf-mirror.com 下载约 450MB 的开源模型（Paraformer，Apache-2.0），完成后永久离线可用。只打字不语音则无需下载。

## 手机端安装（Android）

- 安装 [WuInput-Phone-v2.2.apk](https://github.com/sloverwudi/wu-remote-input/releases/download/v2.2/WuInput-Phone-v2.2.apk)（见上方"下载"）
- 打开 App → 设置 → **扫码配对** → 扫电脑托盘"连接信息"窗口里的二维码，自动填 IP 和配对码并连接

## 使用姿势

1. 电脑上点一下要输入的窗口（保持焦点）
2. 手机打字点"发送到电脑"，或按住说话，或用方向键修正

## 自行构建

### 手机 APK
```powershell
cd android
# 编辑 build-apk.ps1 顶部三个路径（JDK17 / SDK34 / Gradle8.7）
.\build-apk.ps1
# 输出 app\build\outputs\apk\debug\app-debug.apk
```

### 电脑端 exe + 安装包
```powershell
cd pc
pip install pystray pillow qrcode sherpa-onnx numpy pyinstaller
.\build-exe.ps1
# 输出 WuInput-Setup.zip
```

## 技术细节

- **协议**：HTTP 18555（/ping /send /key，X-Token 鉴权）· TCP 18556（语音 PCM 流）· UDP 18557（发现广播）
- **语音链路**：手机录音 16k PCM → 电脑本地 sherpa-onnx 流式识别（实时回显）→ 判停句经离线 Paraformer-large 整句终判 → 同音字纠错表（`corrections.txt`，改完即时生效）→ 上屏
- **上屏方式**：写入剪贴板 + 模拟 Ctrl+V，随后恢复原剪贴板内容
- **配对码鉴权**：6 位码，存 `pairing.txt`，托盘信息窗可随时更换（旧码立即失效）

## 隐私

所有数据（文字、语音）只在局域网内手机↔电脑之间传输并本地处理，不经过任何第三方服务器。

## 许可

MIT
