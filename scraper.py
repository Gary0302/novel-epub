"""
小說爬蟲模組 - 支援多線程下載與自動換頁
"""
import re
import sys
import time
import requests
from bs4 import BeautifulSoup
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Optional, Callable
from urllib.parse import parse_qs, urldefrag, urljoin, urlsplit
import logging

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


@dataclass
class Chapter:
    """章節資料結構"""
    number: int
    title: str
    content: str
    url: str


@dataclass
class Novel:
    """小說資料結構"""
    title: str
    author: str
    description: str
    chapters: list[Chapter]
    source: str = 'czbooks.net'


def parse_novel_url(url: str) -> tuple[str, str]:
    """驗證小說網址並回傳網站和小說 ID。"""
    error = '請提供有效的 czbooks.net 或 07zw.com 小說網址'
    try:
        parts = urlsplit(url.strip())
    except (AttributeError, ValueError):
        raise ValueError(error) from None
    if parts.scheme not in {'http', 'https'}:
        raise ValueError(error)

    site = parts.netloc.lower().removeprefix('www.')
    patterns = {
        'czbooks.net': r'/n/([a-zA-Z0-9]+)(?:/|$)',
        '07zw.com': r'/(?:index|read)/([0-9]+)(?:/|$)',
    }
    if site in patterns:
        match = re.match(patterns[site], parts.path)
        if match:
            return site, match.group(1)
    raise ValueError(error)


