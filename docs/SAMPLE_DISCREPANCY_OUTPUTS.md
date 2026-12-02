# NHAI Hackathon 8.0 — Sample Discrepancy Outputs (`project-one`: NH-753B)

> **Exported Workbook:** [`NHAI_DPR_Consistency_project-one.xlsx`](file:///d:/Current_Codes/NHAI-Dpr-Validation/docs/NHAI_DPR_Consistency_project-one.xlsx) (`Summary` + `96`-row `Observations` + `18`-row `Completeness Matrix` generated directly by `GET /api/validation/export.xlsx?project=project-one`).  
> **Run Timestamp:** `2026-12-02` | **Corpus Checked:** `15` DPR documents (`1,511` chunks, `502` tables) + `nh753b_reference_docling_v1` (`80,947` standards points).

---

## 1. Executive Summary of Verified Run

| Metric | Observed Result |
| :--- | :--- |
| **Total Observations Flagged** | **`95`** (`Critical: 34`, `Major: 37`, `Minor: 22`, `Advisory: 2`) |
| **Suite 1: Scope & Code Consistency** | `4` findings (`4 Critical`) |
| **Suite 2: Chainage Math & Continuity** | `1` finding (`1 Minor`; `KMZ` marker span `56,228 m` verified within `2 m` of `56,230 m` design length) |
| **Suite 3: TCS Reconciliation** | `0` mismatches (`19` TCS lengths matched cleanly at `56,230.0 m`) |
| **Suite 4: Structure Reconciliation** | `58` findings (across `Cost Estimate`, `PATSC PPT`, `Schedule B`, `Schedule C` facilities, `Plan & Profile`) |
| **Suite 5: Alignment vs. Schedule-D Deviations** | `16` findings (`Curve Reports` `<100 km/h` segments outside Schedule-D Annexure-II) |
| **Suite 6: Cost & Excel Integrity** | `6` findings (broken formula sheets; RECAP `790.0796 Cr` & `Qty × Rate = Amount` verified clean) |
| **Suite 7: IRC / MoRTH / NHAI Standards Compliance** | `6` findings (Shoulder, Median, PROW, Curve Radius, BC Crust Thickness, MoRTH 5th Rev) |
| **Suite 8: DPR Completeness & Deliverable Gate** | `4` findings (`13 PRESENT`, `1 PARTIAL`, `3 MISSING` out of `17` mandatory items) |

---

## 2. Representative Discrepancies by Validation Suite

### Suite 1 — Scope & Code Consistency (`4` Findings)

| Finding ID | Severity | Title | Evidence A | Evidence B | Delta | Suggested Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `S1-DET-01` | `Critical` | Conflicting IRC Laning Manuals cited within the same document | `Schedule D (NH-753B).pdf`, Page `1`: `IRC:SP:73 (Two-Laning)` | `Schedule D (NH-753B).pdf`, Page `2`: `IRC:SP:84 (Four-Laning)` | — | Correct Clause 2(a) to reference IRC:SP:84-2019 consistently for this 4-lane project. |
| `S1-DET-NH-NH-113` | `Critical` | Foreign highway identifier (NH-113) found in NH-753B DPR | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `RECAP (HAM)` (`NH-753B`) | `NH 753B - Pavement Design Report.pdf`, Page `1` | `NH-113 != NH-753B` | Remove leftover copy-paste reference to NH-113 and replace with NH-753B. |
| `S1-DET-NH-NH-20` | `Critical` | Foreign highway identifier (NH-20) found in NH-753B DPR | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `RECAP (HAM)` | `PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx`, Slide `1`: `Km 202.815 to Km 208.000 of NH-20 (New NH-154)` | `NH-20 != NH-753B` | Remove leftover copy-paste reference to NH-20 and replace with NH-753B. |

---

### Suite 2 — Chainage Math & Continuity (`1` Finding)

| Finding ID | Severity | Title | Evidence A | Evidence B | Delta | Suggested Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `S2-TOT-01` | `Minor` | Schedule-D speed-deviation table sum mismatch | `Schedule D (NH-753B).pdf`, Page `11`, Table `Schedule D (NH-753B)_p11_t5`, Row `15`: `Total Length = 24760.0` | `Schedule D (NH-753B).pdf`, Page `11`: `Sum of 14 rows = 24756 m` | `-4 m` | Update Total Length in Schedule-D Annexure-II from `24,760 m` to `24,756 m` (or verify row 7: `2,016 m`). |

---

### Suite 3 — TCS Reconciliation (`0` Mismatches — Clean Verification)

- **Verified Result:** Across `19` Typical Cross Section rows, total length reconciles at **`56,230.0 m`** across `Schedule B (NH-753B).pdf` (`§2.10`), `TCS Schedule NH-753B (02-09-2026).pdf`, and `Cost Estimate - Road works (R4) (15.09.2026).xlsx`.

---

### Suite 4 — Structure Inventory & Span Reconciliation (`58` Findings; Representative Sample)

| Finding ID | Severity | Title | Evidence A | Evidence B | Delta | Suggested Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `S4-CNT-FOB` | `Critical` | FOB structure count mismatch | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`: `FOB count = 2` | `PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx`: `FOB count = 0` | `-2` | Reconcile total FOB inventory between Cost Estimate and PATSC PPT. |
| `S4-PRP-01` | `Major` | Proposal type contradiction at Ch. `117+585` | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `Bridge`, Row `1`: `Minor Bridge @ 117585 (4 x 8)` | `PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx`, Slide `19`, Row `1`: `MNB @ 117+585 (4 x 8.00)` | `Reconstruction != New Construction` | Clarify whether structure is Reconstruction or New Construction consistently. |
| `S4-SPN-02` | `Critical` | Span / length mismatch for MNB at Ch. `119+192` | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `Bridge`, Row `2`: `Minor Bridge @ 119192 (2 x 6.5)` | `PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx`, Slide `19`, Row `2`: `MNB @ 119+192 (2 x 7.00)` | `+1.00 m` | Update span arrangement and associated BOQ/slab area so Cost Estimate matches Schedule B & PATSC PPT. |
| `S4-SHF-03` | `Minor` | Structure chainage shift (`5 m`) for MNB | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `Bridge`, Row `9`: `Minor Bridge @ 134215 (3 x 10)` | `PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx`, Slide `19`, Row `12`: `MNB @ 134+210 (3 x 10.00)` | `-5 m` | Standardize exact design chainage across Cost Estimate, Schedule B, and PPT. |
| `S4-SB-*` | `Major` | Structure chainage shift (`10 m`) for LVUP | `Schedule B (NH-753B).pdf`, Page `12`, Row `2`: `126+080 \| 1 x 12 \| 4.0` | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `Grade Separator`, Row `11`: `LVUP @ 126070 (1x12)` | `-10 m` | Align LVUP chainage across Schedule B and Cost Estimate (`126+080` vs `126+070`; similarly `140+310` vs `140+300`). |
| `S4-FAC-BUS_SHELTER` | `Major` | Schedule C vs Cost Estimate Bus Shelter count mismatch (`21 vs 20`) | `Schedule C (NH-753B).pdf`, Page `17`: `Schedule C Section 6.1 Bus Shelters = 21` | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `Abs-Bus Bay`, Row `3`: `2 20 0 Providing Bus Shelter with Marking` | `-1` | Align Schedule C facility count with Cost Estimate BOQ quantities for Bus Shelter count. |
| `S4-FAC-TRUCK_LAY_BYE` | `Major` | Schedule C Truck Lay-Bye count (`2`) missing in Cost Estimate `Abs-Bus Bay` | `Schedule C (NH-753B).pdf`, Page `17`: `Schedule C Section 5 Truck Lay-Byes = 2` | `Cost Estimate - Road works (R4) (15.09.2026).xlsx`, Sheet `Abs-Bus Bay`: `Truck Lay-Bye count = 0` | `-2` | Verify whether Truck Lay-Bye civil pavement works are costed in Main Carriageway or omitted from Cost Estimate. |

---

### Suite 5 — Alignment vs. Schedule-D Speed Deviations (`16` Findings; Sample)

| Severity | Title | Evidence A | Evidence B | Suggested Action |
| :--- | :--- | :--- | :--- | :--- |
| `Critical` | Reduced-speed alignment element (`80 km/h`) outside Schedule-D Annexure-II | `Curve Reports NH-753B.xlsx`, Sheet `HCR `, Row `67`: `126+764.56m-126+804.07m @ 80 km/h (R=)` | `Schedule D (NH-753B).pdf`, Page `11`: `Annexure-II 14 approved stretches` | Either include this chainage stretch in Schedule-D Annexure-II or upgrade geometry to `100 km/h`. |
| `Critical` | Reduced-speed alignment element (`80 km/h`) outside Schedule-D Annexure-II | `Curve Reports NH-753B.xlsx`, Sheet `HCR `, Row `69`: `126+854.07m-127+019.02m @ 80 km/h (R=1000.000m)` | `Schedule D (NH-753B).pdf`, Page `11`: `Annexure-II 14 approved stretches` | Either include this chainage stretch in Schedule-D Annexure-II or upgrade geometry to `100 km/h`. |

---

### Suite 6 — Cost & Excel Formula Integrity (`6` Findings + Clean Arithmetic Proofs)

- **Clean Arithmetic Verifications:** Recapitulation sum check (`790.0796 Cr`) and Abstract BoQ row-wise `Qty × Rate = Amount` check passed with zero arithmetic discrepancies.
- **Flagged Broken Formula Cells (`Major`):**
  1. `Cost Estimate - Road works (R4) (15.09.2026).xlsx` — Sheet `Mes-SR(RE)`: **`4` error cells** (`#REF! / #N/A / #VALUE!`)
  2. `Cost Estimate - Road works (R4) (15.09.2026).xlsx` — Sheet `Abs-Misc`: **`3` error cells**
  3. `Cost Estimate - Road works (R4) (15.09.2026).xlsx` — Sheet `MES Toe Wall`: **`1` error cell**
  4. `Cost Estimate - Road works (R4) (15.09.2026).xlsx` — Sheet `ABS Retaining.`: **`3` error cells**
  5. `Cost Estimate - Road works (R4) (15.09.2026).xlsx` — Sheet `ABS-Re wall`: **`3` error cells**
  6. `Cost Estimate - Road works (R4) (15.09.2026).xlsx` — Sheet `Mes-RE Wall`: **`6` error cells**

---

### Suite 7 — IRC / MoRTH / NHAI Standards Compliance (`6` Findings; Grounded in `nh753b_reference_docling_v1`)

| Finding ID | Severity | Title | Evidence A (DPR) | Evidence B (Standards KB) | Delta | Suggested Action |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `S7-TCS-SHLD-TCS-1` | `Major` | Shoulder widths in `6` TCS variants (`TCS-1,2,3,4,11,12`) | `NH 753B TCS -02-09-2026.pdf`, Page `2`: `Paved=1.5 m, Earthen=1.0 m` | `RW/NH-33044/2212020-S&R(P&B), 04-06-2024`, `p.3`: Shoulder width annexure | `Paved: 1.5 m vs 2.0 m std; Earthen: 1.0 m` | Confirm terrain classification (open vs. built-up/widening) and record any shoulder relaxation in Schedule-D Annexure. |
| `S7-TCS-MED-TCS-2` | `Advisory` | Narrow median (`1.61 m < 4.5 m`) with NJ crash barrier (`9` variants incl. `TCS-2,5,6,7,8,9`) | `NH 753B TCS -02-09-2026.pdf`, Page `3`: `Median=1.61 m` | `IRC:73-2023`, `p.30`: Clause `(viii)` built-up paved median + crash barrier/antiglare | `2.89 m narrower than 4.5 m depressed median` | Verify NJ crash barrier design & sight-distance clearance on curves along narrow median. |
| `S7-TCS-ROW-TCS-1` | `Major` | Constrained PROW `30.0 m` (`< 45–60 m` 4-lane ref) | `NH 753B TCS -02-09-2026.pdf`, Page `2`: `TCS-1,2,3,4,7,13 PROW = 30.0 m` | `IRC:73-2023`, `p.11` | `15.0 m below 45 m reference ROW` | Verify toe/retaining wall chainages in Schedule-B/Cost Estimate cover all constrained `30 m` ROW stretches. |
| `S7-CRV-RUL-01` | `Minor` | `5` curves between absolute and ruling minimum radius | `Curve Reports NH-753B.xlsx`, Sheet `HCR `, Row `131`: `137+958.50m-138+101.99m @ 100 km/h (R=360.000m)` | `IRC:38-1988`, `p.19`: Section `4.4. Minimum Curve Radius` | `5 curve(s) below ruling minimum radius` | Confirm superelevation and transition length satisfy `IRC:73-2023 / IRC:SP:84-2019`. |
| `S7-CRUST-BC-MISMATCH` | `Critical` | Bituminous Concrete (`BC`) thickness mismatch | `Schedule B (NH-753B).pdf`, Page `25`: `5.3.1 Minimum BC = 50 mm` | `NH 753B TCS -02-09-2026.pdf`, Page `2`: `40 mm BC (vs IRC:37-2018)` | `-10 mm BC` | Align TCS drawing crust thickness with Schedule B `§5.3.1` and Pavement Design Report (`IRC:37-2018`). |
| `S7-SPEC-MORTH5` | `Advisory` | MoRTH 5th Revision cited — verify circular currency | `NH 753B Draft DPR (Main Report)-R1.pdf`, Page `53` (`MoRTH 5th Revision`) | `MoRTH 407.29; RW/NH-33044/41/2022-S&R(P&B), 29-10-2026`, `p.1` | `5th Revision vs current MoRTH/NHAI circulars` | Cross-check bid/RFP date against MoRTH circular applicability in Schedule-D. |

---

### Suite 8 — DPR Completeness & Deliverable Gate (`17` Mandatory Deliverables)

| # | Deliverable | Status | Matched Submission / Reference |
| :---: | :--- | :---: | :--- |
| 1 | Main DPR / Feasibility Report | `PRESENT` | `NH 753B Draft DPR (Main Report)-R1.pdf` |
| 2 | Schedule A — Site of Project Highway | `PRESENT` | `Schedule A (NH-753B).pdf` |
| 3 | Schedule B — Development of Project Highway | `PRESENT` | `Schedule B (NH-753B).pdf` |
| 4 | Schedule C — Project Facilities | `PRESENT` | `Schedule C (NH-753B).pdf` |
| 5 | Schedule D — Specifications & Standards | `PRESENT` | `Schedule D (NH-753B).pdf` |
| 6 | Cost Estimate & Abstract / BOQ (`.xlsx`) | `PRESENT` | `Cost Estimate - Road works (R4) (15.09.2026).xlsx` |
| 7 | PATSC Appraisal Presentation (`.pptx`) | `PRESENT` | `PATSC PPT (NH-753B) Netrang-Sagbara (R02).pptx` |
| 8 | Pavement Design Report (`CBR` / `MSA` / Crust) | `PRESENT` | `NH 753B - Pavement Design Report.pdf` |
| 9 | Traffic Survey & Forecast Report (`AADT` / `PCU`) | `PRESENT` | `NH 753B Traffic Survey Report.pdf` |
| 10 | Plan & Profile CAD Drawings | `PRESENT` | `NH 753B - Plan & Profile.pdf` |
| 11 | Typical Cross Sections (TCS Drawings & Schedule) | `PRESENT` | `NH 753B TCS -02-09-2026.pdf`, `TCS Schedule NH-753B (02-09-2026).pdf` |
| 12 | Curve & Horizontal Alignment Report / KMZ | `PRESENT` | `Curve Reports NH-753B.xlsx`, `NH-753B Alignment R11.kmz` |
| 13 | Road Furniture, Signage & Marking Drawings | `PRESENT` | `Netrang Road Furniture Drawing.pdf` |
| 14 | Bridge / VUP / Culvert / ROB GAD Drawings | `PARTIAL` (`S8-PART-14`) | Standalone file absent; references inside `Schedule A (NH-753B).pdf` (`Datalake DPR Deliverables SOP / NHAI 7.3.6`) |
| 15 | Geotechnical & Soil Investigation Report | `MISSING` (`S8-MISS-15`) | Absent (`IRC:78-2024 / MoRTH DPR RFP`) |
| 16 | Hydrology & Hydraulic Design Report | `MISSING` (`S8-MISS-16`) | Absent (`IRC:SP:13-2022 / IRC:5-2024`) |
| 17 | Stage Road Safety Audit (RSA) Report | `MISSING` (`S8-MISS-17`) | Absent (`IRC:SP:88-2019 / MoRTH Safety Circular`) |
