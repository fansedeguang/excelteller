@echo off
chcp 65001 >nul
title 表格处理工具启动器

echo ========================================
echo           表格处理工具 v1.0
echo ========================================
echo.

set "APP_DIR=%~dp0"
set "APP_PATH=%APP_DIR%app\app.py"
set "PYTHON_VERSION=3.9.24"
set "PYTHON_URL=https://www.python.org/ftp/python/%PYTHON_VERSION%/python-%PYTHON_VERSION%-amd64.exe"
set "PYTHON_INSTALLER=%TEMP%\python-%PYTHON_VERSION%-installer.exe"
set "PYTHON_INSTALL_PATH=%USERPROFILE%\AppData\Local\Programs\Python\Python39"

echo [信息] 检查Python环境...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] 未找到Python
    echo [信息] 尝试自动下载并安装 Python %PYTHON_VERSION%
    echo.
    
    echo [信息] 正在下载 Python %PYTHON_VERSION%...
    powershell -Command "Invoke-WebRequest -Uri '%PYTHON_URL%' -OutFile '%PYTHON_INSTALLER%'" >nul 2>&1
    
    if exist "%PYTHON_INSTALLER%" (
        echo [信息] 下载完成，开始安装Python...
        echo [信息] 安装过程中请勾选 "Add Python to PATH" 选项
        echo [信息] 正在启动安装程序...
        
        start /wait "" "%PYTHON_INSTALLER%" /quiet InstallAllUsers=0 PrependPath=1 Include_test=0
        
        echo [信息] 清理安装文件...
        del "%PYTHON_INSTALLER%" >nul 2>&1
        
        echo [信息] 更新环境变量...
        setx PATH "%PYTHON_INSTALL_PATH%;%PYTHON_INSTALL_PATH%\Scripts;%PATH%" >nul 2>&1
        
        echo [信息] Python安装完成！请重新启动此工具
        echo [信息] 按任意键关闭窗口，然后重新运行此程序...
        pause >nul
        exit /b 0
    ) else (
        echo [错误] Python下载失败，请手动安装Python 3.7+
        echo 下载地址: https://www.python.org/downloads/
        echo.
        echo [信息] 按任意键退出...
        pause >nul
        exit /b 1
    )
)

echo [信息] 检查Python版本...
python -c "import sys; print('Python版本:', sys.version)" >nul 2>&1
if %errorlevel% neq 0 (
    echo [错误] Python环境异常
    pause
    exit /b 1
)

echo [信息] 检查必要的依赖包...
python -c "import pandas, flask, openpyxl, xlrd, requests" >nul 2>&1
set "DEPS_MISSING=%errorlevel%"

if %DEPS_MISSING% equ 0 (
    echo [信息] 所有依赖包已安装
) else (
    echo [信息] 安装必要的依赖包...
    echo [信息] 这可能需要几分钟，请耐心等待...
    
    pip install pandas flask openpyxl xlrd requests --user
    if %errorlevel% neq 0 (
        echo [警告] 使用--user安装失败，尝试直接安装...
        pip install pandas flask openpyxl xlrd requests
    )
    
    :: 再次检查依赖是否安装成功
    python -c "import pandas, flask, openpyxl, xlrd, requests" >nul 2>&1
    if %errorlevel% equ 0 (
        echo [信息] 依赖包安装成功
    ) else (
        echo [错误] 依赖包安装失败，请手动安装
        echo 请运行: pip install pandas flask openpyxl xlrd requests
        pause
        exit /b 1
    )
)

echo [信息] 启动表格处理工具服务器...
echo [信息] 等待服务器启动...

:: 在新的命令窗口中启动服务器，这样我们可以看到错误信息
start "表格处理工具服务器" cmd /k "cd /d "%APP_DIR%app" && python "%APP_PATH%""

:: 等待服务器启动
echo [信息] 等待服务器启动，大约5秒...
ping -n 6 127.0.0.1 >nul

echo [信息] 打开浏览器...
start "" "http://localhost:5000"

echo.
echo [信息] 如果浏览器显示连接被拒绝，请检查服务器窗口是否正常启动
echo [信息] 按任意键关闭此窗口...
pause >nul