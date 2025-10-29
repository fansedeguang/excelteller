import os
import uuid
import pandas as pd
from flask import Flask, render_template, request, jsonify, send_file, session, Response
from werkzeug.utils import secure_filename
import sqlite3
import json
from datetime import datetime
import tempfile
import shutil
import requests
from difflib import SequenceMatcher
from functools import wraps

app = Flask(__name__)
app.secret_key = 'your-secret-key-here'

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
app.config['UPLOAD_FOLDER'] = os.path.join(BASE_DIR, 'uploads')
DB_PATH = os.path.join(BASE_DIR, 'files.db')

os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024

ALLOWED_EXTENSIONS = {'csv', 'xls', 'xlsx', 'xlsm'}

# LLM API 配置（可选）
LLM_API_URL = os.environ.get('LLM_API_URL', '')  # 例如: "http://localhost:8000/v1/chat/completions"
LLM_API_KEY = os.environ.get('LLM_API_KEY', '')
ENABLE_LLM = bool(LLM_API_URL)  # 如果设置了API URL则启用LLM

# 认证配置
USERNAME = 'admin'
PASSWORD = '123456'
AUTH_ENABLED = True

def check_auth(username, password):
    """检查用户名和密码是否匹配"""
    return username == USERNAME and password == PASSWORD

def authenticate():
    """发送认证请求"""
    return Response(
        '需要登录才能访问此页面\n'
        '您必须输入正确的用户名和密码',
        401,
        {'WWW-Authenticate': 'Basic realm="表格处理工具"'}
    )

