# MZA Matrika Downloader (mza-sync)

Downloads and syncs parish register (matrika) page images from the Moravian Land Archive (MZA) at `www.mza.cz/actapublica/`.

## Locations

- **NAS (production):** `/volume3/py/mza-sync/` — share `smb://nasx/py/mza-sync/`
- **Local (dev):** `/Users/jirislovacek/projects/genealogy/mza-sync/`
- **Claude Code session:** run from `/Users/jirislovacek/projects/genealogy/mza-sync/`

## Quick Reference

### Check progress
```bash
ssh root@nasx "cd /volume3/py/mza-sync && python3 -m mza_sync.cli status --books"
```

### If download stopped (NAS reboot, etc.) — restart
```bash
ssh root@nasx "nohup /volume3/py/mza-sync/run_sync.sh >> /volume3/py/mza-sync/mza_data/sync_all.log 2>&1 &"
```

### Retry failed pages
```bash
ssh root@nasx "cd /volume3/py/mza-sync && python3 -m mza_sync.cli sync --retry-errors"
```

### Add a new municipality

**Step 1** — Find the `obec_id`:
```bash
curl "https://www.mza.cz/actapublica/ajax/matrika/autocomplete_obec?term=Fryšták"
# Returns JSON: [{"id":"1234","value":"Fryšták, obec: ..., okres: ...","label":"..."}]
```

**Step 2** — Add to config:
```bash
ssh root@nasx "cd /volume3/py/mza-sync && python3 -m mza_sync.cli add 1234 'Frystak'"
```

**Step 3** — Discover books:
```bash
ssh root@nasx "cd /volume3/py/mza-sync && python3 -m mza_sync.cli check -m 1234"
```

**Step 4** — Download:
```bash
ssh root@nasx "cd /volume3/py/mza-sync && nohup python3 -m mza_sync.cli download -m 1234 >> mza_data/sync_all.log 2>&1 &"
```

### View the log
```bash
ssh root@nasx "tail -20 /volume3/py/mza-sync/mza_data/sync_all.log"
```

### Browse downloaded images
Finder: `smb://nasx/py/mza-sync/mza_data/images/`

## CLI Commands

```
python3 -m mza_sync.cli check [-m ID ...]           # Discover only, report changes
python3 -m mza_sync.cli sync [-m ID ...]             # Discover + download
python3 -m mza_sync.cli download [-m ID] [--limit N] # Download pending pages only
python3 -m mza_sync.cli status [-m ID] [--books]     # Show progress
python3 -m mza_sync.cli add ID "Name"                # Add municipality to config
python3 -m mza_sync.cli sync --retry-errors          # Retry failed downloads
```

## Currently tracked municipalities

| obec_id | Name | Pages | Notes |
|---------|------|-------|-------|
| 2635 | Zlín | 2,362 | Includes Příluky, Želechovice nad Dřevnicí |
| 1865 | Vizovice | ~3,500 | |
| 2990 | Vizovice-2 | 414 | Additional books |
| 842 | Luhačovice | ~3,800 | Includes Pozlovice |
| 2610 | Šumice | ~2,200 | Includes Újezdec u Luhačovic |

## Deploying code changes to NAS

After editing locally:
```bash
cd /Users/jirislovacek/projects/genealogy/mza-sync
tar czf - --exclude='__pycache__' --exclude='mza_data' mza_sync/ requirements.txt config.yaml run_sync.sh | ssh root@nasx "cd /volume3/py/mza-sync && tar xzf -"
```

## Technical notes

- MZA IIP server blocks CVT (direct JPEG) — uses DZI tile stitching instead
- JPEG saved at quality=100, subsampling=0 for near-lossless output
- ~25 seconds per page (~130 tiles per image)
- Typical image resolution: ~3200×2600 px
- NAS runs Python 3.8 — code uses `from __future__ import annotations` for compatibility
- Municipality search API: `https://www.mza.cz/actapublica/ajax/matrika/autocomplete_obec?term=...`
