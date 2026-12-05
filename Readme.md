# NHAI Hackathon 8.0 — Automated DPR Review & Validation Desk

An evidence-first, hybrid deterministic + Dual-KB AI platform built for the **National Highways Authority of India (NHAI) Innovation Hackathon 8.0** to automate technical validation, cross-document discrepancy detection, standards compliance auditing, and submission completeness gating for National Highway Detailed Project Reports (DPRs).

---

## Submission Deliverables (`07 December 2026, 11:00 AM`)

- [x] **Concept Note** — [docs/CONCEPT_NOTE.md](docs/CONCEPT_NOTE.md) (Problem context, methodology, tech stack, and NHAI PATSC/RO/AE operational fit)
- [x] **Working Prototype / PoC** — FastAPI + Web Appraisal Desk (`web/`, `src/api/server.py`) live on `http://127.0.0.1:8000`
- [x] **Sample Discrepancy Outputs** — [docs/SAMPLE_DISCREPANCY_OUTPUTS.md](docs/SAMPLE_DISCREPANCY_OUTPUTS.md) & formatted 3-sheet register [docs/NHAI_DPR_Consistency_project-one.xlsx](docs/NHAI_DPR_Consistency_project-one.xlsx) (`95` verified findings + `17`-item completeness gate on `project-one`)
- [x] **Technical Architecture & Evaluation Documentation** — [docs/TECHNICAL_ARCHITECTURE.md](docs/TECHNICAL_ARCHITECTURE.md) (Architecture, Suites 1–8 logic, `project-one` timings/metrics, honest limitations, roadmap) and [docs/AI_LAYER.md](docs/AI_LAYER.md) (Gemini on Vertex AI via ADC, quote verification, Suite 9, standards Q&A and seeded-contradiction evaluations)
- [x] **Source Code & Portable Snapshots** — Clean modular codebase (`src/`, `web/`, `gad-section-extractor/`, `docker-compose.yml`, `scripts/qdrant_snapshots.py`, `snapshots/snapshot_manifest.json`), with confidential raw NHAI binaries and large `.snapshot` archives excluded via `.gitignore`

---

## Core Capabilities (8 deterministic suites + verified AI layer)

1. **Suite 1 — Scope & Code Consistency:** Flags conflicting IRC laning manuals (e.g., `IRC:SP:73` vs `IRC:SP:84`) and copy-pasted foreign highway identifiers (`NH-113`, `NH-20`, `NH-154` inside `NH-753B` DPR).
2. **Suite 2 — Chainage Math & Continuity:** Verifies summation of stretch lengths vs. printed totals (`24,756 m` vs. `24,760 m` in Schedule D Annexure-II).
3. **Suite 3 — TCS Reconciliation:** Cross-checks Typical Cross Section lengths across Schedule B, TCS Schedule, and Cost Estimate (`56,230.0 m` across `19` variants).
4. **Suite 4 — Structure Inventory & Span Reconciliation:** Detects count mismatches, span/length deltas, proposal contradictions (`Reconstruction` vs. `New Construction`), and chainage shifts across Schedule B, Schedule C, Cost Estimate, Plan & Profile CAD, and PATSC PPT.
5. **Suite 5 — Alignment vs. Schedule-D Deviations:** Verifies reduced-speed curve segments (`<100 km/h`) against sanctioned Schedule-D Annexure-II relaxations.
6. **Suite 6 — Cost & Excel Formula Integrity:** Scans visible worksheets for Excel formula errors (`#REF!`, `#N/A`, `#VALUE!`), validates Recapitulation summation, `Qty × Rate = Amount` on Abstract BoQ sheets, and checks for duplicate items.
7. **Suite 7 — IRC / MoRTH / NHAI Standards Compliance:** Checks TCS widths/PROW/median, curve radii, crust thickness (`50 mm` vs. `40 mm` BC), and circular references against Qdrant collection `nh753b_reference_docling_v1` (`80,947` standards points).
8. **Suite 8 — DPR Completeness & Deliverable Gate:** Scores `17` mandatory NHAI deliverables (`PRESENT`, `PARTIAL`, `MISSING`) and flags missing GADs, Geotechnical, Hydrology, and Stage Road Safety Audit reports.
9. **Suite 9 — Key-Parameter Register (AI-extracted, verified):** Gemini reads every volume for 19 project parameters (length, lanes, ROW, design speed, MSA, CBR, civil cost, TPC, bridges, VUPs, culverts, toll plazas, EIRR …). A figure is kept only if its quote and heading are found verbatim on the cited page; like-for-like whole-project figures are then compared arithmetically across volumes. On the hackathon NH-753B set: 72/73 statements verified, 4/4 planted contradictions caught, 0 Major/Critical false positives; also run unchanged on a second DPR (Bharatmala Jaipur–Jodhpur, 30/32 verified, no false contradictions).

