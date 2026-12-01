from __future__ import annotations

from io import BytesIO
import json
from pathlib import Path
from typing import Any

from PIL import Image
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from .chainage import extract_chainages_m, make_chunk_id
from .models import DocumentExtractionResult, ExtractedChunk, ExtractedTable
from .table_utils import build_table_record_and_chunks, clean_cell
from .vision_client import OpenCodeVisionClient


def _iter_shapes_recursive(shapes: Any) -> list[Any]:
    out: list[Any] = []
    for sh in shapes:
        if sh.shape_type == MSO_SHAPE_TYPE.GROUP:
            out.extend(_iter_shapes_recursive(sh.shapes))
        else:
            out.append(sh)
    return out


def extract_pptx(
    pptx_path: str | Path,
    project_id: str,
    doc_type: str = "dpr_pptx",
    use_vision_for_image_only_slides: bool = True,
    table_chunk_rows: int = 20,
) -> DocumentExtractionResult:
    """Extract slides, tables, speaker notes, and image-only slides from PPTX."""
    path = Path(pptx_path).resolve()
    doc_name = path.name
    prs = Presentation(str(path))
    vision_client = (
        OpenCodeVisionClient(project_id=project_id)
        if use_vision_for_image_only_slides
        else None
    )

    all_tables: list[ExtractedTable] = []
    all_chunks: list[ExtractedChunk] = []
    image_flags: list[dict[str, Any]] = []

    for slide_no, slide in enumerate(prs.slides, start=1):
        shapes = _iter_shapes_recursive(slide.shapes)
        slide_title = ""
        if slide.shapes.title and slide.shapes.title.text:
            slide_title = clean_cell(slide.shapes.title.text)

        text_lines: list[str] = []
        slide_tables: list[list[list[str]]] = []
        slide_pics: list[Any] = []

        for sh in shapes:
            if sh.has_table:
                tbl_rows: list[list[str]] = []
                for row in sh.table.rows:
                    cleaned = [clean_cell(c.text) for c in row.cells]
                    if any(cleaned):
                        tbl_rows.append(cleaned)
                if tbl_rows:
                    slide_tables.append(tbl_rows)
            elif sh.has_text_frame:
                for para in sh.text_frame.paragraphs:
                    txt = clean_cell(para.text)
                    if txt:
                        text_lines.append(txt)
            elif sh.shape_type == MSO_SHAPE_TYPE.PICTURE:
                slide_pics.append(sh)

        notes_text = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes_text = clean_cell(slide.notes_slide.notes_text_frame.text)

        if not slide_title and text_lines:
            slide_title = text_lines[0][:100]
        section_label = slide_title or f"Slide {slide_no}"

        # Text & speaker notes chunk (skip tiny title-only stub when slide already has tables)
        body = "\n".join(text_lines).strip()
        if notes_text:
            body = f"{body}\n[Speaker Notes]: {notes_text}".strip()
        if body and (not slide_tables or len(body) > 140):
            full_text = f"[{doc_name} | Slide {slide_no} | {section_label}]\n{body}"
            all_chunks.append(
                ExtractedChunk(
                    chunk_id=make_chunk_id(project_id, doc_name, f"s{slide_no}_txt"),
                    project_id=project_id,
                    doc_name=doc_name,
                    doc_type=doc_type,
                    chunk_type="slide",
                    section_path=section_label,
                    page_or_sheet=slide_no,
                    chainage_tags=extract_chainages_m(body),
                    text=full_text,
                    metadata={"pic_count": len(slide_pics)},
                )
            )

        # Native PPT tables
        for t_idx, tbl_rows in enumerate(slide_tables, start=1):
            headers = tbl_rows[0]
            data_rows = tbl_rows[1:]
            table_id = f"{Path(doc_name).stem}_s{slide_no}_t{t_idx}"
            table_rec, tbl_chunks = build_table_record_and_chunks(
                project_id=project_id,
                doc_name=doc_name,
                doc_type=doc_type,
                chunk_type="slide",
                table_id=table_id,
                page_or_sheet=slide_no,
                section_path=section_label,
                headers=headers,
                rows=data_rows,
                id_prefix=f"s{slide_no}_t{t_idx}",
                label_prefix=f"[{doc_name} | Slide {slide_no} | Table {t_idx} ({section_label}) | Batch {{batch}}/{{total}}]",
                batch_size=table_chunk_rows,
            )
            all_tables.append(table_rec)
            all_chunks.extend(tbl_chunks)

        # Vision fallback ONLY for textless, tableless image-only slides (e.g. pasted table slides)
        if not text_lines and not slide_tables and slide_pics:
            for p_idx, pic_shape in enumerate(slide_pics, start=1):
                pil_img = Image.open(BytesIO(pic_shape.image.blob))
                w, h = pil_img.size
                if w < 120 or h < 120:
                    continue
                if vision_client is None:
                    image_flags.append(
                        {"slide_no": slide_no, "pic_idx": p_idx, "status": "vision_disabled"}
                    )
                    continue
                vision_out = vision_client.extract_image(
                    pil_img,
                    skill=None,
                    context_hint=f"PPTX File: {doc_name}, Slide {slide_no} (image-only slide, no text or native tables)",
                )
                if vision_out.get("skip") is True:
                    image_flags.append(
                        {
                            "slide_no": slide_no,
                            "pic_idx": p_idx,
                            "status": "skipped_by_vision_classifier",
                            "summary": vision_out.get("summary", ""),
                        }
                    )
                    continue
                summary_json = json.dumps(vision_out, ensure_ascii=False, indent=2)
                image_flags.append(
                    {
                        "slide_no": slide_no,
                        "pic_idx": p_idx,
                        "status": "extracted_via_vision",
                        "image_type": vision_out.get("image_type"),
                        "tokens": vision_out.get("_tokens"),
                    }
                )
                all_chunks.append(
                    ExtractedChunk(
                        chunk_id=make_chunk_id(
                            project_id, doc_name, f"s{slide_no}_pic{p_idx}"
                        ),
                        project_id=project_id,
                        doc_name=doc_name,
                        doc_type=doc_type,
                        chunk_type="drawing_summary",
                        section_path=section_label,
                        page_or_sheet=slide_no,
                        chainage_tags=extract_chainages_m(summary_json),
                        text=f"[{doc_name} | Slide {slide_no} | Image-Only Slide Vision]\n{summary_json}",
                        metadata={"vision_extracted": vision_out},
                    )
                )
        elif slide_pics:
            image_flags.append(
                {
                    "slide_no": slide_no,
                    "pic_count": len(slide_pics),
                    "status": "ignored_image_on_text_slide",
                }
            )

    return DocumentExtractionResult(
        project_id=project_id,
        source_file=str(path),
        doc_name=doc_name,
        doc_type=doc_type,
        extractor_used="python-pptx+opencode_vision",
        total_pages_or_sheets=len(prs.slides),
        chunks=all_chunks,
        tables=all_tables,
        image_flags=image_flags,
    )