def requires_auth(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if not AUTH_ENABLED:
            return f(*args, **kwargs)
        auth = request.authorization
        if not auth or not check_auth(auth.username, auth.password):
            return authenticate()
        return f(*args, **kwargs)
    return decorated

def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS processed_files
        (id TEXT PRIMARY KEY,
         filename TEXT,
         original_names TEXT,
         operation TEXT,
         created_at TIMESTAMP,
         session_id TEXT,
         file_path TEXT,
         batch_id TEXT,
         user_id TEXT,
         file_extension TEXT,
         display_name TEXT)
    ''')
    
    # 数据库迁移
    columns_to_add = [
        ('batch_id', 'TEXT'),
        ('user_id', 'TEXT'),
        ('file_extension', 'TEXT'),
        ('display_name', 'TEXT')
    ]
    
    for column_name, column_type in columns_to_add:
        try:
            c.execute(f"ALTER TABLE processed_files ADD COLUMN {column_name} {column_type}")
            print(f"数据库迁移：成功添加 {column_name} 列")
        except sqlite3.OperationalError as e:
            if "duplicate column name" not in str(e):
                print(f"数据库迁移时出错: {e}")
    
    conn.commit()
    conn.close()

def allowed_file(filename):
    return '.' in filename and \
           filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def read_table_file(file_path, file_type):
    """读取表格文件，处理编码问题"""
    try:
        if file_type == 'csv':
            # 尝试多种编码
            encodings = ['utf-8', 'gbk', 'gb2312', 'latin1']
            for encoding in encodings:
                try:
                    return pd.read_csv(file_path, encoding=encoding)
                except UnicodeDecodeError:
                    continue
            # 如果所有编码都失败，使用默认编码并忽略错误
            return pd.read_csv(file_path, encoding='utf-8', errors='ignore')
        elif file_type in ['xls', 'xlsx', 'xlsm']:
            return pd.read_excel(file_path)
        else:
            raise ValueError(f"不支持的文件格式: {file_type}")
    except Exception as e:
        print(f"读取文件时出错 {file_path}: {e}")
        raise

def similar(a, b):
    """计算两个字符串的相似度"""
    return SequenceMatcher(None, str(a), str(b)).ratio()

def find_similar_columns(columns_list):
    """找到多个列名列表中的相似列"""
    if len(columns_list) < 2:
        return None
    
    # 将所有列名合并并去重
    all_columns = []
    for cols in columns_list:
        all_columns.extend(cols)
    
    # 计算列名之间的相似度
    similar_groups = {}
    for col in all_columns:
        found_group = False
        for group in similar_groups:
            # 如果与组内任一列名相似度超过0.6，则加入该组
            if any(similar(col, group_col) > 0.6 for group_col in similar_groups[group]):
                similar_groups[group].append(col)
                found_group = True
                break
        if not found_group:
            similar_groups[col] = [col]
    
    # 返回包含多个列名的组（可能为合并键）
    for group_name, columns in similar_groups.items():
        if len(columns) >= len(columns_list):  # 至少在每个文件中都有一个相似列
            return columns
    return None

def ask_llm_for_merge_key(columns_list, filenames):
    """使用LLM API智能判断合并键"""
    if not ENABLE_LLM:
        return None
    
    try:
        # 构建提示词
        prompt = f"""请分析以下多个表格的列名，找出最适合作为合并键的列名。表格信息：
        
        {chr(10).join([f'表格{i+1} ({filenames[i]}): {", ".join(columns)}' for i, columns in enumerate(columns_list)])}
        
        请考虑列名的语义相似性，返回最可能作为合并键的列名（只返回列名本身，不要解释）。如果找不到合适的合并键，返回"无法确定"。
        
        建议的合并键："""
        
        payload = {
            "model": "gpt-3.5-turbo",  # 根据实际情况调整
            "messages": [
                {"role": "system", "content": "你是一个数据分析专家，擅长识别表格数据中的关键列。"},
                {"role": "user", "content": prompt}
            ],
            "max_tokens": 50,
            "temperature": 0.1
        }
        
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {LLM_API_KEY}"
        }
        
        response = requests.post(LLM_API_URL, json=payload, headers=headers, timeout=30)
        response.raise_for_status()
        
        result = response.json()
        merge_key = result['choices'][0]['message']['content'].strip()
        
        # 清理响应
        if merge_key and merge_key != "无法确定":
            # 移除可能的引号
            merge_key = merge_key.strip('"\'')
            return merge_key
        
    except Exception as e:
        print(f"LLM API调用失败: {e}")
    
    return None

def smart_merge_dataframes(dataframes, original_filenames, user_merge_key=None):
    """智能合并数据框，处理中文列名和列名差异"""
    if len(dataframes) < 2:
        return dataframes[0] if dataframes else pd.DataFrame()
    
    # 收集所有列名
    all_columns = [df.columns.tolist() for df in dataframes]
    
    # 确定合并键
    merge_key = user_merge_key
    
    # 如果用户没有提供合并键，尝试智能寻找
    if not merge_key:
        # 首先尝试LLM
        if ENABLE_LLM:
            merge_key = ask_llm_for_merge_key(all_columns, original_filenames)
            print(f"LLM推荐的合并键: {merge_key}")
        
        # 如果LLM没有找到或未启用，使用相似度算法
        if not merge_key:
            similar_columns = find_similar_columns(all_columns)
            if similar_columns:
                # 选择第一个相似列作为合并键
                merge_key = similar_columns[0]
                print(f"相似度算法找到的合并键: {merge_key}")
    
    # 如果找到了合并键，进行合并
    if merge_key:
        merged_df = dataframes[0]
        
        for i, df in enumerate(dataframes[1:], 1):
            # 在当前数据框中查找相似的列名
            current_columns = df.columns.tolist()
            found_key = None
            
            # 精确匹配
            if merge_key in current_columns:
                found_key = merge_key
            else:
                # 相似度匹配
                for col in current_columns:
                    if similar(col, merge_key) > 0.6:
                        found_key = col
                        print(f"使用相似列名进行合并: {merge_key} -> {col}")
                        break
            
            if found_key:
                # 执行合并
                if merge_key in merged_df.columns and found_key in df.columns:
                    try:
                        merged_df = pd.merge(merged_df, df, left_on=merge_key, right_on=found_key, how='outer')
                        print(f"成功合并表格 {i+1}")
                    except Exception as e:
                        print(f"合并表格 {i+1} 时出错: {e}")
                        # 合并失败时改为拼接
                        merged_df = pd.concat([merged_df, df], ignore_index=True)
                else:
                    # 如果列不存在，改为拼接
                    merged_df = pd.concat([merged_df, df], ignore_index=True)
            else:
                # 找不到相似列，改为拼接
                print(f"在表格 {i+1} 中找不到合并键 '{merge_key}' 的相似列，改为垂直拼接")
                merged_df = pd.concat([merged_df, df], ignore_index=True)
        
        return merged_df
    else:
        # 找不到合适的合并键，使用垂直拼接
        print("未找到合适的合并键，使用垂直拼接")
        return pd.concat(dataframes, ignore_index=True)

def save_processed_file(df, session_id, original_filenames, operation, batch_id=None, user_id=None, display_name=None):
    file_id = str(uuid.uuid4())
    
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
    
    # 使用原始文件名和UUID组合，避免文件名冲突
    if display_name:
        # 保留原始文件扩展名
        original_ext = os.path.splitext(display_name)[1]
        filename = f"{file_id}_{secure_filename(display_name)}"
        file_extension = original_ext.lstrip('.')
    else:
        original_name = original_filenames[0] if original_filenames else 'file'
        original_ext = os.path.splitext(original_name)[1]
        filename = f"{file_id}_{secure_filename(original_name)}"
        file_extension = original_ext.lstrip('.')
    
    file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
    file_path = os.path.abspath(file_path)
    df.to_csv(file_path, index=False, encoding='utf-8-sig')  # 使用支持中文的编码
    
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''
        INSERT INTO processed_files 
        (id, filename, original_names, operation, created_at, session_id, file_path, batch_id, user_id, file_extension, display_name)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (file_id, filename, json.dumps(original_filenames), operation, 
          datetime.now(), session_id, file_path, batch_id, user_id, file_extension, display_name))
    conn.commit()
    conn.close()
    
    return file_id

def get_or_create_user_id():
    """获取或创建用户ID"""
    # 首先尝试从请求参数获取
    user_id = request.args.get('user_id') or request.headers.get('X-User-ID')
    
    if user_id:
        session['user_id'] = user_id
        return user_id
    
    # 如果session中有，使用session中的
    if 'user_id' in session:
        return session['user_id']
    
    # 创建新的用户ID
    new_user_id = str(uuid.uuid4())
    session['user_id'] = new_user_id
    return new_user_id

@app.route('/')
@requires_auth
def index():
    return render_template('index.html', enable_llm=ENABLE_LLM)

@app.route('/upload', methods=['POST'])
@requires_auth
def upload_files():
    if 'files[]' not in request.files:
        return jsonify({'error': '没有选择文件'}), 400

    files = request.files.getlist('files[]')
    operation = request.form.get('operation', 'merge')
    merge_key = request.form.get('merge_key', '')
    use_smart_merge = request.form.get('use_smart_merge', 'false') == 'true'

    if len(files) == 0:
        return jsonify({'error': '没有选择文件'}), 400

    # 获取用户ID
    user_id = request.form.get('user_id') or get_or_create_user_id()
    
    if 'session_id' not in session:
        session['session_id'] = str(uuid.uuid4())

    try:
        dataframes = []
        original_filenames = []
        per_file_infos = []
        errors = []

        for file in files:
            if not file or file.filename is None or file.filename.strip() == '':
                continue

            filename = secure_filename(file.filename)
            if filename == '':
                continue

            ext = os.path.splitext(filename)[1].lstrip('.').lower()
            if ext == '' or ext not in ALLOWED_EXTENSIONS:
                errors.append({'file': filename, 'error': '不支持的或缺失的文件扩展名'})
                continue

            try:
                temp_path = os.path.join(tempfile.gettempdir(), f"temp_{uuid.uuid4()}.{ext}")
                file.save(temp_path)
                df = read_table_file(temp_path, ext)
                if df is None or not isinstance(df, pd.DataFrame) or df.empty:
                    errors.append({'file': filename, 'error': '读取后不是有效的DataFrame或文件为空'})
                    try:
                        os.unlink(temp_path)
                    except Exception:
                        pass
                    continue

                # 清理列名：去除空格和特殊字符
                df.columns = df.columns.astype(str).str.strip()
                dataframes.append(df)
                original_filenames.append(filename)

                try:
                    os.unlink(temp_path)
                except Exception:
                    pass

            except Exception as e:
                errors.append({'file': filename, 'error': f'读取文件失败: {str(e)}'})
                try:
                    if 'temp_path' in locals() and os.path.exists(temp_path):
                        os.unlink(temp_path)
                except Exception:
                    pass
                continue

        if len(dataframes) == 0:
            return jsonify({'error': '没有有效的表格文件', 'details': errors}), 400

        # 多表格上传模式
        if operation == 'multi_upload':
            batch_id = str(uuid.uuid4())
            for df, orig_name in zip(dataframes, original_filenames):
                file_id = save_processed_file(df, session['session_id'], [orig_name], 
                                            'multi_upload', batch_id, user_id, display_name=orig_name)
                info = {
                    'file_id': file_id,
                    'batch_id': batch_id,
                    'rows': len(df),
                    'columns': len(df.columns),
                    'column_names': list(df.columns),
                    'operation': 'multi_upload',
                    'original_names': [orig_name],
                    'display_name': orig_name
                }
                per_file_infos.append(info)
            return jsonify({'files': per_file_infos, 'batch_id': batch_id, 'errors': errors, 'user_id': user_id})

        # separate 模式
        if operation == 'separate':
            for df, orig_name in zip(dataframes, original_filenames):
                file_id = save_processed_file(df, session['session_id'], [orig_name], 
                                            'separate', None, user_id, display_name=orig_name)
                info = {
                    'file_id': file_id,
                    'rows': len(df),
                    'columns': len(df.columns),
                    'column_names': list(df.columns),
                    'operation': 'separate',
                    'original_names': [orig_name],
                    'display_name': orig_name
                }
                per_file_infos.append(info)
            return jsonify({'files': per_file_infos, 'errors': errors, 'user_id': user_id})

        # merge/concat/默认逻辑
        if operation == 'merge' and len(dataframes) > 1:
            if use_smart_merge or not merge_key:
                # 使用智能合并
                result_df = smart_merge_dataframes(dataframes, original_filenames, merge_key)
            else:
                # 传统合并方式
                if merge_key:
                    # 检查所有数据框是否都有该列（支持中文列名）
                    missing_columns = []
                    for i, df in enumerate(dataframes):
                        if merge_key not in df.columns:
                            missing_columns.append(f"文件 {i+1} ({original_filenames[i]})")
                    
                    if missing_columns:
                        return jsonify({'error': f'列 "{merge_key}" 在以下文件中不存在: {", ".join(missing_columns)}'}), 400
                    
                    merged_df = dataframes[0]
                    for df in dataframes[1:]:
                        merged_df = pd.merge(merged_df, df, on=merge_key, how='outer')
                    result_df = merged_df
                else:
                    result_df = pd.concat(dataframes, ignore_index=True)
        elif operation == 'concat':
            result_df = pd.concat(dataframes, ignore_index=True)
        else:
            result_df = dataframes[0]

        display_name = original_filenames[0] if original_filenames else None
        file_id = save_processed_file(result_df, session['session_id'], original_filenames, 
                                    operation, None, user_id, display_name=display_name)
        file_info = {
            'file_id': file_id,
            'rows': len(result_df),
            'columns': len(result_df.columns),
            'column_names': list(result_df.columns),
            'operation': operation,
            'original_names': original_filenames,
            'display_name': display_name
        }

        return jsonify({'files': [file_info], 'errors': errors, 'user_id': user_id})

    except Exception as e:
        return jsonify({'error': f'处理文件时出错: {str(e)}'}), 500

@app.route('/query', methods=['POST'])
@requires_auth
def query_data():
    data = request.json
    file_id = data.get('file_id')
    batch_id = data.get('batch_id')
    query = data.get('query', '')
    
    if not file_id and not batch_id:
        return jsonify({'error': '缺少文件ID或批次ID'}), 400
    
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        
        if batch_id:
            c.execute('SELECT file_path, original_names, display_name FROM processed_files WHERE batch_id = ?', (batch_id,))
            results = c.fetchall()
            if not results:
                return jsonify({'error': '批次不存在'}), 404
            
            all_dfs = []
            table_info = []
            for result in results:
                file_path, original_names, display_name = result
                file_path = os.path.abspath(file_path)
                if os.path.exists(file_path):
                    df = pd.read_csv(file_path)
                    all_dfs.append(df)
                    table_info.append({
                        'name': display_name or (json.loads(original_names)[0] if original_names else '未知文件'),
                        'rows': len(df),
                        'columns': len(df.columns),
                        'column_names': list(df.columns)
                    })
            
            if not all_dfs:
                return jsonify({'error': '批次中没有有效文件'}), 404
            
            response = process_multi_table_query(all_dfs, table_info, query)
            
        else:
            c.execute('SELECT file_path, display_name FROM processed_files WHERE id = ?', (file_id,))
            result = c.fetchone()
            if not result:
                return jsonify({'error': '文件不存在'}), 404
            
            file_path, display_name = result
            file_path = os.path.abspath(file_path)

            if not os.path.exists(file_path):
                return jsonify({'error': f'文件未找到: {file_path}'}), 404
            
            df = pd.read_csv(file_path)
            response = process_query(df, query, display_name)
        
        conn.close()
        return jsonify({
            'response': response,
            'query': query
        })
    
    except Exception as e:
        return jsonify({'error': f'查询时出错: {str(e)}'}), 500

def process_query(df, query, display_name=None):
    query_lower = query.lower()
    file_name = display_name or "表格"
    
    if '行数' in query or '多少行' in query:
        return f"{file_name} 共有 {len(df)} 行数据。"
    
    elif '列数' in query or '多少列' in query:
        return f"{file_name} 共有 {len(df.columns)} 列。列名包括：{', '.join(df.columns)}"
    
    elif '统计' in query or '描述' in query:
        numeric_cols = df.select_dtypes(include=['number']).columns
        if len(numeric_cols) > 0:
            stats = df[numeric_cols].describe()
            return f"{file_name} 的数值列统计信息：\n{stats.to_string()}"
        else:
            return f"{file_name} 没有找到数值列进行统计。"
    
    elif '前' in query and '行' in query:
        import re
        numbers = re.findall(r'\d+', query)
        if numbers:
            n = int(numbers[0])
            preview = df.head(min(n, 10))
            return f"{file_name} 前{min(n, 10)}行数据：\n{preview.to_string()}"
    
    return f"已收到您对 {file_name} 的查询。表格有 {len(df)} 行，{len(df.columns)} 列。您可以询问关于行数、列数、统计信息等问题。"

def process_multi_table_query(dataframes, table_info, query):
    query_lower = query.lower()
    
    if '多少个表' in query or '几个表' in query or '表格数量' in query:
        return f"共有 {len(dataframes)} 个表格。"
    
    elif '表信息' in query or '表格信息' in query or '所有表' in query:
        response = "所有表格的信息：\n\n"
        for i, info in enumerate(table_info, 1):
            response += f"表格{i} ({info['name']}): {info['rows']}行 × {info['columns']}列\n"
            response += f"  列名: {', '.join(info['column_names'])}\n\n"
        return response
    
    elif '总行数' in query or '总数据量' in query:
        total_rows = sum(len(df) for df in dataframes)
        return f"所有表格总共有 {total_rows} 行数据。"
    
    elif '总列数' in query:
        all_columns = set()
        for df in dataframes:
            all_columns.update(df.columns)
        return f"所有表格共有 {len(all_columns)} 个不同的列。"
    
    elif '共同列' in query or '相同列' in query:
        if len(dataframes) < 2:
            return "需要至少两个表格才能查找共同列。"
        
        common_columns = set(dataframes[0].columns)
        for df in dataframes[1:]:
            common_columns = common_columns.intersection(set(df.columns))
        
        if common_columns:
            return f"所有表格的共同列有：{', '.join(common_columns)}"
        else:
            return "这些表格没有共同的列名。"
    
    response = "多表格查询结果：\n\n"
    for i, (df, info) in enumerate(zip(dataframes, table_info), 1):
        table_response = process_query(df, query, info['name'])
        response += f"表格{i} ({info['name']}):\n{table_response}\n\n"
    
    return response

@app.route('/download/<file_id>')
@requires_auth
def download_file(file_id):
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('SELECT file_path, filename, display_name, original_names FROM processed_files WHERE id = ?', (file_id,))
        result = c.fetchone()
        conn.close()
        
        if not result:
            return jsonify({'error': '文件不存在'}), 404
        
        file_path, filename, display_name, original_names = result
        abs_path = os.path.abspath(file_path)

        if not os.path.exists(abs_path):
            return jsonify({'error': f'文件未找到: {abs_path}'}), 404
        
        # 使用显示名称或原始名称作为下载文件名
        if display_name:
            download_name = f"processed_{secure_filename(display_name)}"
        elif original_names:
            original_names_list = json.loads(original_names)
            if original_names_list:
                download_name = f"processed_{secure_filename(original_names_list[0])}"
            else:
                download_name = f"processed_{filename}"
        else:
            download_name = f"processed_{filename}"
        
        return send_file(abs_path, 
                        as_attachment=True, 
                        download_name=download_name)
    
    except Exception as e:
        return jsonify({'error': f'下载文件时出错: {str(e)}'}), 500

@app.route('/batch_download/<batch_id>')
@requires_auth
def download_batch_files(batch_id):
    try:
        import zipfile
        
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('SELECT file_path, original_names, display_name FROM processed_files WHERE batch_id = ?', (batch_id,))
        results = c.fetchall()
        conn.close()
        
        if not results:
            return jsonify({'error': '批次不存在'}), 404
        
        temp_zip = os.path.join(tempfile.gettempdir(), f"batch_{batch_id}.zip")
        
        with zipfile.ZipFile(temp_zip, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for file_path, original_names, display_name in results:
                abs_path = os.path.abspath(file_path)
                if os.path.exists(abs_path):
                    if display_name:
                        orig_name = secure_filename(display_name)
                    elif original_names:
                        orig_name_list = json.loads(original_names)
                        orig_name = secure_filename(orig_name_list[0]) if orig_name_list else 'file.csv'
                    else:
                        orig_name = 'file.csv'
                    zipf.write(abs_path, orig_name)
        
        return send_file(temp_zip, 
                        as_attachment=True, 
                        download_name=f"batch_files_{batch_id}.zip")
    
    except Exception as e:
        return jsonify({'error': f'下载批次文件时出错: {str(e)}'}), 500

@app.route('/files')
@requires_auth
def list_files():
    """获取当前用户的所有文件列表"""
    user_id = request.args.get('user_id')
    
    if not user_id:
        return jsonify({'error': '缺少用户ID'}), 400
    
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.execute('''
        SELECT id, filename, original_names, operation, created_at, batch_id, display_name
        FROM processed_files 
        WHERE user_id = ? 
        ORDER BY created_at DESC
    ''', (user_id,))
    
    files = []
    batches = {}
    
    for row in c.fetchall():
        orig_json = row[2]
        try:
            original_names = json.loads(orig_json) if orig_json else []
        except Exception:
            original_names = []
        
        file_info = {
            'id': row[0],
            'filename': row[1],
            'original_names': original_names,
            'operation': row[3],
            'created_at': row[4],
            'batch_id': row[5],
            'display_name': row[6] or (original_names[0] if original_names else '未知文件')
        }
        files.append(file_info)
        
        if row[5]:
            if row[5] not in batches:
                batches[row[5]] = {
                    'batch_id': row[5],
                    'files': [],
                    'created_at': row[4],
                    'operation': 'multi_upload'
                }
            batches[row[5]]['files'].append(file_info)
    
    conn.close()
    
    return jsonify({
        'files': files,
        'batches': list(batches.values()),
        'user_id': user_id
    })

@app.route('/load_file/<file_id>')
@requires_auth
def load_file(file_id):
    """加载特定文件的信息"""
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''
            SELECT id, original_names, operation, created_at, display_name, file_path
            FROM processed_files 
            WHERE id = ? AND user_id = ?
        ''', (file_id, request.args.get('user_id')))
        
        result = c.fetchone()
        conn.close()
        
        if not result:
            return jsonify({'error': '文件不存在或无权访问'}), 404
        
        file_id, original_names, operation, created_at, display_name, file_path = result
        
        # 读取文件获取数据信息
        if os.path.exists(file_path):
            df = pd.read_csv(file_path)
            file_info = {
                'file_id': file_id,
                'rows': len(df),
                'columns': len(df.columns),
                'column_names': list(df.columns),
                'operation': operation,
                'original_names': json.loads(original_names) if original_names else [],
                'display_name': display_name,
                'created_at': created_at
            }
            return jsonify(file_info)
        else:
            return jsonify({'error': '文件不存在'}), 404
    
    except Exception as e:
        return jsonify({'error': f'加载文件时出错: {str(e)}'}), 500

