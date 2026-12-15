@echo off
chcp 65001 >nul
setlocal EnableExtensions
cd /d "%~dp0.."

where python >nul 2>nul
if errorlevel 1 (
    echo [x] 未找到 python，请先安装 Python 3.10+ 并勾选 Add to PATH。
    pause
    exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "if (([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { exit 0 } else { exit 1 }"
if errorlevel 1 (
    echo [*] 绑定 53/80/443 需要管理员权限，正在请求提权...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

echo [*] 检查/初始化配置、证书与页面（证书临近到期会自动续签）...
python tools\setup.py
if errorlevel 1 goto :setup_failed

echo [*] 启动本地 DNS / HTTP / HTTPS 服务...
python lan\webview_lan.py
set "EXITCODE=%ERRORLEVEL%"
if not "%EXITCODE%"=="0" (
    echo.
    echo [x] 服务已退出，退出码 %EXITCODE%。常见原因：53/80/443 被占用，或未以管理员身份运行。
)
pause
exit /b %EXITCODE%

:setup_failed
echo.
echo [x] 初始化失败，请按上面的提示修复后重新运行。
pause
exit /b 1
