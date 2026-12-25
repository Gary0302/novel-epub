"""
EPUB 轉換模組 - 將小說轉換為 EPUB 格式
"""
import os
import uuid
from datetime import datetime
from ebooklib import epub
from scraper import Novel, Chapter
import logging

logger = logging.getLogger(__name__)


class EpubConverter:
    """EPUB 轉換器"""
    
    def __init__(self, novel: Novel):
        """
        初始化轉換器
        
        Args:
            novel: Novel 物件
        """
        self.novel = novel
        self.book = epub.EpubBook()
        
    def _escape_html(self, text: str) -> str:
        """轉義 HTML 特殊字元"""
        if not text:
            return ""
        return (text
            .replace('&', '&amp;')
            .replace('<', '&lt;')
            .replace('>', '&gt;')
            .replace('"', '&quot;')
            .replace("'", '&#x27;'))
    
    def _create_chapter_html(self, chapter: Chapter) -> str:
        """
        將章節內容轉換為 HTML
        
        Args:
            chapter: Chapter 物件
            
        Returns:
            HTML 字串
        """
        # 確保內容不為空
        content = chapter.content or ""
        title = self._escape_html(chapter.title) or f"第{chapter.number}章"
        
        # 將換行轉換為 HTML 段落
        paragraphs = content.split('\n\n')
        html_paragraphs = '\n'.join(
            f'<p>{self._escape_html(p.strip())}</p>' 
            for p in paragraphs 
            if p.strip()
        )
        
        # 如果沒有段落，至少放一個空段落
        if not html_paragraphs:
            html_paragraphs = '<p>（本章內容為空）</p>'
        
        return f'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head>
    <title>{title}</title>
    <link rel="stylesheet" type="text/css" href="style.css"/>
</head>
<body>
    <h1>{title}</h1>
    {html_paragraphs}
</body>
</html>'''
    
    def _get_css(self) -> str:
        """獲取 CSS 樣式"""
        return '''
@charset "UTF-8";

body {
    font-family: "PingFang TC", "Microsoft JhengHei", "Noto Sans TC", sans-serif;
    line-height: 1.8;
    margin: 1em;
    padding: 0;
}

h1 {
    font-size: 1.5em;
    text-align: center;
    margin-bottom: 1.5em;
    border-bottom: 1px solid #ccc;
    padding-bottom: 0.5em;
}

p {
    text-indent: 2em;
    margin: 0.8em 0;
}

.title-page {
    text-align: center;
    margin-top: 30%;
}

.title-page h1 {
    font-size: 2em;
    border: none;
}

.title-page .author {
    font-size: 1.2em;
    margin-top: 2em;
    color: #666;
}

.description {
    margin: 2em;
    padding: 1em;
    background-color: #f5f5f5;
    border-radius: 5px;
}
'''
    
    def _create_title_page(self) -> str:
        """建立封面頁 HTML"""
        title = self._escape_html(self.novel.title) or "未知標題"
        author = self._escape_html(self.novel.author) or "未知作者"
        description = self._escape_html(self.novel.description) or "暫無簡介"
        
        return f'''<?xml version="1.0" encoding="utf-8"?>
<!DOCTYPE html>
<html xmlns="http://www.w3.org/1999/xhtml">
<head>
    <title>{title}</title>
    <link rel="stylesheet" type="text/css" href="style.css"/>
</head>
<body>
    <div class="title-page">
        <h1>{title}</h1>
        <p class="author">作者：{author}</p>
    </div>
    <div class="description">
        <h2>簡介</h2>
        <p>{description}</p>
    </div>
