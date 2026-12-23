@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 网申填报助手 · 一键安装

echo ============================================
echo    网申填报助手 · 环境安装（只需运行一次）
echo ============================================
echo.

set "PY="
py -3 --version >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  python --version >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo  [未检测到 Python]
  echo.
  echo  请先安装 Python 3.10 或更新版本：
  echo    1^) 已为你打开官网下载页 https://www.python.org/downloads/
  echo    2^) 下载 Windows installer，安装时务必勾选 "Add python.exe to PATH"
  echo    3^) 装完重新双击本文件
  echo.
  start https://www.python.org/downloads/
  pause
  exit /b 1
)

echo  [1/3] 已找到 Python：
%PY% --version
echo.
echo  [2/3] 安装 Playwright（驱动浏览器用的库，只需一次）...
%PY% -m pip install playwright
if errorlevel 1 (
  echo.
  echo  安装失败，可能是网络问题。请重新双击本文件；若仍失败可手动执行：
  echo    %PY% -m pip install playwright -i https://pypi.tuna.tsinghua.edu.cn/simple
  echo.
  pause
  exit /b 1
)

echo.
echo  [3/3] 下载浏览器内核到项目里的「运行时」文件夹（约 150MB，只需一次）...
set "PLAYWRIGHT_BROWSERS_PATH=%~dp0运行时\ms-playwright"
%PY% -m playwright install chromium
if errorlevel 1 (
  echo.
  echo  浏览器内核下载失败，请检查网络后重新双击本文件。
  echo.
  pause
  exit /b 1
)

echo.
echo ============================================
echo  安装完成！以后只需要双击「一键运行.bat」。
echo  首次使用前，请按「新手教程.md」填写你的
echo  config.json 与 resume.json（可照着 .example.json 改）。
echo ============================================
echo.
pause