class NovelScraper:
    """小說爬蟲類別 - 支援多線程與自動換頁"""
    
    BASE_URL = "https://czbooks.net"
    SOURCE = 'czbooks.net'
    USE_CATALOG_ORDER = True
    HEADERS = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
        "Accept-Language": "zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    
    def __init__(self, novel_id: str, max_workers: int = 10, delay: float = 1.0, 
                 auto_pagination: bool = True, max_retries: int = 3):
        """
        初始化爬蟲
        
        Args:
            novel_id: 小說 ID（網址 /n/ 後面那段）
            max_workers: 最大線程數
            delay: 每個請求之間的延遲（秒）
            auto_pagination: 是否使用「下一章」連結自動換頁
            max_retries: 遇到 429 錯誤時的最大重試次數
        """
        self.novel_id = novel_id
        self.max_workers = max_workers
        self.delay = delay
        self.auto_pagination = auto_pagination
        self.max_retries = max_retries
        self.session = requests.Session()
        self.session.headers.update(self.HEADERS)
        
    def get_novel_info(self) -> tuple[str, str, str, list[dict]]:
        """
        獲取小說基本資訊和章節列表
        
        Returns:
            (標題, 作者, 簡介, 章節列表)
        """
        url = f"{self.BASE_URL}/n/{self.novel_id}"
        response = self.session.get(url, timeout=30)
        response.raise_for_status()
        response.encoding = 'utf-8'
        soup = BeautifulSoup(response.text, 'lxml')
        
        # 獲取標題
        title_tag = soup.select_one('span.title')
        title = title_tag.get_text(strip=True) if title_tag else ''
        if not title:
            page_title = soup.title.get_text(strip=True) if soup.title else ''
            match = re.search(r'《([^》]+)》', page_title)
            title = match.group(1) if match else '未知標題'
        # 清理標題
        title = title.replace("《", "").replace("》", "")
        
        # 獲取作者
        author = "未知作者"
        author_link = soup.select_one('a[href*="/a/"]')
        if author_link:
            author = author_link.get_text(strip=True)
        
        # 獲取簡介
        description = ""
        desc_div = soup.select_one('div.description')
        if desc_div:
            description = desc_div.get_text(strip=True)
        
        page_url = response.url or url
        chapter_list = soup.select_one('#chapter-list, .chapter-list')
        chapters = self._catalog_chapters(chapter_list or soup, page_url)
        if not chapters and chapter_list is not None:
            chapters = self._catalog_chapters(soup, page_url)
        if not chapters:
            raise ValueError(f'找不到 {self.SOURCE} 的章節連結：{page_url}')
        logger.info(f"從目錄頁找到 {len(chapters)} 個章節")
        return title, author, description, chapters

    def _catalog_chapters(self, section, page_url: str) -> list[dict]:
        chapters = {}
        for link in section.select('a[href]'):
            url = self._chapter_url(link['href'], page_url)
            if not url or link.find_parent('li', class_='volume'):
                continue
            title = link.get_text(strip=True)
            query = parse_qs(urlsplit(url).query)
            number = query.get('chapterNumber', [''])[0]
            if not number:
                label = re.fullmatch(r'第\s*([0-9]+)\s*章', title)
                number = label.group(1) if label else ''
            if re.fullmatch(r'[0-9]+', number):
                index = int(number)
                chapters.setdefault(index, {'number': index, 'title': title or f'第{index}章', 'url': url})
        return sorted(chapters.values(), key=lambda chapter: chapter['number'])

    def _chapter_url(self, href: str, page_url: str) -> Optional[str]:
        try:
            url = urldefrag(urljoin(page_url, href))[0]
            parts = urlsplit(url)
        except ValueError:
            return None
        if parts.scheme not in {'http', 'https'} or parts.netloc.lower().removeprefix('www.') != self.SOURCE:
            return None
        if re.fullmatch(rf'/n/{re.escape(self.novel_id)}/[A-Za-z0-9_-]+/?', parts.path):
            return url
        return None
    
    def fetch_chapter_content(self, chapter_info: dict) -> Optional[Chapter]:
        """
        獲取單一章節內容（用於多線程模式）
        
        Args:
            chapter_info: 章節資訊字典
            
        Returns:
            Chapter 物件或 None
        """
        try:
            response = self._request_with_retry(chapter_info['url'])
            if not response:
                return None
            
            response.encoding = 'utf-8'
            soup = BeautifulSoup(response.text, 'lxml')
            
            # 使用通用方法獲取內容
            content = self._find_content(soup)
            if not content:
                logger.warning(f"無法找到章節 {chapter_info['number']} 的內容")
                return None
            
            return Chapter(
                number=chapter_info['number'],
                title=chapter_info['title'],
                content=content,
                url=chapter_info['url']
            )
            
        except Exception as e:
            logger.error(f"獲取章節 {chapter_info['number']} 時發生錯誤: {e}")
            return None
    
    def _find_content(self, soup: BeautifulSoup) -> Optional[str]:
        """讀取章節段落並保留換行。"""
        reader_selectors = ('.chapter-detail .content', '.chapter-content', '#chapter-content', '.novel-content')
        generic_selectors = ('div.content', 'div.text-content', 'div.article-content', 'article.content',
                             '#content', 'div[id*="content"]')
        for selector in reader_selectors + generic_selectors:
            minimum_length = 1 if selector in reader_selectors else 51
            for element in soup.select(selector):
                content_div = element.__copy__()
                for unwanted in content_div.select('script, style, ins, iframe, noscript, .ads, .notice, nav'):
                    unwanted.decompose()
                for line_break in content_div.select('br'):
                    line_break.replace_with('\n')
                for paragraph in content_div.select('p'):
                    paragraph.append('\n')
                lines = (line.strip() for line in content_div.get_text().splitlines())
                content = '\n\n'.join(line for line in lines if line)
                if len(content) >= minimum_length:
                    return content
        return None

    def _find_next_chapter_url(self, soup: BeautifulSoup, page_url: str) -> Optional[str]:
        for link in soup.select('a.next-chapter[href], a.next[href], a[rel="next"][href]'):
            next_url = self._chapter_url(link['href'], page_url)
            if next_url:
                return next_url

        for link in soup.find_all('a', href=True):
            text = link.get_text(strip=True)
            if '下一章' in text or '下一頁' in text or text == 'Next':
                next_url = self._chapter_url(link['href'], page_url)
                if next_url:
                    return next_url
        return None

    def _request_with_retry(self, url: str) -> Optional[requests.Response]:
        """
        帶重試機制的請求
        
        Args:
            url: 請求 URL
            
        Returns:
            Response 物件或 None
        """
        for attempt in range(self.max_retries):
            try:
                time.sleep(self.delay)
                response = self.session.get(url, timeout=30)
                
                if response.status_code == 200:
                    return response
                elif response.status_code == 429:
                    # 請求過多，等待後重試
                    wait_time = (attempt + 1) * 5  # 5, 10, 15 秒
                    logger.warning(f"HTTP 429 請求過多，等待 {wait_time} 秒後重試... (嘗試 {attempt + 1}/{self.max_retries})")
                    time.sleep(wait_time)
                else:
                    logger.error(f"HTTP 錯誤: {response.status_code}")
                    return None
                    
            except requests.exceptions.Timeout:
                logger.warning(f"請求超時，重試中... (嘗試 {attempt + 1}/{self.max_retries})")
                time.sleep(2)
            except requests.exceptions.RequestException as e:
                logger.error(f"請求錯誤: {e}")
                return None
        
        logger.error(f"重試 {self.max_retries} 次後仍然失敗: {url}")
        return None
    
    def fetch_chapter_with_next(self, url: str, chapter_number: int) -> tuple[Optional[Chapter], Optional[str]]:
        """
        獲取章節內容，並返回「下一章」連結
        
        Args:
            url: 章節 URL
            chapter_number: 章節編號
            
        Returns:
            (Chapter 物件, 下一章 URL) 或 (None, None)
        """
        try:
            logger.info(f"正在獲取章節: {url}")
            response = self._request_with_retry(url)
            
            if not response:
                return None, None
            
            response.encoding = 'utf-8'
            soup = BeautifulSoup(response.text, 'lxml')
            
            # 除錯：顯示頁面標題確認載入正確
            page_title = soup.select_one('title')
            logger.debug(f"頁面標題: {page_title.get_text() if page_title else 'N/A'}")
            
            # 獲取章節標題 - czbooks.net 使用 div.name
            title_tag = (
                soup.select_one('div.name') or 
                soup.select_one('h1') or 
                soup.select_one('.chapter-title') or 
                soup.select_one('title')
            )
            title = title_tag.get_text(strip=True) if title_tag else f"第{chapter_number}章"
            # 清理標題
            title = re.sub(r'\s*\|.*$', '', title)  # 移除 " | 網站名" 部分
            title = title.replace('《', '').replace('》', '')  # 移除書名號
            
            # 獲取章節內容
            content = self._find_content(soup)
            next_url = self._find_next_chapter_url(soup, response.url or url)
            if not content:
                logger.warning(f"無法找到章節 {chapter_number} 的內容，URL: {url}")
                return None, next_url

            chapter = Chapter(
                number=chapter_number,
                title=title,
                content=content,
                url=url
            )
            
            return chapter, next_url
            
        except Exception as e:
            logger.error(f"獲取章節 {chapter_number} 時發生錯誤: {e}")
            return None, None
    
    def scrape_with_pagination(self, first_chapter_url: str,
                               progress_callback: Optional[Callable[[int, int, str], None]] = None,
                               *, remaining_urls: tuple[str, ...] = ()) -> list[Chapter]:
        """
        依目錄或「下一章」連結循序抓取所有章節
        
        Args:
            first_chapter_url: 第一章的 URL
            progress_callback: 進度回調
            remaining_urls: 依目錄排序的後續章節網址
            
        Returns:
            章節列表
        """
        chapters = []
        current_url = first_chapter_url
        chapter_number = 0
        failed_count = 0
        max_failures = 5  # 連續失敗 5 次就停止
        visited = set()
        catalog_urls = iter(remaining_urls)
        
        logger.info("開始循序下載章節...")
        
        while current_url:
            path = urlsplit(current_url).path
            if path in visited:
                break
            visited.add(path)
            chapter, next_url = self.fetch_chapter_with_next(current_url, chapter_number)
            
            if chapter:
                chapters.append(chapter)
                failed_count = 0  # 重置失敗計數
                logger.info(f"已下載: {chapter.title} ({chapter_number})")
                
                if progress_callback:
                    progress_callback(
                        len(chapters),
                        0,  # 總數未知，設為 0
                        f"已下載 {len(chapters)} 章: {chapter.title}"
                    )
            else:
                failed_count += 1
                logger.warning(f"章節 {chapter_number} 內容為空，繼續嘗試下一章...")
                
                if failed_count >= max_failures:
                    logger.error(f"連續 {max_failures} 章無法獲取內容，停止爬取")
                    break
            
            current_url = next(catalog_urls, next_url)
            if not current_url:
                logger.info("已到達最後一章，沒有「下一章」連結")
                break
            
            chapter_number += 1
        
        return chapters
    
    def scrape(self, progress_callback: Optional[Callable[[int, int, str], None]] = None) -> Novel:
        """
        執行爬取（支援多線程或自動換頁模式）
        
        Args:
            progress_callback: 進度回調函數 (current, total, message)
            
        Returns:
            Novel 物件
        """
        logger.info(f"開始爬取小說 {self.novel_id}")
        
        # 獲取小說資訊
        title, author, description, chapter_list = self.get_novel_info()
        logger.info(f"找到小說: {title} by {author}")
        
        if not chapter_list:
            raise ValueError(f'找不到 {self.SOURCE} 的章節連結。')

        chapters: list[Chapter] = []
        if self.auto_pagination:
            urls = tuple(chapter['url'] for chapter in chapter_list)
            if progress_callback:
                progress_callback(0, 0, "開始自動換頁下載...")
            remaining_urls = urls[1:] if self.USE_CATALOG_ORDER else ()
            chapters = self.scrape_with_pagination(urls[0], progress_callback, remaining_urls=remaining_urls)
        else:
            # 使用多線程模式（需要事先知道所有章節 URL）
            logger.info(f"使用多線程模式，共 {len(chapter_list)} 章")
            
            if progress_callback:
                progress_callback(0, len(chapter_list), f"找到 {len(chapter_list)} 章節，開始下載...")
            
            completed = 0
            
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                future_to_chapter = {
                    executor.submit(self.fetch_chapter_content, ch): ch 
                    for ch in chapter_list
                }
                
                for future in as_completed(future_to_chapter):
                    chapter_info = future_to_chapter[future]
                    try:
                        chapter = future.result()
                        if chapter:
                            chapters.append(chapter)
                    except Exception as e:
                        logger.error(f"章節 {chapter_info['number']} 下載失敗: {e}")
                    
                    completed += 1
                    if progress_callback:
                        progress_callback(
                            completed, 
                            len(chapter_list), 
                            f"已下載 {completed}/{len(chapter_list)} 章"
                        )
        
        if not chapters:
            first_url = chapter_list[0]['url']
            raise ValueError(f'已找到 {self.SOURCE} 的章節目錄，但無法讀取章節內文。第一章：{first_url}')

        chapters.sort(key=lambda x: x.number)
        
        logger.info(f"完成！成功下載 {len(chapters)} 章")
        
        return Novel(
            title=title,
            author=author,
            description=description,
            chapters=chapters,
            source=self.SOURCE,
        )


