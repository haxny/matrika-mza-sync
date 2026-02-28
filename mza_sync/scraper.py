"""HTML parsing for municipality listings and book detail JS extraction."""

from __future__ import annotations

import re
import logging
import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger("mza_sync")


@dataclass
class BookInfo:
    """Parsed book metadata from municipality listing."""
    book_id: int
    signature: str
    book_type: Optional[str]  # N, O, Z, mixed, index
    year_from: Optional[int]
    year_to: Optional[int]
    parish: Optional[str]
    page_count: int
    villages_count: int
    detail_url: str


@dataclass
class BookDetail:
    """Parsed book detail with page JP2 paths."""
    book_id: int
    jp2_paths: List[str] = field(default_factory=list)
    dzi_urls: List[str] = field(default_factory=list)


def _has_year(text: Optional[str]) -> bool:
    """Check if text contains an actual year (4-digit number), not just dashes."""
    return bool(text and re.search(r'\d{4}', text))


def _classify_book_type(
    birth_years: Optional[str],
    marriage_years: Optional[str],
    death_years: Optional[str],
) -> Optional[str]:
    """Classify book type from the three year-range columns."""
    has_n = _has_year(birth_years)
    has_o = _has_year(marriage_years)
    has_z = _has_year(death_years)

    types = []
    if has_n:
        types.append("N")
    if has_o:
        types.append("O")
    if has_z:
        types.append("Z")

    if len(types) == 0:
        return "index"
    if len(types) == 1:
        return types[0]
    return "mixed"


def _parse_years(text: str) -> Tuple[Optional[int], Optional[int]]:
    """Extract year range from text like '1786 - 1835'."""
    if not text or text.strip() == "-":
        return None, None
    m = re.search(r'(\d{4})\s*[-–]\s*(\d{4})', text)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.search(r'(\d{4})', text)
    if m:
        return int(m.group(1)), None
    return None, None


def _overall_year_range(
    birth_text: str, marriage_text: str, death_text: str
) -> Tuple[Optional[int], Optional[int]]:
    """Get the widest year range across all three type columns."""
    all_years = []
    for text in (birth_text, marriage_text, death_text):
        y1, y2 = _parse_years(text)
        if y1:
            all_years.append(y1)
        if y2:
            all_years.append(y2)
    if not all_years:
        return None, None
    return min(all_years), max(all_years)


