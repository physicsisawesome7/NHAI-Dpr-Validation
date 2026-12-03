from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import re
from typing import Any

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption
from docling_core.types.doc import (
    ListItem,
    PictureItem,
    SectionHeaderItem,
    TableItem,
    TextItem,
)

from .chainage import extract_chainages_m, make_chunk_id
from .models import DocumentExtractionResult, ExtractedChunk, ExtractedTable
from .vision_client import OpenCodeVisionClient, detect_skill_from_context


def _detect_repeating_lines(lines_by_page: dict[int, list[str]]) -> set[str]:
    if len(lines_by_page) < 3:
        return set()
    counts: Counter[str] = Counter()
    for lines in lines_by_page.values():
        for ln in {x.strip() for x in lines if x.strip()}:
            counts[ln] += 1
    threshold = max(3, int(len(lines_by_page) * 0.5))
    return {ln for ln, c in counts.items() if c >= threshold and len(ln) > 10}


def _dataframe_to_headers_rows(df: Any) -> tuple[list[str], list[list[str]]]:
    headers = [re.sub(r"\s+", " ", str(c)).strip() for c in df.columns.tolist()]
    rows: list[list[str]] = []
    for _, row in df.iterrows():
        cleaned = [
            re.sub(r"\s+", " ", "" if val is None else str(val)).strip()
            for val in row.tolist()
        ]
        if any(cleaned):
            rows.append(cleaned)
    return headers, rows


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


