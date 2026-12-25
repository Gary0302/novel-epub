# 小說爬蟲 & EPUB 轉換器

一個 Python 網頁應用程式，用於從 czbooks.net 和 07zw.com 下載小說並轉換為 EPUB 電子書格式。

## 功能特色

- **多線程下載**: 使用 ThreadPoolExecutor 同時下載多個章節，大幅加速下載速度
- **自動換頁**: 跟隨「下一章」連結自動抓取所有章節，不需要 Chrome
- **EPUB 轉換**: 自動將下載的內容轉換為標準 EPUB 格式
- **精美介面**: 現代化的 Web UI，即時顯示下載進度
- **SSE 即時更新**: 使用 Server-Sent Events 串流進度更新

## 安裝

1. 下載專案並建立虛擬環境:

```bash
git clone https://github.com/Gary0302/novel-epub.git
cd novel-epub
python3 -m venv venv
source venv/bin/activate  # macOS/Linux
# 或
venv\Scripts\activate  # Windows
```

2. 安裝依賴:

```bash
pip install -r requirements.txt
```

## 使用方式

### 網頁介面

啟動 Flask 伺服器:

```bash
python app.py
```

然後在瀏覽器開啟 http://127.0.0.1:5001，貼上小說網址，例如 `https://czbooks.net/n/<小說 ID>` 或 `https://www.07zw.com/index/<小說 ID>/`。伺服器只接受本機連線。

### 命令列使用

直接執行爬蟲模組:

```bash
python scraper.py "https://czbooks.net/n/<小說 ID>"
```

或在 Python 中使用:

```python
from scraper import scrape_novel
from epub_converter import convert_to_epub

# 爬取小說
novel = scrape_novel("https://czbooks.net/n/<小說 ID>", max_workers=10)

# 轉換為 EPUB
epub_path = convert_to_epub(novel, "./output")
print(f"EPUB 已儲存至: {epub_path}")
```

## 專案結構

```
novel-epub/
├── app.py              # Flask 網頁應用程式
├── scraper.py          # 小說爬蟲模組（多線程）
├── epub_converter.py   # EPUB 轉換模組
├── requirements.txt    # Python 依賴
├── templates/
│   └── index.html      # 網頁介面
└── output/             # EPUB 輸出目錄
```

## API 端點

| 端點 | 方法 | 說明 |
|------|------|------|
| `/` | GET | 首頁 |
| `/api/download` | POST | 開始下載任務 |
| `/api/task/<task_id>` | GET | 獲取任務狀態 |
| `/api/task/<task_id>/stream` | GET | SSE 串流任務狀態 |
| `/api/download/<task_id>` | GET | 下載 EPUB 檔案 |
| `/api/tasks` | GET | 列出所有任務 |

## 設定選項

- **max_workers**: 線程數量（1-20），預設 10（僅在關閉自動換頁時使用）
- **delay**: 請求間隔（秒），預設 0.3
- **auto_pagination**: 自動換頁（跟隨「下一章」連結），預設開啟

## 下載模式

1. **自動換頁模式**（預設）：czbooks.net 先依目錄順序下載，再跟隨後續的「下一章」連結。07zw.com 依閱讀頁的連結循序下載，並將同一章的多個閱讀頁合併。
2. **多線程模式**：從目錄取得章節網址後並行下載。07zw.com 會讀取所有目錄頁，並將重複的章節網址視為同一個下載項目。

## 系統需求

- Python 3.10+

## 注意事項

- 本工具僅供個人學習研究使用
- 請支持正版，尊重作者著作權
- 請勿用於商業用途或大量爬取
