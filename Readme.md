# NHAI Hackathon 8.0 — Automated DPR Review & Validation Desk

An evidence-first, hybrid deterministic + Dual-KB AI platform built for the **National Highways Authority of India (NHAI) Innovation Hackathon 8.0** to automate technical validation, cross-document discrepancy detection, standards compliance auditing, and submission completeness gating for National Highway Detailed Project Reports (DPRs).

---

## Submission Deliverables (`07 December 2026, 11:00 AM`)

- [x] **Concept Note** — [docs/CONCEPT_NOTE.md](docs/CONCEPT_NOTE.md) (Problem context, methodology, tech stack, and NHAI PATSC/RO/AE operational fit)
- [x] **Working Prototype / PoC** — FastAPI + Web Appraisal Desk (`web/`, `src/api/server.py`) live on `http://127.0.0.1:8000`
- [x] **Sample Discrepancy Outputs** — [docs/SAMPLE_DISCREPANCY_OUTPUTS.md](docs/SAMPLE_DISCREPANCY_OUTPUTS.md) & formatted 3-sheet register [docs/NHAI_DPR_Consistency_project-one.xlsx](docs/NHAI_DPR_Consistency_project-one.xlsx) (`95` verified findings + `17`-item completeness gate on `project-one`)
- [x] **Technical Architecture & Evaluation Documentation** — [docs/TECHNICAL_ARCHITECTURE.md](docs/TECHNICAL_ARCHITECTURE.md) (Architecture, Suites 1–8 logic, `project-one` timings/metrics, honest limitations, roadmap)
- [x] **Source Code** — Clean modular codebase (`src/`, `web/`, `gad-section-extractor/`), with confidential raw NHAI sample binaries excluded via `.gitignore`

---

## Core Capabilities (8 Validation Suites)

1. **Suite 1 — Scope & Code Consistency:** Flags conflicting IRC laning manuals (e.g., `IRC:SP:73` vs `IRC:SP:84`) and copy-pasted foreign highway identifiers (`NH-113`, `NH-20`, `NH-154` inside `NH-753B` DPR).
2. **Suite 2 — Chainage Math & Continuity:** Verifies summation of stretch lengths vs. printed totals (`24,756 m` vs. `24,760 m` in Schedule D Annexure-II).
3. **Suite 3 — TCS Reconciliation:** Cross-checks Typical Cross Section lengths across Schedule B, TCS Schedule, and Cost Estimate (`56,230.0 m` across `19` variants).
4. **Suite 4 — Structure Inventory & Span Reconciliation:** Detects count mismatches, span/length deltas, proposal contradictions (`Reconstruction` vs. `New Construction`), and chainage shifts across Schedule B, Schedule C, Cost Estimate, Plan & Profile CAD, and PATSC PPT.
5. **Suite 5 — Alignment vs. Schedule-D Deviations:** Verifies reduced-speed curve segments (`<100 km/h`) against sanctioned Schedule-D Annexure-II relaxations.
6. **Suite 6 — Cost & Excel Formula Integrity:** Scans visible worksheets for Excel formula errors (`#REF!`, `#N/A`, `#VALUE!`), validates Recapitulation summation, `Qty × Rate = Amount` on Abstract BoQ sheets, and checks for duplicate items.
7. **Suite 7 — IRC / MoRTH / NHAI Standards Compliance:** Checks TCS widths/PROW/median, curve radii, crust thickness (`50 mm` vs. `40 mm` BC), and circular references against Qdrant collection `nh753b_reference_docling_v1` (`80,947` standards points).
8. **Suite 8 — DPR Completeness & Deliverable Gate:** Scores `17` mandatory NHAI deliverables (`PRESENT`, `PARTIAL`, `MISSING`) and flags missing GADs, Geotechnical, Hydrology, and Stage Road Safety Audit reports.

---

## Quick Start

### 1. Start the Web Appraisal Desk
```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api.server:app --host 127.0.0.1 --port 8000
```
Open `http://127.0.0.1:8000` in your browser to inspect findings, confirm/dismiss items with Officer notes, run Dual-KB Ask queries, inspect the indexed Library, ingest new DPR documents, or export `.xlsx` reports.

### 2. CLI Ingestion & Consistency Run
```powershell
# Ingest a DPR document into an isolated project workspace
.\.venv\Scripts\python.exe -m src.dpr_ingest.ingest --project project-one --file "path/to/Schedule B (NH-753B).pdf"

# Run Suites 1-8 consistency, standards compliance, and completeness checks
.\.venv\Scripts\python.exe -m src.dpr_validate.run_consistency --project project-one
```

---

## Quick Links & Constraints

- **Hackathon Portal:** `hackathon.nhai.org/Hackathon/`
- **Submission Deadline:** `07 December 2026 (11:00 AM)`
- **Confidentiality:** Raw NHAI Hackathon 8.0 sample PDFs, drawings, spreadsheets, and local `data/` indexes are excluded from version control via `.gitignore`.
