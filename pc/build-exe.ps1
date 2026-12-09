# 打包电脑端 Windows exe + 安装包
# 需求：Python 3.10+，先装依赖：
#   pip install pystray pillow qrcode sherpa-onnx numpy pyinstaller

$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

# 1) 服务主程序（onedir，首次启动快；--noconsole 不弹黑色命令行窗口）
python -m PyInstaller --noconfirm --name WuInputServer --onedir --noconsole `
    --hidden-import tkinter --hidden-import pystray --hidden-import sherpa_onnx `
    wu_input_server.py

# 2) 看门狗（onefile，同样无窗口）
python -m PyInstaller --noconfirm --name WuInputWatchdog --onefile --noconsole WuInputWatchdog.py

# 3) 组装 WuInput-Setup 安装包目录（模型不打包，新电脑首次启动语音时自动下载）
$pkg = "WuInput-Setup"
if (Test-Path $pkg) { Remove-Item $pkg -Recurse -Force }
New-Item -ItemType Directory "$pkg\app" | Out-Null
Copy-Item "dist\WuInputServer"     "$pkg\app\WuInputServer" -Recurse
Copy-Item "dist\WuInputWatchdog.exe" "$pkg\app\"
Copy-Item "corrections.txt"        "$pkg\app\"
Copy-Item "installer\install.bat"  "$pkg\"
Copy-Item "installer\README.txt"   "$pkg\"
Compress-Archive -Path "$pkg\*" -DestinationPath "WuInput-Setup.zip" -Force
Write-Host "安装包：$(Resolve-Path 'WuInput-Setup.zip')"