class Zw07Scraper(NovelScraper):
    """靈器中文網的章節目錄和分頁閱讀器。"""

    SOURCE = '07zw.com'
    USE_CATALOG_ORDER = False

    def __init__(self, novel_id: str, entry_url: str, **options):
        super().__init__(novel_id, **options)
        self.catalog_path = f'/index/{novel_id}/'
        self.catalog_url = urljoin(entry_url, self.catalog_path)
        self.reader_path = re.compile(rf'(/read/{novel_id}/[0-9]+)(?:_[0-9]+)?[.]html')

    @staticmethod
    def _site_link(href: str, page_url: str) -> Optional[str]:
        try:
            url = urldefrag(urljoin(page_url, href))[0]
            parts = urlsplit(url)
        except ValueError:
            return None
        if parts.scheme in {'https', 'http'} and parts.netloc.lower() in {'07zw.com', 'www.07zw.com'}:
            return url
        return None

    def _get_page(self, url: str) -> tuple[BeautifulSoup, str]:
        response = self._request_with_retry(url)
        if response is None:
            raise ValueError(f'無法讀取 07zw.com 頁面：{url}')
        encoding = response.encoding
        if encoding and encoding.lower() == 'iso-8859-1':
            encoding = None
        soup = BeautifulSoup(response.content, 'lxml', from_encoding=encoding)
        return soup, response.url or url

    def _catalog_entries(self, soup: BeautifulSoup, page_url: str) -> list[tuple[str, str]]:
        # The last list contains the book in reading order. The first list is a preview of recent chapters.
        sections = soup.select('.row-section .section-box .section-list')
        if not sections:
            raise ValueError(f'找不到 07zw.com 的章節目錄：{page_url}')

        entries = []
        for link in sections[-1].select('a[href]'):
            url = self._site_link(link['href'], page_url)
            if url and self.reader_path.fullmatch(urlsplit(url).path):
                entries.append((link.get_text(strip=True), url))
        return entries

    def get_novel_info(self) -> tuple[str, str, str, list[dict]]:
        soup, page_url = self._get_page(self.catalog_url)

        def meta(property_name: str, fallback: str = '') -> str:
            tag = soup.find('meta', property=property_name)
            return (tag.get('content', '').strip() if tag else '') or fallback

        entries = self._catalog_entries(soup, page_url)
        if not self.auto_pagination:
            # The dropdown is in reading order and includes the first page.
            for option in soup.select('#indexselect option[value]'):
                url = self._site_link(option['value'], page_url)
                if not url:
                    continue
                path = urlsplit(url).path
                if path.startswith(self.catalog_path) and re.fullmatch(r'[0-9]+/?', path[len(self.catalog_path):]):
                    page, resolved_url = self._get_page(url)
                    entries.extend(self._catalog_entries(page, resolved_url))

        # Some entries point at the same reading page. Read each target once.
        chapters = []
        seen = set()
        for title, url in entries:
            path = urlsplit(url).path
            if path not in seen:
                seen.add(path)
                chapters.append({'number': len(chapters), 'title': title, 'url': url})
        if not chapters:
            raise ValueError('找不到可下載的 07zw.com 章節。')

        return (
            meta('og:novel:book_name', meta('og:title', '未知標題')),
            meta('og:novel:author', '未知作者'),
            meta('og:description'),
            chapters,
        )

    def fetch_chapter_with_next(self, url: str, chapter_number: int) -> tuple[Chapter, Optional[str]]:
        chapter_url = url
        chapter_path = self.reader_path.fullmatch(urlsplit(url).path).group(1)
        title = f'第{chapter_number + 1}章'
        paragraphs = []
        visited = set()

        while True:
            path = urlsplit(url).path
            if path in visited:
                raise ValueError(f'07zw.com 的章節分頁出現循環：{url}')
            visited.add(path)
            soup, page_url = self._get_page(url)
            if not paragraphs:
                heading = soup.select_one('.reader-main h1.title')
                if heading:
                    title = heading.get_text(strip=True)

            content = soup.select_one('.reader-main #content')
            page_paragraphs = [tag.get_text().strip() for tag in content.select('p')] if content else []
            page_paragraphs = [paragraph for paragraph in page_paragraphs if paragraph]
            if not page_paragraphs:
                raise ValueError(f'找不到 07zw.com 的章節內容：{url}')
            paragraphs.extend(page_paragraphs)

            next_link = soup.select_one('.reader-main a#next_url[href]')
            next_url = self._site_link(next_link['href'], page_url) if next_link else None
            next_chapter = self.reader_path.fullmatch(urlsplit(next_url).path) if next_url else None
            if not next_chapter or next_chapter.group(1) != chapter_path:
                chapter = Chapter(chapter_number, title, '\n\n'.join(paragraphs), chapter_url)
                return chapter, next_url if next_chapter else None
            url = next_url

    def fetch_chapter_content(self, chapter_info: dict) -> Chapter:
        chapter, _ = self.fetch_chapter_with_next(chapter_info['url'], chapter_info['number'])
        return chapter


