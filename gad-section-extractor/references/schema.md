# Files and formats

All boxes are `[x0, y0, x1, y1]` in PDF points, origin at the top-left corner of the page as displayed (after `/Rotate`), y increasing downward. To get pixels in an image rendered at scale s, multiply by s. `bbox_norm_1000` is the same box on a 0-1000 grid of the page.

## sections.json (proposed or final)

```json
{
 "sheet_id": "KBI-463", "source_pdf": "....pdf", "page": 0, "page_rotation": 0,
 "page_size_pt": [6236.0, 3118.0], "image": "page.png", "image_scale": 2.0,
 "sections": [
  {"id": "S01", "cls": "view_elevation", "title": "HALF SECTIONAL ELEVATION",
   "bbox": [27, 201, 1257, 618], "bbox_px": [54, 402, 2514, 1236], "bbox_norm_1000": [4, 64, 202, 198],
   "title_bbox": [341, 524, 606, 542], "stage": null,
   "confidence": "high", "why": "title 'HALF SECTIONAL ELEVATION' (score 6, below_view)",
   "source": "blob+cut", "inside": null, "crop": "crops/S01.png", "text_line_count": 71}
 ],
 "unassigned_text": ["t00012"], "reviewer_remark_count": 10
}
```

`inside` is the id of a proposal this one lies in (null when it lies in none). Final sections never nest, so each such pair needs a decision in the review.

The final file (from `apply_edits.py`) has the same shape plus `part`, `note` and `from_` (the proposal ids that were merged), and no `confidence`/`why`.

## edits.json (written by the reviewer)

List the sections to keep, in reading order. Anything not listed is dropped.

```json
{"sheet": "KBI-463",
 "sections": [
  {"from": ["S01"], "cls": "view_elevation", "title": "HALF SECTIONAL ELEVATION", "part": "GAD"},
  {"from": ["S07", "S08"], "cls": "table", "title": "DRAIN LEVEL TABLE", "part": "GAD"},
  {"from": ["S12"], "set": {"y1": 2410}, "cls": "notes", "title": "SAFETY NOTES", "part": "COMMON"},
  {"bbox": [3600, 190, 4280, 615], "cls": "notes", "title": "SAFETY NOTES", "part": "COMMON"},
  {"from": ["S20"], "set": {"y0": 1614}, "cls": "signature_block", "title": null, "part": "COMMON", "note": "split from the title block"}
 ]}
```

| key | meaning |
|---|---|
| `from` | proposal ids; the box is the union of their boxes (merge) |
| `bbox` | a box you give directly (new section, or full replacement) |
| `set` | move one or more edges of the resulting box: `x0`, `y0`, `x1`, `y1` |
| `cls` | a class from taxonomy.md (required unless taken from the first `from` id) |
| `title` | the section title as written on the sheet, or null |
| `part` | TCS / PLAN_PROFILE / ROAD_FURNITURE / STRUCTURE_GAD / COMMON (or GAD / TAD for ROB/RUB) |
| `stage` | TCS variant (`TCS-1`, `TYPE-I`) or construction stage label (`STAGE-I`), or null |
| `note` | free text for anything unusual |

Splitting one proposal into two: list it twice with different `set` values (see the signature_block line above).

## text_lines.jsonl

One JSON object per text line: `id`, `text`, `bbox`, `size` (font size, pt), `color` (`#ff0000` red = proposed work by convention), `vertical`, `hidden` (zero-size text that is not visible when plotted: often left over from another drawing), `source` (`text`, or `shx` for AutoCAD SHX text stored as annotations), `section` (owning section id).

## remarks.json

Reviewer markup found in the PDF, kept apart from the drawing: `kind` (FreeText, Circle, Highlight, Line, Stamp, ...), `bbox`, `author`, `text`, `marked_text` (for highlights). These are checker comments, not drawing content; FreeText comments are removed from `text_lines.jsonl`.
