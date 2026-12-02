# NHAI Hackathon 8.0 — Concept Note

**Challenge:** Automated Technical Validation & Discrepancy Detection in Detailed Project Reports (DPRs) of Highway Projects  
**Project Name:** NHAI DPR Automated Validation & Evidence Desk  
**Submission Date:** December 2026  

---

## 1. Executive Summary & Problem Context

Detailed Project Reports (DPRs) submitted for National Highway (NH) projects span thousands of heterogeneous pages across Main Reports, Schedules A–D, Typical Cross Section (TCS) booklets, Plan & Profile CAD drawings, Cost Estimate spreadsheets, Traffic & Pavement Design reports, PATSC presentations, and KMZ alignment files. During Pre-Appraisal Technical Scrutiny Committee (PATSC), Regional Office (RO), and Headquarters review, appraisal officers must manually cross-check chainages, carriageway/shoulder widths, crust thicknesses, structure counts and spans, speed restrictions, and BoQ arithmetic across every volume while simultaneously verifying compliance against IRC codes, MoRTH specifications, and NHAI policy circulars.

Manual review is constrained by three systemic bottlenecks:
1. **Cross-Document Drift:** Independent consultants and sub-teams update individual volumes (for instance, Schedule B vs. TCS Schedule vs. Cost Estimate vs. Plan & Profile drawings), introducing silent mismatches in structure types, spans, chainages, pavement layer thicknesses, and design-speed exceptions.
2. **Heterogeneous Format Barrier:** Critical engineering numbers are locked inside vector CAD title blocks and profile bands, multi-page PDF tables, multi-sheet Excel workbooks containing hidden scratch tabs and broken formulas, and geospatial KMZ paths—where standard text-only OCR or generic LLM chatbots fail or hallucinate.
3. **Lack of Auditability:** Generic AI Q&A assistants produce unverified prose without side-by-side citations or mathematical proof, making them unusable for formal NHAI technical scrutiny and contractor/consultant clarification notices.

---

## 2. Proposed Solution: Evidence-First DPR Appraisal Desk

Instead of a generic document chatbot, this solution implements a **deterministic-first, Dual-KB AI-assisted DPR Appraisal Desk** tailored specifically to NHAI highway submissions.

Every automated check produces an auditable **Observation Card** linking:
- **Evidence A** (exact file name, page number / slide / Excel sheet & row, and verbatim quoted value),
- **Evidence B** (the competing DPR volume or authoritative IRC/MoRTH/NHAI standard clause),
- **Computed Delta & Severity** (`Critical`, `Major`, `Minor`, `Advisory`), and
- **Officer Review Workflow** (`Confirm` / `Dismiss` status with Officer Note, exported directly to Excel for PATSC minutes and DPR deficiency memos).

In addition to automated discrepancy suites, the desk includes a **DPR Submission Completeness Gate** (verifying presence of mandatory NHAI deliverables before technical appraisal begins) and a **Dual-KB Ask Copilot** grounded simultaneously in the uploaded project corpus and the indexed IRC/MoRTH/NHAI standards knowledge base.

---

## 3. Methodology: Four-Stage Hybrid Validation Pipeline

