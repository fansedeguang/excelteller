@echo off
chcp 65001 >nul
title 表格处理工具启动器

echo ========================================
echo           表格处理工具 v1.0
echo ========================================
echo.

set "APP_DIR=%~dp0"
set "APP_PATH=%APP_DIR%app\app.py"

echo [信息] 检查Python环境...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到Python，请先安装Python 3.7+
    echo 下载地址: https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [信息] 检查必要的依赖包...
python -c "import pandas, flask, openpyxl, xlrd, requests" >nul 2>&1
if %errorlevel% neq 0 (
    echo [信息] 安装必要的依赖包...
    echo [信息] 这可能需要几分钟，请耐心等待...
    pip install pandas flask openpyxl xlrd requests --user
    
    if %errorlevel% neq 0 (
        echo [警告] 依赖安装失败，尝试使用管理员权限安装...
        pip install pandas flask openpyxl xlrd requests
    )
) else (
    echo [信息] 所有依赖包已安装
)

echo [信息] 启动表格处理工具服务器...
echo [信息] 等待服务器启动...

:: 在新的命令窗口中启动服务器，这样我们可以看到错误信息
start "表格处理工具服务器" cmd /k "cd /d "%APP_DIR%app" && python "%APP_PATH%""

:: 等待服务器启动
echo [信息] 等待服务器启动（5秒）...
ping -n 6 127.0.0.1 >nul

echo [信息] 打开浏览器...
start "" "http://localhost:5000"

echo.
echo [信息] 如果浏览器显示连接被拒绝，请检查服务器窗口是否正常启动
echo [信息] 按任意键关闭此窗口...
pause >nul