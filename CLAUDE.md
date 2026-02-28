# MZA Matrika Downloader

## Project overview
Python CLI tool that downloads parish register (matrika) images from MZA ActaPublica (www.mza.cz/actapublica/) via DZI tile stitching. Runs on Synology NAS at `/volume3/py/mza-sync/`.

## Key files
- `mza_sync/cli.py` — argparse CLI entry point
- `mza_sync/config.py` — YAML config loader
- `mza_sync/db.py` — SQLite schema + CRUD (municipalities, books, pages, sync_log)
- `mza_sync/scraper.py` — HTML table parser + CreateSeadragon JS extractor
- `mza_sync/downloader.py` — DZI tile download + Pillow stitching (JPEG q=100)
- `mza_sync/sync.py` — orchestration (discover + download + change detection)
- `config.yaml` — tracked municipalities and settings
- `run_sync.sh` — NAS wrapper script, downloads all municipalities in priority order

## NAS deployment
- Path: `/volume3/py/mza-sync/` (Synology share `//nasx/py/`)
- SSH: `ssh root@nasx`
- Python 3.8 on NAS — code must stay compatible (uses `from __future__ import annotations`)
- Deploy changes: `tar czf - --exclude='__pycache__' --exclude='mza_data' mza_sync/ | ssh root@nasx "cd /volume3/py/mza-sync && tar xzf -"`

## Important technical constraints
- MZA IIP server blocks FIF+CVT (403) — MUST use DZI tile stitching
- Referer header required for all IIP requests
- Municipality search API: `GET /actapublica/ajax/matrika/autocomplete_obec?term=...` → JSON
- DZI max level = `ceil(log2(max(w,h)))` (NOT +1)
- JPEG quality=100, subsampling=0 — do not reduce quality
- Pages stored with `dzi_url` column for future source URL reference