def extract_docling_file(
    file_path: str | Path,
    project_id: str,
    doc_type: str = "dpr_pdf",
    use_vision_for_images: bool = True,
    do_docling_ocr: bool = False,
    page_range: tuple[int, int] | None = None,
    table_chunk_rows: int = 20,
    max_text_chars: int = 1100,
) -> DocumentExtractionResult:
    """Extract PDF or DOCX using Docling for text/tables and OpenCode Go Vision for non-skipped images."""
    path = Path(file_path).resolve()
    doc_name = path.name
    is_pdf = path.suffix.lower() == ".pdf"

    # Multi-page CAD vector booklets (Plan & Profile, Road Furniture, large TCS, Bridge GADs)
    # route through the deterministic AutoCAD/SHX vector parser when no small single-page Vision range is requested.
    if is_pdf and (page_range is None or (page_range[1] - page_range[0]) >= 3):
        from .cad_extractor import extract_cad_pdf, is_vector_cad_pdf

        if is_vector_cad_pdf(path):
            return extract_cad_pdf(
                path,
                project_id=project_id,
                doc_type=doc_type,
                page_range=page_range,
            )

    if is_pdf:
        pipeline_opts = PdfPipelineOptions(
            do_ocr=do_docling_ocr,
            do_table_structure=True,
            generate_picture_images=True,
            generate_page_images=False,
            images_scale=1.2,
        )
        converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_opts)
            }
        )
    else:
        converter = DocumentConverter()

    convert_kwargs: dict[str, Any] = {}
    if is_pdf and page_range is not None:
        convert_kwargs["page_range"] = page_range
    conv_result = converter.convert(str(path), **convert_kwargs)
    doc = conv_result.document
    total_pages = max(1, len(doc.pages))

    vision_client = OpenCodeVisionClient(project_id=project_id) if use_vision_for_images else None

    all_tables: list[ExtractedTable] = []
    all_chunks: list[ExtractedChunk] = []
    image_flags: list[dict[str, Any]] = []

    # First pass: collect page lines to strip repeating NHAI headers/footers
    lines_by_page: dict[int, list[str]] = {}
    items_list = list(doc.iterate_items())
    for item, _level in items_list:
        if isinstance(item, (TextItem, ListItem)) and item.prov:
            pno = item.prov[0].page_no
            lines_by_page.setdefault(pno, []).append(item.text.strip())
    repeating_noise = _detect_repeating_lines(lines_by_page)

    active_section = "Document Header"
    text_buf: list[str] = []
    text_buf_page = 1
    text_buf_section = active_section
    text_buf_len = 0
    chunk_seq = 0
    table_seq = 0
    pic_seq = 0
    text_chars_by_page: Counter[int] = Counter()
    tables_by_page: Counter[int] = Counter()
    page_snippets: dict[int, list[str]] = {}

    def flush_text() -> None:
        nonlocal chunk_seq, text_buf, text_buf_len
        if not text_buf:
            return
        body = "\n".join(text_buf).strip()
        text_buf = []
        text_buf_len = 0
        if not body:
            return
        chunk_seq += 1
        full_text = f"[{doc_name} | Page {text_buf_page} | {text_buf_section}]\n{body}"
        all_chunks.append(
            ExtractedChunk(
                chunk_id=make_chunk_id(
                    project_id, doc_name, f"p{text_buf_page}_txt_{chunk_seq}"
                ),
                project_id=project_id,
                doc_name=doc_name,
                doc_type=doc_type,
                chunk_type="text",
                section_path=text_buf_section,
                page_or_sheet=text_buf_page,
                chainage_tags=extract_chainages_m(body),
                text=full_text,
            )
        )

    for item, _level in items_list:
        pno = item.prov[0].page_no if getattr(item, "prov", None) else 1

        if isinstance(item, SectionHeaderItem):
            txt = item.text.strip()
            if txt and txt not in repeating_noise:
                flush_text()
                active_section = txt
                text_buf_page = pno
                text_buf_section = active_section
                text_chars_by_page[pno] += len(txt)
                page_snippets.setdefault(pno, []).append(txt)
            continue

        if isinstance(item, (TextItem, ListItem)):
            txt = item.text.strip()
            if not txt or txt in repeating_noise:
                continue
            text_chars_by_page[pno] += len(txt)
            page_snippets.setdefault(pno, []).append(txt)
            if pno != text_buf_page or text_buf_section != active_section or (
                text_buf_len + len(txt) + 1 > max_text_chars and text_buf
            ):
                flush_text()
                text_buf_page = pno
                text_buf_section = active_section
            text_buf.append(txt)
            text_buf_len += len(txt) + 1
            continue

        if isinstance(item, TableItem):
            flush_text()
            tables_by_page[pno] += 1
            table_seq += 1
            df = item.export_to_dataframe(doc=doc)
            headers, rows = _dataframe_to_headers_rows(df)
            if not headers and not rows:
                continue

            table_id = f"{Path(doc_name).stem}_p{pno}_t{table_seq}"
            full_md = _rows_to_markdown(headers, rows)
            all_tables.append(
                ExtractedTable(
                    table_id=table_id,
                    doc_name=doc_name,
                    page_or_sheet=pno,
                    section_path=active_section,
                    headers=headers,
                    rows=rows,
                    markdown=full_md,
                )
            )

            batches = [
                rows[i : i + table_chunk_rows]
                for i in range(0, max(1, len(rows)), table_chunk_rows)
            ]
            for b_idx, batch in enumerate(batches, start=1):
                batch_md = _rows_to_markdown(headers, batch)
                chunk_text = (
                    f"[{doc_name} | Page {pno} | Table {table_seq} ({active_section})]\n"
                    f"{batch_md}"
                )
                all_chunks.append(
                    ExtractedChunk(
                        chunk_id=make_chunk_id(
                            project_id, doc_name, f"p{pno}_t{table_seq}_b{b_idx}"
                        ),
                        project_id=project_id,
                        doc_name=doc_name,
                        doc_type=doc_type,
                        chunk_type="table",
                        section_path=active_section,
                        page_or_sheet=pno,
                        table_id=table_id,
                        chainage_tags=extract_chainages_m(batch_md),
                        text=chunk_text,
                        metadata={"row_count": len(batch), "batch": b_idx},
                    )
                )
            continue

        if isinstance(item, PictureItem):
            flush_text()
            pic_seq += 1
            caption = item.caption_text(doc=doc) if hasattr(item, "caption_text") else ""
            pil_img = item.get_image(doc)
            if pil_img is None:
                image_flags.append(
                    {"page_no": pno, "picture_idx": pic_seq, "status": "no_image_bytes"}
                )
                continue

            w, h = pil_img.size
            if w < 120 or h < 120:
                image_flags.append(
                    {
                        "page_no": pno,
                        "picture_idx": pic_seq,
                        "size": [w, h],
                        "status": "skipped_small_icon_or_logo",
                    }
                )
                continue

            skill = detect_skill_from_context(caption, active_section, doc_type)
            if skill == "SKIP":
                flag = {
                    "page_no": pno,
                    "picture_idx": pic_seq,
                    "size": [w, h],
                    "caption": caption,
                    "section": active_section,
                    "status": "skipped_map_or_photo",
                }
                image_flags.append(flag)
                all_chunks.append(
                    ExtractedChunk(
                        chunk_id=make_chunk_id(
                            project_id, doc_name, f"p{pno}_pic{pic_seq}_skip"
                        ),
                        project_id=project_id,
                        doc_name=doc_name,
                        doc_type=doc_type,
                        chunk_type="completeness_flag",
                        section_path=active_section,
                        page_or_sheet=pno,
                        text=f"[{doc_name} | Page {pno} | {active_section}] Map/Photo visual present ({caption or 'unlabeled'}, skipped Vision extraction).",
                        metadata=flag,
                    )
                )
                continue

            if vision_client is None:
                image_flags.append(
                    {"page_no": pno, "picture_idx": pic_seq, "status": "vision_disabled"}
                )
                continue

            context_hint = f"File: {doc_name}, Page: {pno}, Section: {active_section}, Caption: {caption}"
            try:
                vision_out = vision_client.extract_image(
                    pil_img, skill=skill, context_hint=context_hint
                )
            except Exception as exc:
                image_flags.append(
                    {"page_no": pno, "picture_idx": pic_seq, "size": [w, h], "status": "vision_error", "error": str(exc)}
                )
                continue
            if vision_out.get("skip") is True:
                flag = {
                    "page_no": pno,
                    "picture_idx": pic_seq,
                    "size": [w, h],
                    "status": "skipped_by_vision_classifier",
                    "vision_summary": vision_out.get("summary", ""),
                    "tokens": vision_out.get("_tokens"),
                }
                image_flags.append(flag)
                all_chunks.append(
                    ExtractedChunk(
                        chunk_id=make_chunk_id(
                            project_id, doc_name, f"p{pno}_pic{pic_seq}_vskip"
                        ),
                        project_id=project_id,
                        doc_name=doc_name,
                        doc_type=doc_type,
                        chunk_type="completeness_flag",
                        section_path=active_section,
                        page_or_sheet=pno,
                        text=f"[{doc_name} | Page {pno} | {active_section}] Visual present: {vision_out.get('summary', '')}",
                        metadata=flag,
                    )
                )
                continue

            summary_json = json.dumps(vision_out, ensure_ascii=False, indent=2)
            chunk_text = (
                f"[{doc_name} | Page {pno} | Visual Extraction ({vision_out.get('image_type', 'VISUAL')})]\n"
                f"Section: {active_section}\n"
                f"{summary_json}"
            )
            image_flags.append(
                {
                    "page_no": pno,
                    "picture_idx": pic_seq,
                    "size": [w, h],
                    "status": "extracted_via_vision",
                    "image_type": vision_out.get("image_type"),
                    "model": vision_out.get("_model"),
                    "tokens": vision_out.get("_tokens"),
                }
            )
            all_chunks.append(
                ExtractedChunk(
                    chunk_id=make_chunk_id(
                        project_id, doc_name, f"p{pno}_pic{pic_seq}_vis"
                    ),
                    project_id=project_id,
                    doc_name=doc_name,
                    doc_type=doc_type,
                    chunk_type="drawing_summary",
                    section_path=active_section,
                    page_or_sheet=pno,
                    chainage_tags=extract_chainages_m(summary_json),
                    text=chunk_text,
                    metadata={"vision_extracted": vision_out},
                )
            )

    flush_text()

    # Fallback: if Docling found no tables and sparse text (<200 chars) on a page (e.g. CAD/TCS/GAD drawing), send page image to Vision
    if vision_client is not None:
        lazy_fitz_doc = None
        try:
            for pno, page_obj in doc.pages.items():
                is_drawing_type = doc_type in {"tcs_drawing", "gad_drawing"}
                sparse_page = tables_by_page[pno] == 0 and text_chars_by_page[pno] < 200
                if not is_drawing_type and not sparse_page:
                    continue
                already_handled = any(f.get("page_no") == pno for f in image_flags)
                if already_handled:
                    continue
                page_img = getattr(getattr(page_obj, "image", None), "pil_image", None)
                if page_img is None and is_pdf:
                    try:
                        import io
                        import fitz
                        from PIL import Image

                        if lazy_fitz_doc is None:
                            lazy_fitz_doc = fitz.open(str(path))
                        if 1 <= pno <= len(lazy_fitz_doc):
                            pix = lazy_fitz_doc[pno - 1].get_pixmap(dpi=120)
                            page_img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
                    except Exception:
                        page_img = None
                if page_img is None:
                    continue
                snippets = " | ".join(page_snippets.get(pno, []))[:400]
                skill = detect_skill_from_context(snippets, "", doc_type)
                if skill == "SKIP":
                    continue
                try:
                    vision_out = vision_client.extract_image(
                        page_img,
                        skill=skill,
                        context_hint=f"File: {doc_name}, Full Page: {pno}, Docling text hint: {snippets}",
                    )
                except Exception as exc:
                    image_flags.append(
                        {"page_no": pno, "status": "full_page_vision_error", "error": str(exc)}
                    )
                    continue
                if vision_out.get("skip") is True:
                    image_flags.append(
                        {
                            "page_no": pno,
                            "status": "full_page_skipped_by_vision",
                            "summary": vision_out.get("summary", ""),
                        }
                    )
                    continue
                summary_json = json.dumps(vision_out, ensure_ascii=False, indent=2)
                image_flags.append(
                    {
                        "page_no": pno,
                        "status": "full_page_extracted_via_vision",
                        "image_type": vision_out.get("image_type"),
                        "model": vision_out.get("_model"),
                        "tokens": vision_out.get("_tokens"),
                    }
                )
                all_chunks.append(
                    ExtractedChunk(
                        chunk_id=make_chunk_id(project_id, doc_name, f"p{pno}_fullvis"),
                        project_id=project_id,
                        doc_name=doc_name,
                        doc_type=doc_type,
                        chunk_type="drawing_summary",
                        section_path=f"Page {pno} Visual",
                        page_or_sheet=pno,
                        chainage_tags=extract_chainages_m(summary_json),
                        text=f"[{doc_name} | Page {pno} | Full-Page Vision]\n{summary_json}",
                        metadata={"vision_extracted": vision_out},
                    )
                )
        finally:
            if lazy_fitz_doc is not None:
                lazy_fitz_doc.close()

    return DocumentExtractionResult(
        project_id=project_id,
        source_file=str(path),
        doc_name=doc_name,
        doc_type=doc_type,
        extractor_used="docling+opencode_vision",
        total_pages_or_sheets=total_pages,
        chunks=all_chunks,
        tables=all_tables,
        image_flags=image_flags,
    )


extract_pdf = extract_docling_file
