from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from .chainage import extract_chainages_m, make_chunk_id
from .models import DocumentExtractionResult, ExtractedChunk
from .vision_client import OpenCodeVisionClient, detect_skill_from_context


def extract_image_file(
    image_path: str | Path,
    project_id: str,
    doc_type: str = "dpr_image",
) -> DocumentExtractionResult:
    """Extract a standalone image (GAD/TCS/Lead Chart/Table screenshot) via OpenCode Vision."""
    path = Path(image_path).resolve()
    doc_name = path.name
    pil_img = Image.open(path)
    w, h = pil_img.size

    skill = detect_skill_from_context(path.stem, "", doc_type)
    if skill == "SKIP":
        flag = {"size": [w, h], "status": "skipped_map_or_photo"}
        chunk = ExtractedChunk(
            chunk_id=make_chunk_id(project_id, doc_name, "img_skip"),
            project_id=project_id,
            doc_name=doc_name,
            doc_type=doc_type,
            chunk_type="completeness_flag",
            section_path="Standalone Image",
            page_or_sheet=1,
            text=f"[{doc_name}] Map/Photo image present (skipped Vision extraction).",
            metadata=flag,
        )
        return DocumentExtractionResult(
            project_id=project_id,
            source_file=str(path),
            doc_name=doc_name,
            doc_type=doc_type,
            extractor_used="opencode_vision",
            total_pages_or_sheets=1,
            chunks=[chunk],
            image_flags=[flag],
        )

    client = OpenCodeVisionClient(project_id=project_id)
    vision_out = client.extract_image(
        pil_img, skill=skill, context_hint=f"Standalone image file: {doc_name}"
    )
    summary_json = json.dumps(vision_out, ensure_ascii=False, indent=2)
    flag = {
        "size": [w, h],
        "status": "extracted_via_vision",
        "image_type": vision_out.get("image_type"),
        "model": vision_out.get("_model"),
        "tokens": vision_out.get("_tokens"),
    }
    chunk = ExtractedChunk(
        chunk_id=make_chunk_id(project_id, doc_name, "img_vis"),
        project_id=project_id,
        doc_name=doc_name,
        doc_type=doc_type,
        chunk_type="drawing_summary",
        section_path=vision_out.get("image_type") or "Standalone Image",
        page_or_sheet=1,
        chainage_tags=extract_chainages_m(summary_json),
        text=f"[{doc_name} | Standalone Vision ({vision_out.get('image_type', 'VISUAL')})]\n{summary_json}",
        metadata={"vision_extracted": vision_out},
    )
    return DocumentExtractionResult(
        project_id=project_id,
        source_file=str(path),
        doc_name=doc_name,
        doc_type=doc_type,
        extractor_used="opencode_vision",
        total_pages_or_sheets=1,
        chunks=[chunk],
        image_flags=[flag],
    )
