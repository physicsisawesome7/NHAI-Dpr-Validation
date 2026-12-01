---
name: gad-section-extractor
description: Find, segment, crop, and classify CAD-exported NHAI Highway engineering PDFs — Typical Cross Sections (TCS), Plan & Profile, Road Furniture / Signage, Bridge / VUP / LVUP / Culvert GADs, and ROB/RUB GADs — into elevations, cross-sections, plans, profiles, crust tables, chainage schedules, bore logs, notes, key plans, signature and title blocks with exact PDF-point boxes and vector text. Works fully offline.
---

# Highway CAD & GAD Section Extractor

Turns one or more pages of a CAD-exported NHAI Highway drawing PDF (TCS, Plan & Profile, Road Furniture, Highway Structure GAD, or ROB/RUB GAD) into a list of labelled sections, each with a bounding box, class, title, `part`, `stage` / TCS variant, cropped PNG, and aligned vector text lines. A deterministic PyMuPDF + geometry script handles the extraction from vector lines, AutoCAD SHX annotations, and frames; an optional review pass refines boxes with `edits.json`.

## Why it works this way

Highway CAD sheets plotted from AutoCAD / Civil 3D / ZWCAD already store exact text positions, AutoCAD SHX text annotations, and vector frame lines. Reading them directly avoids blurry downscaled A3/A0 Vision OCR errors on small dimensions (like `1.50 m` paved shoulders, `40 mm BC`, or `CH: 12+500`). The script deliberately over-splits rather than missing sections so crops can be merged or fed directly to downstream DPR validation.

## Setup (once)

Python 3.9+ with `pymupdf`, `numpy`, `scipy`, `Pillow` (already installed in `.venv`).

## Steps

`S` below is this skill's `scripts/` folder.

1. **Propose sections (single page or multi-page booklet).**
   Single sheet (e.g., page `2` of a TCS booklet):
   ```
   python S/run.py SHEET.pdf OUT --page 2
   ```
   Multi-page range or entire booklet (writes `OUT/p001/`, `OUT/p002/`, ...):
   ```
   python S/run.py BOOKLET.pdf OUT --pages 1-5
   python S/run.py BOOKLET.pdf OUT --all-pages
   ```
   It writes `sections.json` (proposals), `sections.md` (plain-text summary table), `overlay.png`, `tiles/`, `crops/S##.png`, `text_lines.jsonl`, and `remarks.json`.

2. **Review (optional when doing human/LLM-refined cropping).**
   Read `references/review.md` and `references/taxonomy.md`. Merge split pieces (`from`), trim boxes (`set`), drop heading-only strips, and classify using NHAI highway classes (`view_cross_section`, `view_profile`, `view_plan`, `view_elevation`, `table`, `notes`, `title_block`, `signature_block`). Save `OUT/edits.json` per `references/schema.md`.

3. **Apply edits.**
   ```
   python S/apply_edits.py SHEET.pdf OUT/sections.json OUT/edits.json OUT/final --page 2
   ```
   Checks nesting, heading-only fragments, title-block placement, and approval/signature rows; emits clean `OUT/final/sections.json` and crisp `OUT/final/crops/S##.png`.

4. **Downstream DPR Validation use.**
   Pass each section crop (`crops/S##.png`) + its exact vector text lines (`text_lines.jsonl` filtered by `section`) to the Vision/Validation pipeline so carriageway widths, shoulder widths, crust thicknesses, curve parameters, and bridge/VUP clearances are verified against Schedules A–D and IRC / MoRTH standards.

## Limits

- Needs vector CAD PDFs with text/vector lines. Scanned raster-only PDFs return little — fall back to Vision OCR on full-page renders if `text_lines.jsonl` is empty.
- Multi-page booklets often have a cover sheet on `--page 0`; start CAD extraction from `--page 1` or use `--pages 1-N`.
- Boxes are in display PDF points, origin top-left (`bbox_px = bbox * image_scale`).