class Scraper:
    def __init__(self, base_url: str, delay: float = 1.5, timeout: int = 30):
        self.base_url = base_url.rstrip("/")
        self.delay = delay
        self.client = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={
                "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
                "Accept": "text/html,application/xhtml+xml,application/json,*/*",
                "Accept-Language": "cs,en;q=0.5",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": f"{base_url}/matrika/hledani",
            },
        )

    def close(self):
        self.client.close()

    def _get(self, url: str) -> str:
        """GET with polite delay."""
        time.sleep(self.delay)
        resp = self.client.get(url)
        resp.raise_for_status()
        return resp.text

    def list_books(self, obec_id: int) -> List[BookInfo]:
        """Scrape municipality listing page for books.

        Table columns (0-indexed):
        0: Číslo knihy (book number / signature)
        1: Původce + typ původce (parish + church type)
        2: Narození od-do (birth year range)
        3: Oddaní od-do (marriage year range)
        4: Zemřelí od-do (death year range)
        5: Obce (number of villages in this book)
        6: Počet snímků (page count)
        7: Link (Zobrazit)
        """
        url = f"{self.base_url}/matrika/hledani?typ=obec&obec_id={obec_id}"
        logger.info(f"Listing books for obec_id={obec_id}: {url}")
        html = self._get(url)
        soup = BeautifulSoup(html, "lxml")

        books = []
        # Find table containing detail links
        table = None
        for t in soup.find_all("table"):
            if t.find("a", href=re.compile(r"/matrika/detail/\d+")):
                table = t
                break

        if not table:
            logger.warning(f"No book table found for obec_id={obec_id}")
            return books

        rows = table.find_all("tr")
        for row in rows:
            link = row.find("a", href=re.compile(r"/matrika/detail/(\d+)"))
            if not link:
                continue

            href = link["href"]
            m = re.search(r"/matrika/detail/(\d+)", href)
            if not m:
                continue
            book_id = int(m.group(1))

            # Build full detail URL
            if href.startswith("http"):
                detail_url = href
            else:
                detail_url = f"https://www.mza.cz{href}"

            cells = row.find_all("td")
            if len(cells) < 7:
                continue

            # Extract text, stripping child elements' text appropriately
            signature = cells[0].get_text(strip=True)
            parish = cells[1].get_text(" ", strip=True)

            # Year columns — get first text line (year range), ignore index info
            birth_text = cells[2].get_text(" ", strip=True)
            marriage_text = cells[3].get_text(" ", strip=True)
            death_text = cells[4].get_text(" ", strip=True)

            villages_text = cells[5].get_text(strip=True)
            pages_text = cells[6].get_text(strip=True)

            book_type = _classify_book_type(birth_text, marriage_text, death_text)
            year_from, year_to = _overall_year_range(birth_text, marriage_text, death_text)

            try:
                page_count = int(pages_text)
            except ValueError:
                page_count = 0

            try:
                villages_count = int(villages_text)
            except ValueError:
                villages_count = 1

            books.append(BookInfo(
                book_id=book_id,
                signature=signature,
                book_type=book_type,
                year_from=year_from,
                year_to=year_to,
                parish=parish,
                page_count=page_count,
                villages_count=villages_count,
                detail_url=detail_url,
            ))

        logger.info(f"Found {len(books)} books for obec_id={obec_id}")
        return books

    def get_book_pages(self, book_id: int, detail_url: str) -> BookDetail:
        """Parse book detail page to extract JP2 paths from CreateSeadragon JS call.

        CreateSeadragon takes 2 arrays:
        1. DZI URLs: ["https://.../iipsrv.fcgi?Deepzoom=/srv/.../file.jp2.dzi", ...]
        2. JP2 names: ["file.jp2", ...]
        """
        logger.info(f"Getting pages for book {book_id}: {detail_url}")
        html = self._get(detail_url)

        result = BookDetail(book_id=book_id)

        # Match CreateSeadragon([dzi_urls], [jp2_names])  or  CreateSeadragon([dzi_urls], [jp2_names], ...)
        m = re.search(
            r'CreateSeadragon\s*\(\s*\[([^\]]*)\]\s*,\s*\[([^\]]*)\]',
            html,
            re.DOTALL,
        )
        if not m:
            logger.warning(f"No CreateSeadragon found for book {book_id}")
            return result

        # Parse DZI URLs (first array), unescape JS forward slashes
        dzi_raw = m.group(1)
        dzi_urls = re.findall(r'"([^"]+)"', dzi_raw)
        if not dzi_urls:
            dzi_urls = re.findall(r"'([^']+)'", dzi_raw)
        # Unescape \/ to / (JS string escaping)
        dzi_urls = [u.replace("\\/", "/") for u in dzi_urls]
        result.dzi_urls = dzi_urls

        # Extract FIF paths from DZI URLs for CVT download
        # DZI URL: https://www.mza.cz/iipsrv/iipsrv.fcgi?Deepzoom=/srv/.../file.jp2.dzi
        # FIF path: /srv/.../file.jp2  (remove trailing .dzi)
        jp2_paths = []
        for dzi_url in dzi_urls:
            m2 = re.search(r'Deepzoom=(.+?)\.dzi', dzi_url)
            if m2:
                jp2_paths.append(m2.group(1))
            else:
                # Fallback: use the JP2 name from second array
                pass

        if not jp2_paths:
            # Parse JP2 names (second array) and try to construct paths
            jp2_raw = m.group(2)
            jp2_names = re.findall(r'"([^"]+)"', jp2_raw)
            if not jp2_names:
                jp2_names = re.findall(r"'([^']+)'", jp2_raw)
            # Without the full path, we can't do CVT — store names for now
            jp2_paths = jp2_names

        result.jp2_paths = jp2_paths

        logger.info(f"Book {book_id}: {len(jp2_paths)} pages found")
        return result
