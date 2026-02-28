"""Orchestration: discovery + download + change detection."""

from __future__ import annotations

import logging
import random
import re
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import List, Optional

from tqdm import tqdm

from .config import Config
from .db import Database
from .downloader import BlockDetectedError, Downloader
from .scraper import Scraper

logger = logging.getLogger("mza_sync")


def _sanitize_dirname(name: str) -> str:
    """Make a safe directory name from signature/description."""
    # Replace problematic chars
    name = re.sub(r'[<>:"/\\|?*]', '_', name)
    name = re.sub(r'\s+', '_', name)
    return name.strip("_.")


def _book_dirname(signature: str, book_type: Optional[str],
                  year_from: Optional[int], year_to: Optional[int]) -> str:
    """Build directory name like 'M4550_N_1886-1912'."""
    parts = [_sanitize_dirname(signature)]
    if book_type:
        parts.append(book_type)
    if year_from and year_to:
        parts.append(f"{year_from}-{year_to}")
    elif year_from:
        parts.append(str(year_from))
    return "_".join(parts)


class SyncEngine:
    def __init__(self, config: Config):
        self.config = config
        self.db = Database(config.db_path)
        self.scraper = Scraper(
            base_url=config.base_url,
            delay=config.delay_discovery,
            timeout=config.timeout,
        )
        self.downloader = Downloader(
            max_retries=config.max_retries,
            timeout=config.timeout,
        )

    def close(self):
        self.db.close()
        self.scraper.close()
        self.downloader.close()

    def _check_backoff(self) -> bool:
        """Check if we should still be backing off from a detected block.
        Returns True if we should skip downloading."""
        last_block = self.db.get_last_block_time()
        if not last_block:
            return False
        try:
            block_dt = datetime.fromisoformat(last_block)
        except (ValueError, TypeError):
            return False
        backoff_until = block_dt + timedelta(hours=self.config.backoff_hours)
        now = datetime.utcnow()
        if now < backoff_until:
            remaining = backoff_until - now
            logger.warning(
                f"Block backoff active — last block at {last_block}, "
                f"resuming in {remaining.seconds // 3600}h {(remaining.seconds % 3600) // 60}m"
            )
            return True
        return False

    def _check_daily_cap(self) -> Optional[int]:
        """Check daily download cap. Returns remaining pages allowed, or None if unlimited."""
        today_count = self.db.get_today_download_count()
        remaining = self.config.daily_page_cap - today_count
        if remaining <= 0:
            logger.warning(
                f"Daily cap reached: {today_count}/{self.config.daily_page_cap} pages today"
            )
            return 0
        logger.info(f"Daily cap: {today_count}/{self.config.daily_page_cap} used, {remaining} remaining")
        return remaining

    def discover(self, municipality_ids: Optional[List[int]] = None) -> dict:
        """Discover books and pages for given municipalities (or all tracked).
        Returns summary dict."""
        if municipality_ids is None:
            municipality_ids = list(self.config.municipalities.keys())

        summary = {"new_books": 0, "new_pages": 0, "municipalities": 0}

        for obec_id in municipality_ids:
            muni = self.config.municipalities.get(obec_id)
            if not muni:
                logger.warning(f"Municipality {obec_id} not in config, skipping")
                continue

            self.db.upsert_municipality(obec_id, muni.name)
            summary["municipalities"] += 1

            try:
                books = self.scraper.list_books(obec_id)
            except Exception as e:
                logger.error(f"Failed to list books for {muni.name} ({obec_id}): {e}")
                self.db.log_sync(obec_id, "error", f"Failed to list books: {e}")
                continue

            for book_info in books:
                try:
                    detail = self.scraper.get_book_pages(
                        book_info.book_id, book_info.detail_url
                    )
                except Exception as e:
                    logger.error(
                        f"Failed to get pages for book {book_info.signature}: {e}"
                    )
                    continue

                page_count = len(detail.jp2_paths)
                is_new = self.db.upsert_book(
                    book_id=book_info.book_id,
                    municipality_id=obec_id,
                    signature=book_info.signature,
                    book_type=book_info.book_type,
                    year_from=book_info.year_from,
                    year_to=book_info.year_to,
                    parish=book_info.parish,
                    page_count=page_count,
                    villages_count=book_info.villages_count,
                    detail_url=book_info.detail_url,
                )
                if is_new:
                    summary["new_books"] += 1

                # Register pages (with DZI source URLs)
                for i, jp2_path in enumerate(detail.jp2_paths):
                    dzi_url = detail.dzi_urls[i] if i < len(detail.dzi_urls) else None
                    if self.db.upsert_page(book_info.book_id, i + 1, jp2_path, dzi_url):
                        summary["new_pages"] += 1

            self.db.log_sync(
                obec_id, "discover",
                f"Found {len(books)} books for {muni.name}",
            )

        logger.info(
            f"Discovery done: {summary['new_books']} new books, "
            f"{summary['new_pages']} new pages across {summary['municipalities']} municipalities"
        )
        return summary

    def download_pending(
        self,
        municipality_ids: Optional[List[int]] = None,
        limit: Optional[int] = None,
        retry_errors: bool = False,
    ) -> dict:
        """Download pending (and optionally errored) pages.

        Respects daily page cap, per-page delays with jitter, and block detection.
        Aborts early if consecutive connection errors suggest an IP block.
        """
        # Check if we're in backoff from a previous block
        if self._check_backoff():
            return {"downloaded": 0, "errors": 0, "skipped": 0, "total": 0,
                    "blocked": True, "reason": "backoff active"}

        # Check daily cap
        cap_remaining = self._check_daily_cap()
        if cap_remaining == 0:
            return {"downloaded": 0, "errors": 0, "skipped": 0, "total": 0,
                    "blocked": False, "reason": "daily cap reached"}

        # Get pending pages
        if municipality_ids:
            pending = []
            for obec_id in municipality_ids:
                books = self.db.get_books(obec_id)
                for book in books:
                    pending.extend(self.db.get_pending_pages(book.id))
        else:
            pending = self.db.get_pending_pages()

        if retry_errors and not municipality_ids:
            error_pages = self.db.get_error_pages()
            # Reset error pages to pending for retry
            for page in error_pages:
                if page not in pending:
                    pending.append(page)

        # Apply daily cap and explicit limit
        effective_limit = cap_remaining
        if limit:
            effective_limit = min(effective_limit, limit)
        pending = pending[:effective_limit]

        summary = {"downloaded": 0, "errors": 0, "skipped": 0, "total": len(pending),
                   "blocked": False, "reason": None}

        if not pending:
            logger.info("No pending pages to download")
            return summary

        logger.info(
            f"Downloading up to {len(pending)} pages "
            f"(cap: {cap_remaining} remaining, delay: {self.config.delay_per_page}s ± {self.config.delay_jitter}s)"
        )

        # Pre-fetch book info for directory naming
        book_cache = {}
        consecutive_errors = 0

        for page in tqdm(pending, desc="Downloading", unit="page"):
            if page.book_id not in book_cache:
                book_cache[page.book_id] = self.db.get_book(page.book_id)

            book = book_cache[page.book_id]
            if not book:
                logger.error(f"Book {page.book_id} not found in DB")
                summary["errors"] += 1
                continue

            # Get municipality name
            muni_name = "unknown"
            muni = self.config.municipalities.get(book.municipality_id)
            if muni:
                muni_name = _sanitize_dirname(muni.name)

            # Build output path
            book_dir = _book_dirname(
                book.signature, book.book_type, book.year_from, book.year_to
            )
            output_path = (
                Path(self.config.images_dir)
                / muni_name
                / book_dir
                / f"page_{page.page_number:03d}.jpg"
            )

            # Skip if already downloaded
            if output_path.exists() and page.status == "done":
                summary["skipped"] += 1
                continue

            # Per-page delay with random jitter
            page_delay = self.config.delay_per_page + random.uniform(0, self.config.delay_jitter)
            if summary["downloaded"] > 0 or summary["errors"] > 0:
                logger.debug(f"Waiting {page_delay:.1f}s before next page...")
                time.sleep(page_delay)

            # Mark as downloading
            self.db.update_page_status(page.book_id, page.page_number, "downloading")

            try:
                result = self.downloader.download_page(page.jp2_path, output_path)
            except BlockDetectedError as e:
                # MZA has blocked us — abort immediately
                self.db.update_page_status(
                    page.book_id, page.page_number, "error",
                    error_msg=str(e),
                )
                summary["errors"] += 1
                summary["blocked"] = True
                summary["reason"] = str(e)
                self.db.log_sync(
                    None, "block_detected",
                    f"Block detected after {summary['downloaded']} pages: {e}",
                )
                logger.error(
                    f"BLOCK DETECTED — MZA appears to have blocked our IP. "
                    f"Aborting download. Will retry after {self.config.backoff_hours}h. Error: {e}"
                )
                break

            if result.success:
                self.db.update_page_status(
                    page.book_id, page.page_number, "done",
                    file_path=result.file_path,
                    sha256=result.sha256,
                    width=result.width,
                    height=result.height,
                )
                summary["downloaded"] += 1
                consecutive_errors = 0
            else:
                self.db.update_page_status(
                    page.book_id, page.page_number, "error",
                    error_msg=result.error,
                )
                summary["errors"] += 1
                consecutive_errors += 1
                logger.warning(
                    f"Failed: book {book.signature} page {page.page_number}: {result.error}"
                )

                # Check for consecutive error threshold
                if consecutive_errors >= self.config.consecutive_error_threshold:
                    summary["blocked"] = True
                    summary["reason"] = (
                        f"{consecutive_errors} consecutive errors — possible block"
                    )
                    self.db.log_sync(
                        None, "block_detected",
                        f"{consecutive_errors} consecutive errors after "
                        f"{summary['downloaded']} pages — aborting",
                    )
                    logger.error(
                        f"BLOCK DETECTED — {consecutive_errors} consecutive errors. "
                        f"Aborting download. Will retry after {self.config.backoff_hours}h."
                    )
                    break

        self.db.log_sync(
            None, "download",
            f"Downloaded {summary['downloaded']}, errors {summary['errors']}",
        )
        return summary

    def sync(
        self,
        municipality_ids: Optional[List[int]] = None,
        limit: Optional[int] = None,
        retry_errors: bool = False,
    ) -> dict:
        """Full sync: discover + download."""
        disc = self.discover(municipality_ids)
        dl = self.download_pending(municipality_ids, limit, retry_errors)
        return {"discovery": disc, "download": dl}

    def download_single_page(self, book_id: int, page_number: int) -> dict:
        """Download a single specific page with priority.

        If the book/page is not yet in DB, runs discovery for its municipality first.
        Returns result dict with keys: success, file_path, error.
        """
        result = {"success": False, "book_id": book_id, "page_number": page_number}

        # Check backoff — even priority downloads respect the block
        if self._check_backoff():
            result["error"] = "Block backoff active — try again later"
            return result

        # Look up the page in DB
        page = self.db.get_page(book_id, page_number)

        if page is None:
            # Page not in DB — try discovery for the book's municipality
            book = self.db.get_book(book_id)
            if book:
                logger.info(f"Page {page_number} of book {book_id} not in DB, running discovery for municipality {book.municipality_id}")
                self.discover([book.municipality_id])
                page = self.db.get_page(book_id, page_number)
            else:
                result["error"] = f"Book {book_id} not found in database"
                return result

        if page is None:
            result["error"] = f"Page {page_number} not found for book {book_id} after discovery"
            return result

        # Already downloaded?
        if page.status == "done" and page.file_path:
            result["success"] = True
            result["file_path"] = page.file_path
            result["already_done"] = True
            logger.info(f"Page {page_number} of book {book_id} already downloaded")
            return result

        # Build output path (same logic as download_pending)
        book = self.db.get_book(book_id)
        if not book:
            result["error"] = f"Book {book_id} not found"
            return result

        muni_name = "unknown"
        muni = self.config.municipalities.get(book.municipality_id)
        if muni:
            muni_name = _sanitize_dirname(muni.name)

        book_dir = _book_dirname(
            book.signature, book.book_type, book.year_from, book.year_to
        )
        output_path = (
            Path(self.config.images_dir)
            / muni_name
            / book_dir
            / f"page_{page.page_number:03d}.jpg"
        )

        # Mark as downloading
        self.db.update_page_status(page.book_id, page.page_number, "downloading")

        try:
            dl_result = self.downloader.download_page(page.jp2_path, output_path)
        except BlockDetectedError as e:
            self.db.update_page_status(
                page.book_id, page.page_number, "error",
                error_msg=str(e),
            )
            self.db.log_sync(
                book.municipality_id, "block_detected",
                f"Block during priority download of book {book.signature} page {page_number}: {e}",
            )
            result["error"] = f"Block detected: {e}"
            return result

        if dl_result.success:
            self.db.update_page_status(
                page.book_id, page.page_number, "done",
                file_path=dl_result.file_path,
                sha256=dl_result.sha256,
                width=dl_result.width,
                height=dl_result.height,
            )
            result["success"] = True
            result["file_path"] = dl_result.file_path
            logger.info(f"Priority download done: book {book_id} page {page_number}")
        else:
            self.db.update_page_status(
                page.book_id, page.page_number, "error",
                error_msg=dl_result.error,
            )
            result["error"] = dl_result.error
            logger.warning(f"Priority download failed: book {book_id} page {page_number}: {dl_result.error}")

        self.db.log_sync(
            book.municipality_id, "priority_download",
            f"Book {book.signature} page {page_number}: {'OK' if result['success'] else result.get('error', 'failed')}",
        )
        return result

    def check(self, municipality_ids: Optional[List[int]] = None) -> dict:
        """Discover only, report changes without downloading."""
        return self.discover(municipality_ids)

    def status(self, municipality_id: Optional[int] = None, show_books: bool = False) -> dict:
        """Get current status."""
        stats = self.db.get_page_stats(municipality_id)
        result = {"page_stats": stats}
        if show_books:
            result["books"] = self.db.get_book_stats(municipality_id)
        return result
