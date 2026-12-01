# Reviewing Proposals (NHAI Highway & Structure CAD Drawings)

The extractor deliberately **over-splits rather than misses** sections. When reviewing `sections.md`, `overlay.png`, and `tiles/` to write `edits.json`, keep every final section clean and non-overlapping.

## Three rules every final section meets

1. **Box = its frame.** Notes, tables (pavement crust composition, applicable chainage schedule, curve details), legends, key plans, and title/signature blocks sit inside ruled rectangles. Match the drawn frame lines cleanly.
2. **No section inside another.** Never keep a small fragment nested inside a bigger section (except a `signature_block` column drawn inside the `title_block` frame). Drop sub-fragments covered by the parent, or shrink the parent box with `set`.
3. **A heading is not a section.** Merge lone heading strips (`TYPICAL CROSS SECTION (TCS-1)`, `PAVEMENT CRUST DETAILS`, `GENERAL NOTES`) into the drawing or table they belong to, or drop stray labels.

## Typical NHAI Highway Sheet Layouts

- **TCS Sheets (`NH 753B TCS`, A3 `1191 × 842 pt`):**
  - Left/center: One or more `view_cross_section` diagrams (Main Carriageway, paved/earthen shoulders, median, drains, service roads, ROW lines).
  - Below or right: `table` blocks for **Pavement Crust Composition** (`BC`, `DBM`, `WMM`, `GSB`, `Subgrade`) and **Applicable Chainage Schedule** (`From Ch. – To Ch. – Length`).
  - Right/bottom: `notes` (`GENERAL NOTES`, `SPECIFICATIONS`), `signature_block` (`Drawn / Checked / Approved`), and `title_block` (`NHAI / Project / Package / Drawing No. / Scale`).
- **Plan & Profile Sheets (`Plan & Profile`, A3):**
  - Top band: Horizontal Alignment `view_plan` (centreline, ROW, chainage ticks, structures) + optional `key_plan` / `table` (`CURVE DETAILS`).
  - Bottom band: Longitudinal `view_profile` (`L-SECTION`) together with its chainage / `OGL` / `FRL` / cut-fill level band (keep grid + level band together as one `view_profile`).
  - Bottom/right strip: Legend, notes, `signature_block`, `title_block`.
- **Road Furniture Sheets (`Netrang Road Furniture`):**
  - `view_plan` signage/marking layout, `view_detail` sketches (gantry, chevron, W-beam crash barrier, kerb), `table` signage schedule, `notes`, `title_block`.
- **Bridge / VUP / Culvert / ROB-RUB GADs:**
  - `view_elevation` over `view_plan`, abutment/pier/retaining-wall `view_section`, `bore_log`, hydraulic/reinforcement `table`, `notes`, `certificate`, `signature_block`, `title_block`.

## Checklist before saving `edits.json`

- One `title_block` (usually bottom-right or full bottom strip) containing authority (`NHAI`/`MoRTH`), project/package name, drawing title, drawing no., and scale.
- One `signature_block` if the sheet carries an approval/designation table (`Drawn/Checked/Approved`, `Team Leader`/`PD`/`AE`/`IE`, or Railway designations on ROB/RUB sheets).
- Pavement crust tables and chainage applicability tables are separate `table` sections, not merged into the `view_cross_section` diagram unless inseparable.
- No nested sections and no heading-only sections.