### AI layer (Gemini 3.5 Flash on Vertex AI, gcloud ADC)

- One gateway (`src/llm/gateway.py`): schema-constrained JSON, temperature 0, model fallback, retry, disk cache, usage log; no API keys stored.
- Verification (`src/llm/verify.py`): model quotes must be found in the source and every number must be in the quote; failures are shown as *rejected*, never used.
- Local standards knowledge base (`python -m scripts.build_standards_kb`): ~30 IRC / MoRTH / NHAI documents, 10,857 clause-aware chunks, dense + BM25 hybrid search, works offline.
- **Ask the codes** lens: on 25 officer questions, 23/23 verified answers correct with the right code cited and 2/2 unanswerable questions declined, against 65 % for the same model answering closed-book (`python -m evals.standards_qa.run_eval`).
- Details, numbers and limits: [docs/AI_LAYER.md](docs/AI_LAYER.md).

---

## Appraisal Desk — officer workflow (`/`)

The default page is a five-stage appraisal workflow built around how an NHAI officer actually processes a DPR. The previous interface (Ask Dual-KB, Library) remains at `/classic`.

| Stage | What the officer does | What the desk adds |
| :--- | :--- | :--- |
| **1 · Particulars** | Registers NH number, section, length, laning, mode (HAM/EPC/BOT), DPR stage and revision | Scopes Suite 1 (foreign NH IDs, laning manual) and labels the memo |
| **2 · Submission** | Drops the DPR bundle | Live **completeness gate**: each file is matched to one of 17 mandatory deliverables before any appraisal starts |
| **3 · Automated audit** | Watches extraction and the 8 suites run | Per-file pipeline progress, stop-after-current-file, suite cards with results |
| **4 · Officer review** | Confirms, dismisses, re-classifies severity or **refers to a domain expert**; bulk actions and keyboard triage (`J/K`, `C/D/R/U`, `X`, `/`) | **Evidence chain** card (document → page/sheet/row → value → requirement → delta → action), **Parameter register** (Suite 9: each volume's figure with its verbatim quote, mismatches and *confirm basis* items), **Ask the codes** (verified IRC/MoRTH answers with clause citation), plus four lenses: **Corridor lens** (straight-line diagram of findings by chainage with 1-km hotspots), **Structure matrix** (every bridge/VUP/FOB across Sch-B, Cost Estimate and PATSC PPT with mismatched cells highlighted), **Document × suite heatmap**, **Completeness** |
| **5 · Decision & memo** | Records the outcome (return / conditional / recommend) | Machine-listed approval blockers, **observation–compliance memo** (print to PDF) with blank consultant-compliance and NHAI-remarks columns, CSV/JSON/XLSX registers, **revision comparison** (resolved · persisting · new) and the decision audit trail |

Every machine finding stays flagged until an officer decides it; decisions are logged with role and time in `data/projects/<id>/review_log.jsonl`. When the audit is re-run on a resubmission the previous report is archived to `revisions/` and decisions on unchanged findings carry forward. API: `src/api/desk.py` (`/api/desk/*`).

**Offline demo.** Without the engine or data, the desk replays the verified NH-753B run from `web/desk/demo/project-one.json` (rebuilt from the exported register by `python -m scripts.build_demo_fixture`); demo decisions are kept in the browser only.

---

## Quick Start

### 1. Start Qdrant & Restore Submission Snapshots
The vector backend runs a shared Qdrant server on `http://127.0.0.1:6333` (`docker-compose.yml` uses a named Linux Docker volume `qdrant_storage` for reliable snapshot & WAL handling).

1. Start Qdrant:
```powershell
docker compose up -d
```
2. Place the two submission snapshots (`dpr_proj_dpr_2.snapshot` — `14.94 MB`, `1,889` vectors; `nh753b_reference_docling_v1.snapshot` — `196.41 MB`, `80,947` points; checksums in [`snapshots/snapshot_manifest.json`](snapshots/snapshot_manifest.json)) inside `snapshots/` and restore them:
```powershell
.\.venv\Scripts\python.exe -m scripts.qdrant_snapshots restore
```
   - To cleanly export/repack fresh snapshots from Qdrant: `.\.venv\Scripts\python.exe -m scripts.qdrant_snapshots repack`
   - Qdrant Web Dashboard: open `http://127.0.0.1:6333/dashboard` to inspect `nh753b_reference_docling_v1` and per-project `dpr_proj_<project_id>` collections.

### 2. Start the Web Appraisal Desk
```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api.server:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your browser to:
- **Projects Hub:** View workspace verdict cards, start non-blocking **`+ New DPR Project`** uploads, monitor live per-file progress (`Indexed` / `Processing` / `Queued` / `Not extracted`), **`Stop`** queued jobs, or **`Delete`** projects cleanly (disk + Qdrant collection).
- **Validation:** Inspect `8`-suite metrics, confirm/dismiss items with Officer notes, jump cleanly to discrepancy rows, and export formatted 3-sheet `.xlsx` reports.
- **Ask Dual-KB & Library:** Run grounded text/image Q&A across `dpr_proj_<project_id>` + `nh753b_reference_docling_v1`, or inspect/delete uploaded documents.

### 3. CLI Ingestion & Consistency Run
```powershell
# Ingest a DPR document into a project workspace + Qdrant collection (dpr_proj_<project_id>)
.\.venv\Scripts\python.exe -m src.dpr_ingest.ingest --project dpr_2 --file "path/to/Schedule B (NH-753B).pdf"

# Run Suites 1-8 consistency, standards compliance, and completeness checks (+ Suite 9 when Gemini is configured)
.\.venv\Scripts\python.exe -m src.dpr_validate.run_consistency --project dpr_2

# Suite 9 parameter register only
.\.venv\Scripts\python.exe -m src.dpr_validate.claims --project dpr_2
```

### 4. Gemini (Vertex AI) and the local standards KB
```powershell
gcloud auth application-default login
# .env: LLM_PROVIDER=vertex, VERTEX_PROJECT=<project>, VERTEX_LOCATION=global, VERTEX_MODELS=gemini-3.5-flash,gemini-3.8-flash
.\.venv\Scripts\python.exe -m scripts.build_standards_kb          # download + index IRC/MoRTH/NHAI codes
.\.venv\Scripts\python.exe -m evals.standards_qa.run_eval         # standards Q&A evaluation
.\.venv\Scripts\python.exe -m evals.param_register.seeded_test    # Suite 9 recall on planted contradictions
```
Run the KB build and evaluations with the desk server stopped (the embedded Qdrant store allows one process).

---

## Quick Links & Constraints

- **Hackathon Portal:** `hackathon.nhai.org/Hackathon/`
- **Submission Deadline:** `07 December 2026 (11:00 AM)`
- **Confidentiality:** Raw NHAI Hackathon 8.0 sample PDFs, drawings, spreadsheets, and local `data/` indexes are excluded from version control via `.gitignore`.
