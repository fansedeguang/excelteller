import os
import zipfile
import requests
import sys
import shutil

def download_python_embed():
    """下载 Python 嵌入版"""
    python_version = "3.9.13"
    python_url = f"https://www.python.org/ftp/python/{python_version}/python-{python_version}-embed-amd64.zip"
    
    print("下载 Python 嵌入版...")
    response = requests.get(python_url, stream=True)
    
    with open("python-embed.zip", "wb") as f:
        for chunk in response.iter_content(chunk_size=8192):
            f.write(chunk)
    
    print("解压 Python 嵌入版...")
    with zipfile.ZipFile("python-embed.zip", 'r') as zip_ref:
        zip_ref.extractall("python")
    
    os.remove("python-embed.zip")
    
    # 修改 python._pth 文件以包含 site-packages
    pth_file = os.path.join("python", "python39._pth")
    if os.path.exists(pth_file):
        with open(pth_file, "a") as f:
            f.write("\nimport site\n")
    
    print("Python 嵌入版准备完成")

def install_dependencies():
    """安装必要的依赖包"""
    print("安装依赖包...")
    
    # 使用 pip 安装依赖
    os.system(f'"{sys.executable}" -m pip install flask pandas openpyxl xlrd requests')
    
    # 复制 site-packages 到嵌入版 Python
    import site
    site_packages = site.getsitepackages()[0]
    target_packages = os.path.join("python", "Lib", "site-packages")
    
    if not os.path.exists(target_packages):
        os.makedirs(target_packages)
    
    # 复制必要的包
    packages_to_copy = ['flask', 'werkzeug', 'jinja2', 'itsdangerous', 'click', 'pandas', 'numpy', 'openpyxl', 'xlrd', 'requests']
    
    for package in packages_to_copy:
        src = os.path.join(site_packages, package)
        if os.path.exists(src):
            dst = os.path.join(target_packages, package)
            if os.path.exists(dst):
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
    
    print("依赖包安装完成")

if __name__ == "__main__":
    if not os.path.exists("python"):
        download_python_embed()
    install_dependencies()