# Technical Architecture, Validation Logic & Performance Assessment

**System:** NHAI DPR Automated Validation & Evidence Desk  
**Repository Root:** `NHAI-Dpr-Validation`  

---

## 1. End-to-End System Architecture

The platform separates **format-specific ingestion**, **dual Qdrant vector indexing**, **deterministic + Dual-KB validation**, and **human-in-the-loop Officer review** inside a multi-project FastAPI backend and zero-build web UI.

```mermaid
flowchart TD
    UI["Officer Appraisal Web UI (web/index.html, app.js, validation.js)"]
    API["FastAPI Backend Server (src/api/server.py)"]
    ING["Multi-Modal Ingestion Pipeline (src/dpr_ingest/ingest.py)"]
    DOC["Docling Parser (PDF / DOCX)"]
    CAD["CAD & SHX Vector Extractor (cad_extractor.py + gad-section-extractor)"]
    XLS["Excel Streaming Parser (openpyxl)"]
    PPT["PPTX + Vision Extractor (python-pptx + OpenCode Vision)"]
    KML["KMZ / KML Haversine Extractor"]
    P_QD["Per-Project Qdrant Collections (127.0.0.1:6333 dpr_proj_<id>, local fallback)"]
    KB_QD["Standards Reference Qdrant KB (nh753b_reference_docling_v1, 80,947 pts)"]
    NORM["Canonical Normalizers (normalizers.py: Schedule A/B/C/D, TCS, P&P, BOQ, Curve)"]
    VAL["8-Suite Validation Engine (checks.py, standards_check.py, completeness.py, llm_scope.py)"]
    REP["Outputs: consistency_report.json / .md & Officer Review + Excel Export (.xlsx)"]

    UI <-->|"REST API + Job Polling + Excel Export"| API
    API -->|"Upload & Index"| ING
    ING --> DOC
    ING --> CAD
    ING --> XLS
    ING --> PPT
    ING --> KML
    DOC --> P_QD
    CAD --> P_QD
    XLS --> P_QD
    PPT --> P_QD
    KML --> P_QD
    P_QD --> NORM
    NORM --> VAL
    KB_QD -->|"Read-only IRC / MoRTH / NHAI lookup"| VAL
    P_QD <-->|"Dual-KB Ask Copilot"| API
    KB_QD -->|"Dual-KB Ask Copilot"| API
    VAL --> REP
    REP --> API
```

---

## 2. Core Data Models (`src/dpr_validate/models.py`, `src/dpr_ingest/models.py`)

- **Ingestion Artifacts & Vector Storage (`ProjectManifest`, `DocumentExtractionResult`, `ExtractedChunk`, `ExtractedTable`):**
  Every document in a project workspace (`data/projects/<project_id>/`) produces typed extraction JSON containing page/sheet-indexed prose chunks and normalized header/row tables, then gets embedded into an isolated per-project Qdrant server collection (`dpr_proj_<project_id>` on `http://127.0.0.1:6333`, with automatic embedded local fallback `data/projects/<project_id>/qdrant_db/` when port `6333` is offline) using Dense (`BAAI/bge-small-en-v1.5`, 384-d) + Sparse (`Qdrant/bm25`) Reciprocal Rank Fusion (RRF).
- **Async Background Pipeline & Workspace Lifecycle (`src/api/server.py`):**
  Long-running PDF/DPR uploads execute sequentially in a serialized background worker (`_PIPELINE_LOCK`) via `POST /api/validation/run` (`async_job=1`), exposing live per-file status (`indexed`, `processing`, `queued`, `not_extracted`) on `GET /api/projects` & `GET /api/validation/jobs/{job_id}`, clean mid-batch stopping via `POST /api/validation/jobs/{job_id}/cancel`, per-file cleanup via `DELETE /api/projects/{project_id}/files`, and full project + Qdrant collection cleanup via `DELETE /api/projects/{project_id}`. Portable Qdrant backup/restore is provided by `docker-compose.yml` and `scripts/qdrant_snapshots.py`.
- **Evidence & Canonical Validation Schemas:**
  - `SourceRef`: `doc_name`, `page_or_sheet`, `table_id`, `row_idx`, `raw_value`
  - `CanonicalInterval`, `CanonicalStructure`, `CanonicalCostLine`
  - `ConsistencyObservation`: `id`, `suite`, `severity` (`Critical` / `Major` / `Minor` / `Advisory`), `title`, `description`, `evidence_a`, `evidence_b`, `delta`, `suggested_action`, `status` (`Confirm` / `Dismiss` or `None` / pending), `officer_note`
  - `ConsistencyReport`: holds `observations`, `completeness_matrix` (17 deliverables), `tcs_reconciliation`, and summary metadata.

