@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python --version >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo 没有检测到 Python，请先双击项目根目录的「一键安装.bat」。
  pause
  exit /b 1
)
cd /d "%~dp0.."
%PY% "辅助工具\诊断页面.py"
echo.
echo 诊断完成：结果已写入 辅助工具\诊断结果.txt
pause