</body>
</html>'''
    
    def convert(self, output_path: str) -> str:
        """
        轉換為 EPUB 檔案
        
        Args:
            output_path: 輸出目錄路徑
            
        Returns:
            EPUB 檔案的完整路徑
            
        Raises:
            ValueError: 如果沒有章節內容
        """
        logger.info(f"開始轉換 EPUB: {self.novel.title}")
        
        # 檢查是否有章節
        if not self.novel.chapters:
            raise ValueError(f"沒有可轉換的章節內容。請確認小說 URL 正確且網站可訪問。")
        
        # 設定基本資訊
        book_id = str(uuid.uuid4())
        self.book.set_identifier(book_id)
        self.book.set_title(self.novel.title)
        self.book.set_language('zh-TW')
        self.book.add_author(self.novel.author)
        
        # 加入 metadata
        self.book.add_metadata('DC', 'description', self.novel.description)
        self.book.add_metadata('DC', 'date', datetime.now().strftime('%Y-%m-%d'))
        self.book.add_metadata('DC', 'source', self.novel.source)
        
        # 加入 CSS
        style = epub.EpubItem(
            uid="style",
            file_name="style.css",
            media_type="text/css",
            content=self._get_css().encode('utf-8')
        )
        self.book.add_item(style)
        
        # 建立封面頁
        title_page = epub.EpubHtml(
            title='封面',
            file_name='title.xhtml',
            lang='zh-TW'
        )
        title_page.set_content(self._create_title_page().encode('utf-8'))
        title_page.add_item(style)
        self.book.add_item(title_page)
        
        # 建立章節
        epub_chapters = []
        logger.info(f"開始處理 {len(self.novel.chapters)} 個章節...")
        
        for i, chapter in enumerate(self.novel.chapters):
            try:
                # 使用安全的標題
                safe_chapter_title = self._escape_html(chapter.title) or f"第{chapter.number}章"
                
                epub_chapter = epub.EpubHtml(
                    title=safe_chapter_title,
                    file_name=f'chapter_{chapter.number:04d}.xhtml',
                    lang='zh-TW'
                )
                # 內容需要是 bytes 或包含完整的 HTML
                html_content = self._create_chapter_html(chapter)
                epub_chapter.set_content(html_content.encode('utf-8'))
                epub_chapter.add_item(style)
                self.book.add_item(epub_chapter)
                epub_chapters.append(epub_chapter)
                
                if (i + 1) % 50 == 0:
                    logger.info(f"已處理 {i + 1}/{len(self.novel.chapters)} 章節")
                    
            except Exception as e:
                logger.warning(f"章節 {chapter.number} 處理失敗: {e}")
                continue
        
        if not epub_chapters:
            raise ValueError("所有章節處理都失敗了")
        
        logger.info(f"成功處理 {len(epub_chapters)} 個章節")
        
        # 建立目錄
        self.book.toc = [title_page] + epub_chapters
        
        # 加入導航
        self.book.add_item(epub.EpubNcx())
        self.book.add_item(epub.EpubNav())
        
        # 設定閱讀順序
        self.book.spine = ['nav', title_page] + epub_chapters
        
        # 確保輸出目錄存在
        os.makedirs(output_path, exist_ok=True)
        
        # 生成安全的檔名
        safe_title = "".join(c for c in self.novel.title if c.isalnum() or c in (' ', '-', '_', '中', '文')).strip()
        if not safe_title:
            safe_title = "novel"
        filename = f"{safe_title}.epub"
        filepath = os.path.join(output_path, filename)
        
        # 寫入檔案
        try:
            options = {
                'epub3_pages': False,
                'epub2_guide': True,
            }
            epub.write_epub(filepath, self.book, options)
        except Exception as e:
            logger.error(f"寫入 EPUB 失敗: {e}")
            # 嘗試更詳細的錯誤信息
            import traceback
            logger.error(traceback.format_exc())
            raise
        
        logger.info(f"EPUB 已儲存至: {filepath}")
        return filepath


def convert_to_epub(novel: Novel, output_dir: str = "./output") -> str:
    """
    便利函數：將 Novel 轉換為 EPUB
    
    Args:
        novel: Novel 物件
        output_dir: 輸出目錄
        
    Returns:
        EPUB 檔案路徑
    """
    converter = EpubConverter(novel)
    return converter.convert(output_dir)


if __name__ == "__main__":
    # 測試用
    from scraper import scrape_novel
    
    novel = scrape_novel("https://czbooks.net/n/<小說 ID>")
    epub_path = convert_to_epub(novel)
    print(f"EPUB 已建立: {epub_path}")