---

## 3. Validation Logic — The Eight Suites

| Suite | Module(s) | Deterministic / Hybrid Logic |
| :--- | :--- | :--- |
| **Suite 1: Scope & Code Consistency** | `checks.py`, `llm_scope.py` | Detects contradictory IRC design manuals inside single documents (e.g., `IRC:SP:73` 2-lane vs. `IRC:SP:84` 4-lane) and leftover copy-paste highway IDs (`NH-113`, `NH-20`, `NH-154` vs. `NH-753B`), backed by scoped semantic audit. |
| **Suite 2: Chainage Math & Continuity** | `checks.py` | Sums chainage-interval lengths (e.g., Schedule-D Annexure-II speed-deviation stretches) and compares computed sum vs. printed totals (`24,756 m` vs. `24,760 m`, `Delta = -4 m`), checks `KMZ` alignment marker span (`56,228 m` vs. `56,230 m` design length), and validates fallback `From`/`To`/`Length` interval tables. |
| **Suite 3: TCS Length & Cross-Section Reconciliation** | `normalizers.py`, `checks.py` | Reconciles Typical Cross Section schedule variants and lengths across `Schedule B §2.10`, `TCS Schedule`, and `Cost Estimate` (`19` TCS lengths matched at `56,230.0 m` in `project-one`). |
| **Suite 4: Structure Inventory & Span Reconciliation** | `normalizers.py`, `checks.py` | Normalizes structure type (`MJB`, `MNB`, `VUP`, `LVUP`, `ROB`, `FOB`, `Box Culvert`), design chainage, span arrangement, and proposal status across `Schedule B`, `Cost Estimate`, `Plan & Profile`, `PATSC PPT`, and unseen fallback tables; flags missing inventories, count mismatches, chainage shifts, span deltas, and `Schedule C` facility mismatches (`Bus Shelters`, `Truck Lay-Byes` vs. `Cost Estimate`). |
| **Suite 5: Alignment vs. Schedule-D Deviations** | `checks.py`, `normalizers.py` | Checks every horizontal curve / geometric element in `Curve Reports` with speed `<100 km/h` against sanctioned Schedule-D Annexure-II relaxation intervals. |
| **Suite 6: Cost & Excel Integrity** | `checks.py`, `excel_extractor.py` | Scans visible sheets for Excel formula errors (`#REF!`, `#N/A`, `#VALUE!`, `#NAME?`, `#DIV/0!`), validates Recapitulation total summation (`790.0796 Cr`), checks `Qty × Rate = Amount` on Abstract BoQ sheets, and detects duplicate line items. |
| **Suite 7: IRC / MoRTH / NHAI Standards Compliance** | `standards_check.py`, `kb_client.py` | Runs deterministic domain rules (paved/earthen shoulder widths vs. MoRTH Circular `RW/NH-33044/2212020-S&R(P&B)`, narrow median vs. `IRC:73-2023`, PROW `30.0 m` vs. `45–60 m` 4-lane ref, curve radii vs. `IRC:38-1988` ruling/absolute bounds, `Schedule B` `50 mm` BC vs. TCS drawing `40 mm` BC, MoRTH 5th Rev citation) paired with read-only Qdrant lookup into `nh753b_reference_docling_v1` + 6-topic Dual-Qdrant AI compliance audit (`08_nh753b_project_evidence` filtered out). |
| **Suite 9: Key-Parameter Register** | `claims.py`, `src/llm/` | Gemini (Vertex AI, ADC) extracts 19 whole-project parameters per volume with verbatim quote and heading; quotes and numbers are verified against the cited page, figures are tagged by basis (proposed / existing / new-only / differently defined), and like-for-like figures are compared arithmetically. See [AI_LAYER.md](AI_LAYER.md). |
| **Suite 8: DPR Completeness & Deliverable Gate** | `completeness.py` | Evaluates 17 mandatory NHAI DPR deliverables across filenames and extracted section headers (`PRESENT`, `PARTIAL`, `MISSING`) and raises actionable gate findings for absent GADs, Geotech, Hydrology, and Stage Road Safety Audit reports. |

---

## 4. Vector CAD & Drawing Pipeline (`gad-section-extractor` & `cad_extractor.py`)

