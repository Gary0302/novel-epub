"""
Flask 網頁應用程式 - 小說爬蟲與 EPUB 轉換器
"""
import os
import json
import threading
import uuid
from datetime import datetime
from flask import Flask, render_template, request, jsonify, send_file, Response
from scraper import parse_novel_url, scrape_novel
from epub_converter import convert_to_epub
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# 儲存下載任務狀態
tasks = {}

# 輸出目錄
OUTPUT_DIR = os.path.join(os.path.dirname(__file__), 'output')
os.makedirs(OUTPUT_DIR, exist_ok=True)


class DownloadTask:
    """下載任務類別"""
    
    def __init__(self, task_id: str, novel_url: str, max_workers: int = 10, 
                 auto_pagination: bool = True):
        self.task_id = task_id
        self.novel_url = novel_url
        self.max_workers = max_workers
        self.auto_pagination = auto_pagination
        self.status = 'pending'  # pending, downloading, converting, completed, error
        self.progress = 0
        self.total = 0
        self.message = '等待開始...'
        self.error = None
        self.epub_path = None
        self.novel_title = None
        self.created_at = datetime.now()
        
    def to_dict(self):
        return {
            'task_id': self.task_id,
            'novel_url': self.novel_url,
            'status': self.status,
            'progress': self.progress,
            'total': self.total,
            'message': self.message,
            'error': self.error,
            'filename': os.path.basename(self.epub_path) if self.epub_path else None,
            'novel_title': self.novel_title,
            'created_at': self.created_at.isoformat(),
        }


def run_download_task(task: DownloadTask):
    """執行下載任務（在背景線程中運行）"""
    try:
        task.status = 'downloading'
        task.message = '正在獲取小說資訊...'
        
        def progress_callback(current, total, message):
            task.progress = current
            task.total = total if total > 0 else current  # 自動換頁模式總數未知
            task.message = message
        
        # 爬取小說
        novel = scrape_novel(
            task.novel_url, 
            max_workers=task.max_workers,
            progress_callback=progress_callback,
            auto_pagination=task.auto_pagination
        )
        
        task.novel_title = novel.title
        task.status = 'converting'
        task.message = '正在轉換為 EPUB 格式...'
        
        # 轉換為 EPUB
        epub_path = convert_to_epub(novel, OUTPUT_DIR)
        
        task.epub_path = epub_path
        task.status = 'completed'
        task.message = '完成！'
        
        logger.info(f"任務 {task.task_id} 完成: {epub_path}")
        
    except Exception as e:
        logger.error(f"任務 {task.task_id} 發生錯誤: {e}")
        task.status = 'error'
        task.error = str(e)
        task.message = f'錯誤: {e}'


@app.route('/')
def index():
    """首頁"""
    return render_template('index.html')


@app.route('/api/download', methods=['POST'])
def start_download():
    """開始下載任務"""
    data = request.get_json()
    
    if not isinstance(data, dict) or not isinstance(data.get('url'), str) or not data['url'].strip():
        return jsonify({'error': '請提供小說 URL'}), 400
    
    novel_url = data['url'].strip()
    max_workers = data.get('max_workers', 10)
    auto_pagination = data.get('auto_pagination', True)  # 自動換頁選項
    
    # 驗證 URL
    try:
        parse_novel_url(novel_url)
    except ValueError as error:
        return jsonify({'error': str(error)}), 400
    
    # 限制線程數
    max_workers = max(1, min(20, int(max_workers)))
    
    # 建立任務
    task_id = str(uuid.uuid4())[:8]
    task = DownloadTask(task_id, novel_url, max_workers, auto_pagination)
    tasks[task_id] = task
    
    # 在背景線程執行
    thread = threading.Thread(target=run_download_task, args=(task,))
    thread.daemon = True
    thread.start()
    
    return jsonify({
        'task_id': task_id,
        'message': '任務已建立'
    })


@app.route('/api/task/<task_id>')
def get_task_status(task_id):
    """獲取任務狀態"""
    task = tasks.get(task_id)
    
    if not task:
        return jsonify({'error': '任務不存在'}), 404
    
    return jsonify(task.to_dict())


@app.route('/api/task/<task_id>/stream')
def stream_task_status(task_id):
    """SSE 串流任務狀態"""
    task = tasks.get(task_id)
    
    if not task:
        return jsonify({'error': '任務不存在'}), 404
    
    def generate():
        last_status = None
        while True:
            current_status = json.dumps(task.to_dict())
            if current_status != last_status:
                yield f"data: {current_status}\n\n"
                last_status = current_status
            
            if task.status in ('completed', 'error'):
                break
            
            import time
            time.sleep(0.5)
    
    return Response(
        generate(),
        mimetype='text/event-stream',
        headers={
            'Cache-Control': 'no-cache',
            'Connection': 'keep-alive',
        }
    )


@app.route('/api/download/<task_id>')
def download_epub(task_id):
    """下載 EPUB 檔案"""
    task = tasks.get(task_id)
    
    if not task:
        return jsonify({'error': '任務不存在'}), 404
    
    if task.status != 'completed' or not task.epub_path:
        return jsonify({'error': 'EPUB 尚未準備好'}), 400
    
    if not os.path.exists(task.epub_path):
        return jsonify({'error': '檔案不存在'}), 404
    
    return send_file(
        task.epub_path,
        as_attachment=True,
        download_name=os.path.basename(task.epub_path)
    )


@app.route('/api/tasks')
def list_tasks():
    """列出所有任務"""
    return jsonify({
        'tasks': [task.to_dict() for task in tasks.values()]
    })


if __name__ == '__main__':
    print("=" * 50)
    print("小說爬蟲 & EPUB 轉換器")
    print("=" * 50)
    print("啟動網頁伺服器...")
    print("請在瀏覽器開啟: http://127.0.0.1:5001")
    print("=" * 50)
    app.run(host='127.0.0.1', port=5001, threaded=True)