@app.route('/load_batch/<batch_id>')
@requires_auth
def load_batch(batch_id):
    """加载特定批次的信息"""
    try:
        user_id = request.args.get('user_id')
        if not user_id:
            return jsonify({'error': '缺少用户ID'}), 400
            
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('''
            SELECT id, original_names, operation, created_at, display_name, file_path
            FROM processed_files 
            WHERE batch_id = ? AND user_id = ?
            ORDER BY created_at
        ''', (batch_id, user_id))
        
        results = c.fetchall()
        conn.close()
        
        if not results:
            return jsonify({'error': '批次不存在或无权访问'}), 404
        
        files_info = []
        for result in results:
            file_id, original_names, operation, created_at, display_name, file_path = result
            
            if os.path.exists(file_path):
                df = pd.read_csv(file_path)
                file_info = {
                    'file_id': file_id,
                    'rows': len(df),
                    'columns': len(df.columns),
                    'column_names': list(df.columns),
                    'operation': operation,
                    'original_names': json.loads(original_names) if original_names else [],
                    'display_name': display_name,
                    'created_at': created_at
                }
                files_info.append(file_info)
        
        return jsonify({
            'batch_id': batch_id,
            'files': files_info,
            'file_count': len(files_info)
        })
    
    except Exception as e:
        return jsonify({'error': f'加载批次时出错: {str(e)}'}), 500

