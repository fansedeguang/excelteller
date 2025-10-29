import PyInstaller.__main__
import os
import shutil

def build_exe():
    # 确保dist目录存在
    if not os.path.exists('dist'):
        os.makedirs('dist')
    
    # 构建参数
    args = [
        'app/app.py',
        '--name=表格处理工具',
        '--onefile',
        '--add-data=app/templates;templates',
        '--hidden-import=werkzeug.middleware.dispatcher',
        '--hidden-import=pandas',
        '--hidden-import=openpyxl',
        '--hidden-import=xlrd',
        '--hidden-import=flask',
        '--console',
        '--distpath=dist'
    ]
    
    print("开始构建EXE文件...")
    PyInstaller.__main__.run(args)
    
    # 复制必要的文件到dist目录
    if os.path.exists('dist/表格处理工具.exe'):
        print("EXE构建完成！")
        print("文件位置: dist/表格处理工具.exe")
    else:
        print("构建失败！")

if __name__ == '__main__':
    build_exe()