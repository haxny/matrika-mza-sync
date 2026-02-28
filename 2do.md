# MZA-Sync TODO

## 1. Open-source release on GitHub

### Prepare for public repo
- [ ] Clean up code for public consumption (docstrings, README for external users)
- [ ] Remove hardcoded municipality list from config.yaml (ship with example config)
- [ ] Add `config.yaml.example` with 1-2 sample municipalities
- [ ] Add LICENSE (MIT or Apache 2.0?)
- [ ] Add `.gitignore` (mza_data/, *.pyc, lookup_*.json, etc.)
- [ ] Strip any personal paths from code (NAS-specific stuff → docs only)
- [ ] Add `setup.py` or `pyproject.toml` for pip install
- [ ] GitHub repo under g.book.cz org or personal? Decide namespace
- [ ] Write user-facing README: what it does, install, quick start, adding municipalities
- [ ] CI: basic linting (ruff/flake8), maybe a mock test

### Publish on g.book.cz
- [ ] Landing page / blog post explaining the tool
- [ ] Link to GitHub repo
- [ ] Instructions for users to download their own parishes


## 2. Image browser / crowdsource transcription platform

### Core idea
Web app that lets users browse downloaded matrika page images, view OCR results,
and provide corrections/transcriptions. Think: combination of image viewer +
collaborative annotation tool.

### Features
- **Image viewer** with zoom/pan (OpenSeadragon or similar — we already use DZI!)
  - Could serve the original DZI tiles directly, or re-tile our JPEGs
  - Link to original MZA source page for each image
- **OCR/HTR text overlay** — show machine-read text alongside the image
  - Side-by-side or overlay mode
  - Highlight confidence levels (low-confidence words in color)
- **User transcription/correction UI**
  - Click on a region → edit the text
  - Track who contributed what (user accounts or anonymous?)
  - Version history of corrections
  - Keyboard shortcuts for common diacritics (ř, ž, š, etc.)
- **Structured data extraction** (future)
  - Birth: date, name, parents, godparents, village
  - Marriage: date, groom, bride, witnesses
  - Death: date, name, age, cause, village
  - Form-based entry for structured fields
- **Search** across transcribed content
- **Progress tracking** — which pages are transcribed, which need review

### Technology options to evaluate
- **Image serving:** OpenSeadragon (JS, already DZI-native), Leaflet, or IIIF viewer
- **Backend:** Python (FastAPI or Django) — stays consistent with mza-sync
- **Database:** PostgreSQL (structured records) + existing SQLite (sync state)
- **OCR/HTR engine:** Transkribus (free tier?), Kraken, Tesseract (baseline),
  or custom model trained on our data
- **Crowdsource platforms to study:**
  - FamilySearch Indexing — gold standard for genealogy crowdsourcing
  - Transkribus — has built-in crowdsource features
  - FromThePage — open-source transcription platform (Ruby)
  - Zooniverse — general crowdsource science platform
  - Recogito — annotation platform for historical documents
- **Hosting:** NAS (nasx) for internal use, or VPS/cloud for public access via g.book.cz

### OCR/HTR training pipeline
- [ ] Research HTR models suitable for Czech handwritten historical text
  - Kurrent/Fraktur (German) for older records
  - Czech cursive for newer records (post ~1784)
  - Latin for church records
- [ ] Build training dataset from user corrections (export as ground truth)
- [ ] Writer-period grouping: books with overlapping years from same parish
  share handwriting → group for model fine-tuning
- [ ] Evaluate Transkribus (free HTR models for Central European handwriting)

### Architecture sketch
```
g.book.cz/matrika/
├── browse/              # Municipality → Book → Page browser
├── view/{page_id}       # Full image viewer + OCR text + edit UI
├── api/
│   ├── pages/           # Page metadata, OCR text, corrections
│   ├── search/          # Full-text search across transcriptions
│   └── export/          # GEDCOM, CSV export of structured data
└── admin/
    ├── import/          # Import new pages from mza-sync DB
    └── ocr/             # Trigger OCR runs, review results
```

### Milestones
1. **v0.1** — Static image browser (OpenSeadragon + page list from DB)
2. **v0.2** — Add OCR baseline (Tesseract or Transkribus API)
3. **v0.3** — User corrections UI (text editing, save to DB)
4. **v0.4** — Structured data extraction (birth/marriage/death forms)
5. **v0.5** — Search + export
6. **v1.0** — Public launch on g.book.cz with user accounts


## 3. Misc improvements to mza-sync

- [ ] Add `--dry-run` flag to sync (show what would be downloaded without downloading)
- [ ] Parallel downloads (2-3 concurrent, respect server load)
- [ ] Email/notification when sync completes or encounters errors
- [ ] Periodic cron job for re-checking (new books added by archivists)
- [ ] Support other Moravian archives (SOkA Vsetín, SOkA Kroměříž, etc.)
- [ ] Support ZAO (Zemský archiv v Opavě) — different website, same concept