@app.route('/user_id')
@requires_auth
def get_user_id():
    """获取当前用户的ID"""
    user_id = get_or_create_user_id()
    return jsonify({'user_id': user_id})

@app.route('/cleanup', methods=['POST'])
@requires_auth
def cleanup_files():
    """清理当前用户的所有文件"""
    user_id = request.json.get('user_id') if request.json else None
    if not user_id:
        user_id = get_or_create_user_id()
    
    try:
        conn = sqlite3.connect(DB_PATH)
        c = conn.cursor()
        c.execute('SELECT file_path FROM processed_files WHERE user_id = ?', (user_id,))
        files_to_delete = [row[0] for row in c.fetchall()]
        
        c.execute('DELETE FROM processed_files WHERE user_id = ?', (user_id,))
        conn.commit()
        conn.close()
        
        for file_path in files_to_delete:
            abs_path = os.path.abspath(file_path)
            if os.path.exists(abs_path):
                try:
                    os.unlink(abs_path)
                except Exception as e:
                    print(f"删除文件时出错 {abs_path}: {e}")
        
        session.clear()
        
        return jsonify({'message': '所有文件已成功删除'})
    
    except Exception as e:
        return jsonify({'error': f'清理文件时出错: {str(e)}'}), 500

if __name__ == '__main__':
    init_db()
    print("=" * 50)
    print("表格处理工具启动成功！")
    print(f"访问地址: http://localhost:5000")
    print(f"登录信息 - 用户名: {USERNAME}, 密码: {PASSWORD}")
    print("=" * 50)
    app.run(debug=True, host='0.0.0.0', port=5000)