@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 网申填报助手

set "PY="
if exist "运行时\python\python.exe" set "PY=运行时\python\python.exe"
if not defined PY (
  py -3 --version >nul 2>nul
  if not errorlevel 1 set "PY=py -3"
)
if not defined PY (
  python --version >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo.
  echo  [提示] 没有检测到 Python 3.10 以上版本。
  echo  请先双击「一键安装.bat」完成安装，再来运行本文件。
  echo.
  pause
  exit /b 1
)

if not exist "config.json" (
  if exist "config.example.json" (
    copy /y "config.example.json" "config.json" >nul
    echo  首次运行：已根据示例生成 config.json，正在用记事本打开...
    echo  请把里面的示例信息改成你自己的真实信息，保存后重新双击本文件。
    start notepad "config.json"
    pause
    exit /b 0
  )
)
if not exist "resume.json" (
  if exist "resume.example.json" (
    copy /y "resume.example.json" "resume.json" >nul
    echo  首次运行：已根据示例生成 resume.json，正在用记事本打开...
    echo  请把里面的示例经历改成你自己的真实经历，保存后重新双击本文件。
    start notepad "resume.json"
    pause
    exit /b 0
  )
)

%PY% "核心脚本\main.py"
echo.
pause
