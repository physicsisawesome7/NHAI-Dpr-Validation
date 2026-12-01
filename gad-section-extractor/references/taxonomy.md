# Section classes (NHAI Highway & Structure CAD Drawings)

Use these class names when reviewing `edits.json`. When unsure between two, pick the one in the "prefer" column.

| class | what it is | typical titles on NHAI Highway sheets | prefer over |
|---|---|---|---|
| view_cross_section | Highway Typical Cross Section (TCS) diagram showing MCW, paved/earthen shoulders, median, service road, side drains, and ROW | TYPICAL CROSS SECTION, TCS-1, 4-LANE DIVIDED CARRIAGEWAY, OPEN COUNTRY / BUILT-UP SECTION | view_section, for roadway TCS diagrams |
| view_elevation | Elevation or half sectional elevation of a bridge, VUP, LVUP, culvert, overhead gantry, or ROB/RUB | SECTIONAL ELEVATION, HALF ELEVATION & HALF SECTION, GENERAL ELEVATION | view_section, when the title says ELEVATION |
| view_plan | Top view: horizontal alignment plan, junction layout, bridge/culvert plan, road marking / signage layout, or diversion plan | PLAN, HORIZONTAL ALIGNMENT PLAN, TOP PLAN, TRAFFIC DIVERSION PLAN, SIGNAGE LAYOUT | key_plan, when drawn to scale with geometry |
| view_section | Structural cross or longitudinal section (abutment, pier, RE wall, chute drain, retaining wall) | SECTION AT A-A, CROSS SECTION OF RETAINING WALL, SECTION OF U-TROUGH DRAIN | view_detail |
| view_profile | Longitudinal profile (L-section) of road, service road, or drain with its chainage / FRL / OGL level grid | LONGITUDINAL PROFILE, L-SECTION, DESIGN PROFILE (FRL / OGL) | table (the level band belongs to its profile) |
| view_detail | Small detail sketch (crash barrier, kerb, gantry post, chevron, expansion joint, sump) | W-BEAM CRASH BARRIER DETAIL, KERB DETAIL, DRAINAGE CHUTE DETAIL, EXPANSION JOINT | |
| key_plan | Not-to-scale location plan, strip plan, or project index plan | KEY PLAN, LOCATION PLAN, INDEX PLAN, STRIP PLAN | view_plan |
| table | Ruled table of engineering values | PAVEMENT CRUST COMPOSITION, TCS CHAINAGE SCHEDULE, CURVE DETAILS, HYDRAULIC PARTICULARS, LEGEND, SIGNAGE SCHEDULE | notes |
| bore_log | Soil strata log for a bore hole | BORE LOG DETAILS (BH-1), BH-02 | table |
| notes | Numbered or free-text notes & design references | GENERAL NOTES, PAVEMENT NOTES, SAFETY NOTES, SPECIFICATION(S), DESIGN PARAMETERS | |
| certificate | Formal certificate / undertaking block | CERTIFICATE, DESIGN CERTIFICATE | notes |
| signature_block | Drawn / Designed / Checked / Approved or NHAI/AE/IE/PD/Railway official designation block | SIGNATURE BLOCK, DRAWN BY / CHECKED BY / APPROVED BY, CONCESSIONAIRE / CONSULTANT | title_block |
| title_block | Authority/Client (NHAI / MoRTH), Consultant, Project Title, Highway No., Drawing No., Scale, Sheet No. **One per sheet**, typically bottom-right or bottom strip | NATIONAL HIGHWAYS AUTHORITY OF INDIA / NH-753B / TYPICAL CROSS SECTION | caption, notes, view_detail |
| info_box | Small boxed facts: chainage span, TCS type badge, benchmark/TBM coords, north arrow box | CH: 0+000 TO 12+500, TCS TYPE-I, BENCHMARK DETAILS | table |
| sheet_mark | Standalone drawing-type or variant marker | TCS-1, TYPE-I, GAD, TAD, STAGE-I | caption |
| caption | Stray label belonging to nothing | | |

## `part` values

- `TCS`: Typical Cross Section sheets, pavement crust, carriageway/shoulder geometry
- `PLAN_PROFILE`: Plan & Profile / horizontal-vertical alignment sheets
- `ROAD_FURNITURE`: Signage, gantries, crash barriers, road markings
- `STRUCTURE_GAD`: Highway bridges, VUPs, LVUPs, culverts (or `GAD` / `TAD` for ROB/RUB crossings)
- `COMMON`: Title block, signature block, general notes, key plan, legend