Standard OCR pipelines fail on A3 highway engineering drawings containing vector polylines, hatched layers, SHX-stroked annotations, and dense full-width profile data bands.
- **Custom Highway Taxonomy:** Extended `gad-section-extractor` (`scripts/taxonomy.py`, `extract_sections.py`, `apply_edits.py`, `render_review.py`, `run.py`, `gadpdf.py`) for NHAI A3 highway sheets (`Plan & Profile`, `Typical Cross Sections`, `Road Furniture`) with multi-page booklet support and UTF-8 handling.
- **Plan & Profile Data Band Extraction (`NH 753B - Plan & Profile.pdf`):** Grouping full-width horizontal profile rows into `(Y-row, X-chainage)` data bands reduced unassigned visible text lines on page 1 from `222` down to `1` (across `9` identified sections), cleanly extracting `80` tables across `83` pages.
- **TCS Geometry Extraction (`NH 753B TCS -02-09-2026.pdf`):** Extracted `19` chunks across `20` pages deterministically in `26.4 s`, recovering `tcs_id`, `prow_m`, `carriageway_width_m`, `paved_shoulder_m`, `earthen_shoulder_m`, `median_width_m`, and `crust_layers` directly for Suite 7 compliance checks.

---

## 5. Performance & Accuracy Assessment (`project-one` Benchmark)

### 5.1 Observed Corpus & Extraction Breakdown (`project-one`: 15 Files, `1,511` Chunks, `502` Tables)

| Document | Format / Engine | Scope Extracted | Chunks | Tables | Observed Runtime / Notes |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `Cost Estimate - Road works (R4) (15.09.2026).xlsx` | `openpyxl_streaming` | 32 visible sheets (42 hidden skipped) | 121 | 32 | Detects formula errors & parses RECAP / Abstract sheets |
| `Curve Reports NH-753B.xlsx` | `openpyxl_streaming` | 2 visible sheets (8 hidden skipped) | 25 | 2 | Full HCR / VCR curve tables |
| `NH-753B Alignment R11.kmz` | `kml_haversine` | 1 KMZ archive | 30 | 1 | XML + Haversine centerline metrics |
| `PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx` | `python-pptx+opencode_vision` | 39 slides | 44 | 32 | Extracts Slide 1 cover text & Slide 19 bridge tables |
| `NH 753B - Plan & Profile.pdf` | `gadpdf_vector_cad` | 83 pages | 161 | 80 | Vector CAD bands + structure callouts |
| `Netrang Road Furniture Drawing.pdf` | `gadpdf_vector_cad` | 58 pages | 71 | 14 | Signage & furniture sheets |
| `NH 753B TCS -02-09-2026.pdf` | `gadpdf_vector_cad` | 20 pages | 19 | — | Re-ingested deterministically in `26.4 s` |
| `NH 753B - Pavement Design Report.pdf` | `docling+opencode_vision` | 133 pages | 321 | 97 | `vision_disabled` on 36 embedded charts |
| `NH 753B Draft DPR (Main Report)-R1.pdf` | `docling+opencode_vision` | 77 pages | 239 | 62 | `vision_disabled` on 28 embedded charts |
| `NH 753B Traffic Survey Report.pdf` | `docling+opencode_vision` | Pages 1–45 of 158 | 97 | 33 | `1136.3 s`; pages 46–158 raw 15-min count logs skipped |
| `Schedule A (NH-753B).pdf` | `docling+opencode_vision` | 19 pages | 60 | 25 | `258.1 s` |
| `Schedule B (NH-753B).pdf` | `docling+opencode_vision` | 61 pages | 207 | 84 | `833.4 s` |
| `Schedule C (NH-753B).pdf` | `docling+opencode_vision` | 24 pages | 80 | 30 | `244.2 s` |
| `Schedule D (NH-753B).pdf` | `docling+opencode_vision` | 12 pages | 26 | 5 | `50.7 s` |
| `TCS Schedule NH-753B (02-09-2026).pdf` | `docling+opencode_vision` | 5 pages | 10 | 5 | Continuation tables merged in normalizer |

