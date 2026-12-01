from __future__ import annotations

from pathlib import Path
import re
from typing import Any

import openpyxl

from .chainage import extract_chainages_m, make_chunk_id
from .models import DocumentExtractionResult, ExtractedChunk, ExtractedTable

_EXCEL_ERRORS = {"#REF!", "#N/A", "#VALUE!", "#DIV/0!", "#NAME?", "#NUM!", "#NULL!"}
_CHAINAGE_HEADER_RE = re.compile(
    r"(?:chainage|station|pvi\s*station|^from$|^to$)", re.IGNORECASE
)


def _format_cell(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if abs(val - round(val)) < 1e-6:
            return str(int(round(val)))
        rounded = round(val, 4)
        text = f"{rounded:.4f}".rstrip("0").rstrip(".")
        return text
    return re.sub(r"\s+", " ", str(val)).strip()


def _is_numeric_like(s: str) -> bool:
    if not s:
        return False
    cleaned = s.replace(",", "").replace("%", "").replace("m", "").strip()
    try:
        float(cleaned)
        return True
    except ValueError:
        return False


def _read_sheet_rows(
    ws: Any, max_blank_streak: int = 100
) -> list[list[str]]:
    """Stream rows safely, stopping on trailing blank bloat (e.g. 1M formatted rows)."""
    raw_rows: list[list[str]] = []
    blank_streak = 0
    seen_data = False

    for row in ws.iter_rows(values_only=True):
        formatted = [_format_cell(c) for c in row]
        # Trim trailing empty cells on this row
        while formatted and formatted[-1] == "":
            formatted.pop()

        if formatted:
            raw_rows.append(formatted)
            seen_data = True
            blank_streak = 0
        else:
            if seen_data:
                blank_streak += 1
                if blank_streak >= max_blank_streak:
                    break
            elif len(raw_rows) == 0 and blank_streak > 30:
                break
            else:
                blank_streak += 1

    if not raw_rows:
        return []

    max_cols = max(len(r) for r in raw_rows)
    padded = [r + [""] * (max_cols - len(r)) for r in raw_rows]

    # Trim columns that are completely empty across all non-empty rows
    keep_cols = [
        c for c in range(max_cols) if any(row[c] != "" for row in padded)
    ]
    if not keep_cols:
        return []
    return [[row[c] for c in keep_cols] for row in padded]


def _header_score(row: list[str]) -> float:
    non_empty = [c for c in row if c != ""]
    if len(non_empty) < 3:
        return -1.0
    text_cells = [c for c in non_empty if not _is_numeric_like(c)]
    if len(text_cells) < max(2, len(non_empty) // 2):
        return -1.0
    # Penalize project-title banner rows like "Project | Upgradation of Existing..."
    if any(len(c) > 75 for c in non_empty):
        return -1.0
    first = non_empty[0].lower()
    if first in {"project", "name of work"} or first.startswith("name of work"):
        return -1.0

    score = float(len(text_cells)) * 2.0 + float(len(non_empty)) * 0.5
    if re.match(r"^(?:sr\.?|sl\.?|s\.?)\s*no\.?$|^index$|^no\.?$|^item\s*no$|^curves$", first):
        score += 10.0
    # Slight penalty for sparse top group-label rows above the main header (e.g. e% row 1)
    if len(non_empty) <= 4 and all(len(c) > 3 for c in non_empty):
        score -= 2.0
    return score


def _detect_header_and_banner(
    rows: list[list[str]],
) -> tuple[list[str], list[str], list[list[str]]]:
    """Separate top title banners, 1-or-2 row merged headers, and data rows."""
    if not rows:
        return [], [], []

    best_idx = 0
    best_score = -1.0
    for idx, row in enumerate(rows[:15]):
        sc = _header_score(row)
        if sc > best_score:
            best_score = sc
            best_idx = idx
    header_idx = best_idx if best_score > 0 else 0

    banner_lines: list[str] = []
    for row in rows[:header_idx]:
        parts = [c for c in row if c != ""]
        if parts:
            banner_lines.append(" | ".join(parts))

    h0 = rows[header_idx]
    data_start = header_idx + 1

    # Check if the next row is a grouped sub-header (e.g. TCS - LHS -> Drain/ES, SR...)
    if data_start < len(rows):
        h1 = rows[data_start]
        non_empty_1 = [c for c in h1 if c != ""]
        has_blank_0 = any(c == "" for c in h0)
        has_blank_1 = any(c == "" for c in h1)
        all_text_1 = len(non_empty_1) >= 2 and all(
            not _is_numeric_like(c) for c in non_empty_1
        )
        # Avoid mistaking a single-cell section subtitle like "Vertical Profile Report" or "Pipe Culvert" for a sub-header
        looks_like_subheader = (
            has_blank_0
            and has_blank_1
            and all_text_1
            and len(non_empty_1) >= 2
            and not any(c.startswith("#") for c in non_empty_1)
        )
        if looks_like_subheader:
            headers: list[str] = []
            last_parent = ""
            for p, sub in zip(h0, h1):
                if p:
                    last_parent = p
                if p and sub:
                    headers.append(f"{p} - {sub}")
                elif sub:
                    headers.append(f"{last_parent} - {sub}" if last_parent else sub)
                else:
                    headers.append(p)
            data_start += 1
            return banner_lines, headers, rows[data_start:]

    # Forward-fill single-row headers only if blank columns look like spanned headers (e.g. No. x Span)
    headers = []
    last_hdr = ""
    for i, h in enumerate(h0):
        if h:
            last_hdr = h
            headers.append(h)
        else:
            col_used = any(r[i] != "" for r in rows[data_start : data_start + 25])
            headers.append(f"{last_hdr} (cont.)" if (col_used and last_hdr) else f"Col_{i+1}")

    return banner_lines, headers, rows[data_start:]


def _rows_to_markdown(headers: list[str], rows: list[list[str]]) -> str:
    if not headers and not rows:
        return ""
    col_count = max([len(headers)] + [len(r) for r in rows])
    hdr = headers + [""] * (col_count - len(headers))
    lines = [
        "| " + " | ".join(hdr) + " |",
        "| " + " | ".join(["---"] * col_count) + " |",
    ]
    for r in rows:
        padded = r + [""] * (col_count - len(r))
        lines.append("| " + " | ".join(padded) + " |")
    return "\n".join(lines)


def _extract_sheet_chainages(headers: list[str], rows: list[list[str]]) -> list[int]:
    """Extract formatted chainages plus integer-meter chainages from Chainage columns."""
    found: set[int] = set()
    chainage_cols = [
        i for i, h in enumerate(headers) if _CHAINAGE_HEADER_RE.search(h)
    ]
    for row in rows:
        row_text = " ".join(c for c in row if c)
        found.update(extract_chainages_m(row_text))
        for ci in chainage_cols:
            if ci < len(row) and row[ci]:
                val = row[ci].replace(",", "").strip()
                if re.fullmatch(r"\d{5,6}(?:\.\d+)?", val):
                    num = int(round(float(val)))
                    if 1000 <= num <= 999999:
                        found.add(num)
    return sorted(found)


def extract_excel(
    xlsx_path: str | Path,
    project_id: str,
    doc_type: str = "dpr_excel",
    include_hidden: bool = False,
    sheet_names: list[str] | None = None,
    table_chunk_rows: int = 20,
) -> DocumentExtractionResult:
    """High-accuracy streaming Excel extractor with blank-row cutoff and multi-row headers."""
    path = Path(xlsx_path).resolve()
    doc_name = path.name

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    all_tables: list[ExtractedTable] = []
    all_chunks: list[ExtractedChunk] = []
    sheet_flags: list[dict[str, Any]] = []
    processed_sheets = 0

    try:
        target_set = set(sheet_names) if sheet_names else None
        for sheet_name in wb.sheetnames:
            if target_set and sheet_name not in target_set:
                continue
            ws = wb[sheet_name]
            state = getattr(ws, "sheet_state", "visible")
            if state != "visible" and not include_hidden and target_set is None:
                sheet_flags.append(
                    {"sheet": sheet_name, "sheet_state": state, "status": "skipped_hidden"}
                )
                continue

            rows = _read_sheet_rows(ws)
            if not rows:
                sheet_flags.append(
                    {"sheet": sheet_name, "sheet_state": state, "status": "empty"}
                )
                continue

            processed_sheets += 1
            banner_lines, headers, data_rows = _detect_header_and_banner(rows)
            # Filter out completely empty data rows
            data_rows = [r for r in data_rows if any(c != "" for c in r)]

            error_count = sum(
                1 for r in rows for c in r if c in _EXCEL_ERRORS
            )
            banner_ctx = " | ".join(banner_lines[:3])
            table_id = f"{Path(doc_name).stem}__{re.sub(r'[^A-Za-z0-9._-]+', '_', sheet_name)}"
            full_md = _rows_to_markdown(headers, data_rows)

            all_tables.append(
                ExtractedTable(
                    table_id=table_id,
                    doc_name=doc_name,
                    page_or_sheet=sheet_name,
                    section_path=banner_ctx,
                    caption=f"sheet_state={state}; rows={len(data_rows)}; excel_errors={error_count}",
                    headers=headers,
                    rows=data_rows,
                    markdown=full_md,
                )
            )

            if not data_rows:
                continue

            row_batches = [
                data_rows[i : i + table_chunk_rows]
                for i in range(0, len(data_rows), table_chunk_rows)
            ]
            for b_idx, batch in enumerate(row_batches, start=1):
                batch_md = _rows_to_markdown(headers, batch)
                header_prefix = (
                    f"[{doc_name} | Sheet: {sheet_name} ({state}) | Batch {b_idx}/{len(row_batches)}]\n"
                )
                if banner_ctx:
                    header_prefix += f"Context: {banner_ctx}\n"
                chunk_text = header_prefix + batch_md
                chainages = _extract_sheet_chainages(headers, batch)

                all_chunks.append(
                    ExtractedChunk(
                        chunk_id=make_chunk_id(
                            project_id, doc_name, f"{sheet_name}_b{b_idx}"
                        ),
                        project_id=project_id,
                        doc_name=doc_name,
                        doc_type=doc_type,
                        chunk_type="excel_sheet",
                        section_path=sheet_name,
                        page_or_sheet=sheet_name,
                        table_id=table_id,
                        chainage_tags=chainages,
                        text=chunk_text,
                        metadata={
                            "sheet_state": state,
                            "row_count": len(batch),
                            "batch": b_idx,
                            "excel_errors": error_count,
                        },
                    )
                )
    finally:
        wb.close()

    return DocumentExtractionResult(
        project_id=project_id,
        source_file=str(path),
        doc_name=doc_name,
        doc_type=doc_type,
        extractor_used="openpyxl_streaming",
        total_pages_or_sheets=processed_sheets,
        chunks=all_chunks,
        tables=all_tables,
        image_flags=sheet_flags,
    )
