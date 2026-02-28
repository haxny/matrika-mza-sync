"""CLI interface for mza-sync."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import Config, MunicipalityConfig, load_config, save_config
from .sync import SyncEngine

DEFAULT_CONFIG = "config.yaml"


def setup_logging(config: Config):
    """Configure logging to file and stderr."""
    log_path = config.log_path
    log_path.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        handlers=[
            logging.FileHandler(str(log_path), encoding="utf-8"),
            logging.StreamHandler(sys.stderr),
        ],
    )


def _resolve_config_path(args) -> Path:
    return Path(getattr(args, "config", DEFAULT_CONFIG))


def _parse_municipality_ids(args) -> list[int] | None:
    ids = getattr(args, "municipality", None)
    if ids:
        return [int(x) for x in ids]
    return None


def cmd_sync(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    muni_ids = _parse_municipality_ids(args)
    limit = getattr(args, "limit", None)
    retry = getattr(args, "retry_errors", False)

    engine = SyncEngine(config)
    try:
        result = engine.sync(muni_ids, limit, retry)
        disc = result["discovery"]
        dl = result["download"]
        print(f"\nDiscovery: {disc['new_books']} new books, {disc['new_pages']} new pages")
        print(f"Download: {dl['downloaded']} downloaded, {dl['errors']} errors, {dl['skipped']} skipped")
        if dl.get("blocked"):
            print(f"BLOCKED: {dl.get('reason', 'unknown')}")
    finally:
        engine.close()


def cmd_check(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    muni_ids = _parse_municipality_ids(args)

    engine = SyncEngine(config)
    try:
        result = engine.check(muni_ids)
        print(f"\nDiscovery: {result['new_books']} new books, {result['new_pages']} new pages")
        print(f"Checked {result['municipalities']} municipalities")

        # Show current status
        status = engine.status()
        stats = status["page_stats"]
        print(f"\nTotal: {stats['total']} pages — "
              f"{stats['done']} done, {stats['pending']} pending, {stats['error']} errors")
    finally:
        engine.close()


def cmd_status(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    muni_id = None
    ids = _parse_municipality_ids(args)
    if ids:
        muni_id = ids[0]

    show_books = getattr(args, "books", False)

    engine = SyncEngine(config)
    try:
        result = engine.status(muni_id, show_books)
        stats = result["page_stats"]

        print(f"\nPages: {stats['total']} total — "
              f"{stats['done']} done, {stats['pending']} pending, {stats['error']} errors")

        if stats['total'] > 0:
            pct = stats['done'] / stats['total'] * 100
            print(f"Progress: {pct:.1f}%")

        if show_books and "books" in result:
            books = result["books"]
            if books:
                print(f"\n{'Municipality':<15} {'Signature':<12} {'Type':<6} {'Years':<12} "
                      f"{'Vill':>4} {'Done':>5} {'Pend':>5} {'Err':>4} {'Total':>6}")
                print("-" * 80)
                for b in books:
                    years = ""
                    if b["year_from"] and b["year_to"]:
                        years = f"{b['year_from']}-{b['year_to']}"
                    elif b["year_from"]:
                        years = str(b["year_from"])
                    vc = b.get("villages_count", 1)
                    vc_str = str(vc) if vc > 1 else ""
                    print(f"{b['municipality_name']:<15} {b['signature']:<12} "
                          f"{b['book_type'] or '?':<6} {years:<12} "
                          f"{vc_str:>4} "
                          f"{b['done']:>5} {b['pending']:>5} {b['errors']:>4} {b['total_pages']:>6}")
    finally:
        engine.close()


def cmd_add(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)

    obec_id = int(args.obec_id)
    name = args.name

    config.municipalities[obec_id] = MunicipalityConfig(obec_id=obec_id, name=name)
    save_config(config, config_path)
    print(f"Added municipality {obec_id} ({name})")


def cmd_priority_download(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    book_id = args.book_id
    page = args.page

    engine = SyncEngine(config)
    try:
        result = engine.download_single_page(book_id, page)
        if result["success"]:
            already = " (already done)" if result.get("already_done") else ""
            print(f"OK: book {book_id} page {page}{already} → {result.get('file_path', '?')}")
        else:
            print(f"FAILED: book {book_id} page {page}: {result.get('error', 'unknown')}")
            sys.exit(1)
    finally:
        engine.close()


def cmd_download(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    limit = getattr(args, "limit", None)
    muni_ids = _parse_municipality_ids(args)

    engine = SyncEngine(config)
    try:
        result = engine.download_pending(muni_ids, limit)
        print(f"\nDownload: {result['downloaded']} downloaded, "
              f"{result['errors']} errors, {result['skipped']} skipped")
        if result.get("blocked"):
            print(f"BLOCKED: {result.get('reason', 'unknown')}")
    finally:
        engine.close()


def cmd_reset_errors(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    from .db import Database
    db = Database(config.db_path)
    try:
        err_count = db.reset_error_pages()
        stuck_count = db.reset_stuck_downloading()
        print(f"Reset {err_count} error pages and {stuck_count} stuck downloads to pending")
        db.log_sync(None, "reset_errors", f"Reset {err_count} errors, {stuck_count} stuck")
    finally:
        db.close()


def cmd_wq_push(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    from .db import Database
    from .workqueue import push_pending
    db = Database(config.db_path)
    try:
        result = push_pending(
            db, args.wq_url, args.wq_key,
            limit=args.limit, book_id=args.book_id,
        )
        print(f"Pushed: {result['created']} created, {result['skipped']} skipped, {result['errors']} errors")
    finally:
        db.close()


def cmd_wq_pull(args):
    config_path = _resolve_config_path(args)
    config = load_config(config_path)
    setup_logging(config)

    from .db import Database
    from .workqueue import pull_completed
    db = Database(config.db_path)
    try:
        result = pull_completed(
            db, args.wq_url, args.wq_key,
            images_dir=Path(config.data_dir),
            limit=args.limit,
        )
        print(f"Pulled: {result['processed']} processed, {result['errors']} errors")
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(
        prog="mza-sync",
        description="Download and sync parish register images from MZA ActaPublica",
    )
    parser.add_argument(
        "-c", "--config", default=DEFAULT_CONFIG,
        help="Path to config.yaml (default: config.yaml)",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # sync
    p_sync = sub.add_parser("sync", help="Discover + download new pages")
    p_sync.add_argument("-m", "--municipality", nargs="*", help="Municipality IDs to sync")
    p_sync.add_argument("--limit", type=int, help="Max pages to download")
    p_sync.add_argument("--retry-errors", action="store_true", help="Retry failed downloads")
    p_sync.set_defaults(func=cmd_sync)

    # check
    p_check = sub.add_parser("check", help="Discover only, report changes")
    p_check.add_argument("-m", "--municipality", nargs="*", help="Municipality IDs to check")
    p_check.set_defaults(func=cmd_check)

    # status
    p_status = sub.add_parser("status", help="Show download progress")
    p_status.add_argument("-m", "--municipality", nargs="*", help="Municipality ID")
    p_status.add_argument("--books", action="store_true", help="Show per-book breakdown")
    p_status.set_defaults(func=cmd_status)

    # add
    p_add = sub.add_parser("add", help="Add municipality to config")
    p_add.add_argument("obec_id", help="Municipality ID (obec_id)")
    p_add.add_argument("name", help="Municipality name")
    p_add.set_defaults(func=cmd_add)

    # download
    p_dl = sub.add_parser("download", help="Download pending pages only")
    p_dl.add_argument("-m", "--municipality", nargs="*", help="Municipality IDs")
    p_dl.add_argument("--limit", type=int, help="Max pages to download")
    p_dl.set_defaults(func=cmd_download)

    # priority-download
    p_pri = sub.add_parser("priority-download", help="Download a single specific page")
    p_pri.add_argument("--book-id", type=int, required=True, help="Book ID")
    p_pri.add_argument("--page", type=int, required=True, help="Page number")
    p_pri.set_defaults(func=cmd_priority_download)

    # reset-errors
    p_reset = sub.add_parser("reset-errors", help="Reset error/stuck pages to pending")
    p_reset.set_defaults(func=cmd_reset_errors)

    # wq-push
    p_wqpush = sub.add_parser("wq-push", help="Push pending pages to workqueue")
    p_wqpush.add_argument("--wq-url", default="http://127.0.0.1:8200", help="Workqueue coordinator URL")
    p_wqpush.add_argument("--wq-key", default="changeme", help="Workqueue admin API key")
    p_wqpush.add_argument("--limit", type=int, help="Max pages to push")
    p_wqpush.add_argument("--book-id", type=int, help="Only push pages from this book")
    p_wqpush.set_defaults(func=cmd_wq_push)

    # wq-pull
    p_wqpull = sub.add_parser("wq-pull", help="Pull completed results from workqueue")
    p_wqpull.add_argument("--wq-url", default="http://127.0.0.1:8200", help="Workqueue coordinator URL")
    p_wqpull.add_argument("--wq-key", default="changeme", help="Workqueue admin API key")
    p_wqpull.add_argument("--limit", type=int, default=100, help="Max results to pull")
    p_wqpull.set_defaults(func=cmd_wq_pull)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