### 5.2 Validation Outcomes & Accuracy Observations
- **Validation Findings (`project-one` & full-Vision `dpr_2`):** `95` total observations across `15` documents (`Critical: 34`, `Major: 37`, `Minor: 22`, `Advisory: 2`; `13/17` deliverables present). In `dpr_2` (ingested end-to-end through the Web Appraisal Desk with Vision extraction active on non-CAD reports), the indexed vector count reached `1,889` hybrid vectors (`631` tables) in `dpr_proj_dpr_2` (vs. `1,511` chunks / `502` tables in `project-one` where embedded charts had `vision_disabled`).
- **CAD Section Extractor (`gad-section-extractor` benchmark documented in `SKILL.md`):** Prior to NHAI highway adaptations, baseline measurement on `10` reference CAD sheets at `IoU = 0.5` yielded recall `0.75`, precision `0.55`, and class accuracy `0.72` prior to officer review; on NH-753B `Plan & Profile` p.1 after band adaptation, unassigned visible text lines fell from `222` to `1`.
- **Precision Safeguards:**
  - All Suites 1–6 & 8 checks, plus deterministic rules in Suite 7, cite exact file, page/sheet/row, and quoted values with `0` hallucinated math.
  - Suite 3 confirmed `19` TCS lengths summing cleanly to `56,230.0 m` across `Schedule B §2.10`, `TCS Schedule`, and `Cost Estimate` with `0` false positives.
  - Suite 6 RECAP summation (`790.0796 Cr`) and Abstract `Qty × Rate = Amount` arithmetic checks verified clean while accurately pinpointing `20` broken formula cells across `6` sheets (`Mes-SR(RE)`: 4, `Abs-Misc`: 3, `MES Toe Wall`: 1, `ABS Retaining.`: 3, `ABS-Re wall`: 3, `Mes-RE Wall`: 6).
  - Ground-truth precision/recall across unseen third-party NHAI highway corridors beyond `NH-753B` cannot be stated until benchmarked on labeled multi-corridor test sets; every finding carries `Confirm`/`Dismiss` Officer controls for human adjudication.

---

## 6. Known Limitations

1. **Vector CAD Dependency (`gadpdf_vector_cad`):** High-speed deterministic extraction requires native vector/SHX CAD PDFs. Flat raster-scanned blueprint PDFs lack vector primitives and must fall back to Vision/OCR models.
2. **Docling TableFormer Latency on Dense Survey Logs:** Complex `300–500` cell tables (e.g., `Schedule B`, `Traffic Survey Report`) take `244 s–1136 s` per volume; raw 15-minute traffic count appendices (pages `46–158`) were intentionally gated via `page_range` to keep ingestion practical.
3. **Standards KB Retrieval Mode (`nh753b_reference_docling_v1`):** The central standards collection indexes sparse `keywords` IDF vectors + Qdrant `MatchText` without dense embeddings. *Addressed for offline use:* `scripts/build_standards_kb.py` builds a local hybrid (bge-small dense + BM25) clause-aware store that `kb_client.py` uses whenever the shared server is unreachable (retrieval hit@3 100 % on the 25-question standards evaluation in [AI_LAYER.md](AI_LAYER.md)). On `project-one`, the additional 6-topic LLM pass (`_check_standards_with_ai`) yielded `0` extra findings beyond the `6` deterministic/topic-paired Suite 7 findings.
4. **Regex / Schema Assumptions for Unseen DPR Layouts:** Normalizers in `normalizers.py` handle NH-753B Schedule/Excel column conventions (including continuation tables). Differently structured consultant DPR templates may leave unmapped columns or require tuning before cross-check parity matches `NH-753B`.
5. **Skipped Embedded Charts & Hidden Excel Tabs:** Across `NH-753B`, `88` embedded report chart images (`vision_disabled` on 3 reports) and `50` hidden Excel scratch worksheets (`42` in Cost Estimate, `8` in Curve Reports) were deliberately skipped to avoid noise and token overhead.

---

## 7. Potential for Further Development

- **Dual Dense+Sparse Embeddings in Central Standards KB:** Done locally (`scripts/build_standards_kb.py`); next, push the same hybrid index to the shared server and OCR the six scanned circulars still missing.
- **Vision OCR Fallback for Scanned Drawings & Bridge GADs:** Enable optional batch Vision extraction for scanned GAD sheets (`Suite 8` currently notes `GAD_STRUCTURES` as `PARTIAL` when only Schedule A text references exist) and automated chart inspection (`CBR` / `MSA` curves).
- **Datalake / PMIS Integration & Multi-Revision Diffing:** Connect directly to NHAI Datalake portals via webhook/API to automatically diff `R0 -> R1 -> R4` consultant revisions and highlight resolved vs. newly introduced discrepancies.
- **GPU-Accelerated Docling Worker Queue:** Offload `TableFormer` extraction to async GPU workers (Celery/Redis) so concurrent multi-corridor PATSC appraisals scale cleanly across NHAI Headquarters and Regional Offices.
