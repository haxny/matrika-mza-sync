"""MZA-sync ↔ Workqueue integration: push pending pages, pull completed results."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Optional

import requests

from .db import Database

logger = logging.getLogger("mza_sync")


def push_pending(
    db: Database,
    wq_url: str,
    wq_api_key: str,
    limit: Optional[int] = None,
    book_id: Optional[int] = None,
) -> dict:
    """Push pending MZA pages to workqueue as tasks.

    Returns {created, skipped, errors}.
    """
    pages = db.get_pending_pages(book_id=book_id, limit=limit)
    if not pages:
        return {"created": 0, "skipped": 0, "errors": 0}

    tasks = []
    for p in pages:
        book = db.get_book(p.book_id)
        if not book:
            continue

        # Build output path matching mza-sync's convention
        # e.g. mza_data/images/Municipality-id/bookid_type_years/page_NNN.jpg
        muni = db.conn.execute(
            "SELECT name FROM municipalities WHERE obec_id=?",
            (book.municipality_id,),
        ).fetchone()
        muni_name = muni[0] if muni else str(book.municipality_id)
        muni_dir = f"{muni_name}-{book.municipality_id}"
        years = ""
        if book.year_from and book.year_to:
            years = f"{book.year_from}-{book.year_to}"
        elif book.year_from:
            years = str(book.year_from)
        book_dir = f"{book.id}_{book.book_type or 'mixed'}_{years}"
        output_path = f"images/{muni_dir}/{book_dir}/page_{p.page_number:03d}.jpg"

        tasks.append({
            "task_type": "mza",
            "payload": {
                "jp2_path": p.jp2_path,
                "dzi_url": p.dzi_url,
                "output_path": output_path,
                "book_id": p.book_id,
                "page_number": p.page_number,
                "domain": "www.mza.cz",
            },
            "priority": 0,
            "source": "mza",
            "source_ref": f"{p.book_id}:{p.page_number}",
        })

    # Send in batches of 200
    created = 0
    skipped = 0
    errors = 0
    batch_size = 200

    for i in range(0, len(tasks), batch_size):
        batch = tasks[i:i + batch_size]
        try:
            resp = requests.post(
                f"{wq_url}/api/tasks/bulk",
                json=batch,
                headers={"X-API-Key": wq_api_key},
                timeout=30,
            )
            resp.raise_for_status()
            result = resp.json()
            created += result.get("created", 0)
            skipped += result.get("skipped", 0)
        except requests.RequestException as e:
            logger.error("Failed to push batch %d-%d: %s", i, i + len(batch), e)
            errors += len(batch)

    logger.info("Pushed to workqueue: %d created, %d skipped, %d errors", created, skipped, errors)
    return {"created": created, "skipped": skipped, "errors": errors}


def pull_completed(
    db: Database,
    wq_url: str,
    wq_api_key: str,
    images_dir: Path,
    limit: int = 100,
) -> dict:
    """Pull completed MZA tasks from workqueue, update mza DB.

    For tasks where the coordinator placed files directly (upload_dir = mza_data),
    we just need to update the DB status. Otherwise, download the file.

    Returns {processed, errors}.
    """
    try:
        resp = requests.get(
            f"{wq_url}/api/completed",
            params={"source": "mza", "limit": limit},
            headers={"X-API-Key": wq_api_key},
            timeout=30,
        )
        resp.raise_for_status()
        tasks = resp.json()
    except requests.RequestException as e:
        logger.error("Failed to pull completed tasks: %s", e)
        return {"processed": 0, "errors": 1}

    processed = 0
    errors = 0

    for t in tasks:
        source_ref = t.get("source_ref", "")
        if ":" not in source_ref:
            continue
        book_id, page_number = source_ref.split(":", 1)
        book_id = int(book_id)
        page_number = int(page_number)

        result = t.get("result", {}) or {}
        file_path = t.get("result_file_path")

        if file_path:
            # File was placed by coordinator — check it exists
            fp = Path(file_path)
            if not fp.exists():
                # Try relative to images_dir
                payload = t.get("payload", {})
                rel = payload.get("output_path", "")
                fp = images_dir / rel
            if fp.exists():
                db.update_page_status(
                    book_id, page_number, "done",
                    file_path=str(fp),
                    sha256=result.get("sha256"),
                    width=result.get("width"),
                    height=result.get("height"),
                )
                processed += 1
            else:
                logger.warning("File not found for task %d: %s", t["id"], file_path)
                errors += 1
        else:
            errors += 1

    logger.info("Pulled from workqueue: %d processed, %d errors", processed, errors)
    return {"processed": processed, "errors": errors}