1. **Stage 1 — Format-Aware Multi-Modal Extraction (`src/dpr_ingest/` + `gad-section-extractor/`):**
   - **Tabular & Narrative PDFs / DOCX:** Parsed via `Docling` (with layout/table structure recovery) and targeted page-range controls so massive raw appendix logs do not stall ingestion.
   - **Vector CAD Drawings (TCS & Plan & Profile):** Bypass slow raster OCR using a deterministic PyMuPDF + CAD/SHX vector section boxer (`gadpdf_vector_cad`) that extracts full-width horizontal Plan & Profile data bands `(Y-row, X-chainage)` and TCS right-of-way / carriageway / shoulder / median / crust geometry directly from vector paths and annotations.
   - **Spreadsheets (Cost Estimate & Curve Reports):** Streamed via `openpyxl`, ignoring hidden scratch sheets while flagging Excel formula errors (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`) and extracting Recapitulation and Abstract BoQ tables (`Qty × Rate = Amount`).
   - **Presentations & Geospatial Paths:** Extracted via `python-pptx` (with OpenCode Vision fallback for key slides) and XML + Haversine centerline computation for `.kmz`/`.kml` alignments.

2. **Stage 2 — Canonical Normalization & Dual Vector Indexing:**
   - Normalized into structured engineering schemas (`CanonicalInterval`, `CanonicalStructure`, `CanonicalCostLine`, `SourceRef`) covering Schedule A, Schedule B (`§2.6`, `§2.9`, `§2.10`, `§5.3.1`), Schedule C, Schedule D (scope + Annexure-II stretches), TCS Schedule, Cost Estimate, Plan & Profile callouts, Curve Reports, and Pavement Design Report.
   - Indexed into an isolated per-project Qdrant store (`dpr_chunks` using Dense `BAAI/bge-small-en-v1.5` 384d + Sparse `Qdrant/bm25` RRF hybrid search) alongside a read-only Standards Reference KB (`nh753b_reference_docling_v1`, `80,947` indexed IRC/MoRTH/NHAI chunks, strictly excluding sample project evidence during compliance audits).

3. **Stage 3 — Eight-Suite Cross-Document, Standards & Completeness Engine (`src/dpr_validate/`):**
   - **Suite 1:** Scope & Code Consistency (highway number and IRC manual code consistency).
   - **Suite 2:** Chainage Math & Continuity (Schedule D Annexure-II stretch length sums vs. printed totals).
   - **Suite 3:** TCS Length & Cross-Section Reconciliation (Schedule B vs. TCS Schedule vs. Cost Estimate).
   - **Suite 4:** Structure Inventory & Span Reconciliation (ROB, MJB, MNB, VUP, LVUP, Box Culvert, FOB, ROB/Rail crossings across Schedule B, Schedule C, Plan & Profile, PATSC PPT, and Cost Estimate).
   - **Suite 5:** Alignment vs. Schedule-D Speed Deviation Audit (Curve Reports `<100 km/h` segments checked against sanctioned Schedule-D Annexure-II relaxations).
   - **Suite 6:** Cost & Excel Formula / Arithmetic Integrity (Recapitulation summation, `Qty × Rate = Amount`, broken Excel formulas, duplicate items).
   - **Suite 7:** IRC / MoRTH / NHAI Standards Compliance (deterministic geometry/crust/circular checks + 6-topic Dual-Qdrant AI compliance audit grounded in `nh753b_reference_docling_v1`).
   - **Suite 8:** DPR Submission Completeness & Deliverable Gate (17 mandatory NHAI deliverables mapped to `PRESENT`, `PARTIAL`, or `MISSING`).

4. **Stage 4 — Human-in-the-Loop Officer Review & Export (`web/` + `src/api/server.py`):**
   - Interactive Officer Appraisal Dashboard supporting severity KPI filtering, suite filtering, side-by-side evidence comparison, officer sign-off persistence, completeness tracking, Dual-KB RAG citation chat, and formatted `.xlsx` / `.md` deficiency report export.

---

## 4. Technology Stack

| Layer | Technologies Used | Role in Solution |
| :--- | :--- | :--- |
| **Backend & API** | Python `3.12`, FastAPI, Uvicorn, Pydantic | Project lifecycle, validation orchestration, Officer review API, Excel export |
| **Document & CAD Parsing** | `Docling`, `PyMuPDF` + `gadpdf.py` / `gad-section-extractor`, `openpyxl`, `python-pptx`, XML/Haversine (`kml_extractor`) | Structured table recovery, CAD vector/SHX drawing extraction, spreadsheet & KMZ parsing |
| **Search & Knowledge Base** | `Qdrant` (per-project hybrid + central `nh753b_reference_docling_v1`), `FastEmbed` (`BAAI/bge-small-en-v1.5`, `Qdrant/bm25`) | Hybrid Dense+Sparse RRF retrieval for DPR chunks and IRC/MoRTH/NHAI standards lookup |
| **Vision & AI Compliance** | OpenCode Go (`deepseek-v4.1-flash`) | Scoped semantic checks across dual KBs, slide/diagram vision fallback, citation-grounded Ask chat |
| **Frontend Desk** | Vanilla HTML / CSS / JavaScript (`web/`) | Zero-build browser UI (`Validation`, `Ask`, `Library`, `Ingest`) with KPI cards & export |

---

## 5. Intended Application in NHAI Workflows

- **DPR Consultants (Self-Scrutiny Pre-Submission):** Run Suites 1–8 locally prior to draft DPR upload to catch missing reports, BoQ formula breaks, chainage sum errors, and IRC/circular conflicts before PATSC submission.
- **RO & HQ Technical Divisions / PATSC Screening:** Use Suite 8 Completeness Gate to reject incomplete packages immediately, and export the Officer-reviewed `.xlsx` Observation Register as an annexure to scrutiny minutes within minutes instead of weeks of manual cross-referencing.
- **Authority's Engineer / Independent Engineer (AE/IE) Reviews:** Audit Schedule changes and design-speed relaxations across revisions (`R0 -> R1 -> R4`) cleanly using isolated project workspaces (`data/projects/<project-id>`).