def scrape_novel(novel_url: str, max_workers: int = 10, 
                 progress_callback: Optional[Callable[[int, int, str], None]] = None,
                 auto_pagination: bool = True) -> Novel:
    """
    便利函數：從 URL 爬取小說
    
    Args:
        novel_url: 小說 URL（例如 https://czbooks.net/n/<小說 ID>）
        max_workers: 最大線程數
        progress_callback: 進度回調
        auto_pagination: 是否使用「下一章」連結自動換頁
        
    Returns:
        Novel 物件
    """
    site, novel_id = parse_novel_url(novel_url)
    options = dict(max_workers=max_workers, auto_pagination=auto_pagination)
    if site == '07zw.com':
        scraper = Zw07Scraper(novel_id, novel_url.strip(), **options)
    else:
        scraper = NovelScraper(novel_id, **options)
    return scraper.scrape(progress_callback)


if __name__ == "__main__":
    def print_progress(current, total, message):
        print(f"[{current}/{total}] {message}")
    
    if len(sys.argv) != 2:
        sys.exit("用法: python scraper.py <小說網址>")
    novel = scrape_novel(sys.argv[1], progress_callback=print_progress)
    print(f"\n下載完成: {novel.title}")
    print(f"作者: {novel.author}")
    print(f"章節數: {len(novel.chapters)}")
