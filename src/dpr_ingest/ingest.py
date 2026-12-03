from __future__ import annotations

import argparse
from pathlib import Path

from .project_store import ProjectWorkspace
from .qdrant_store import ProjectQdrantStore

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


def ingest_file(
    project_id: str,
    file_path: str | Path,
    doc_type: str | None = None,
    base_dir: str | Path = "data/projects",
    include_hidden: bool = False,
    sheets: list[str] | None = None,
    use_vision: bool = True,
    do_ocr: bool = False,
    page_range: tuple[int, int] | None = None,
) -> dict:
    path = Path(file_path).resolve()
    ext = path.suffix.lower()
    workspace = ProjectWorkspace(project_id=project_id, base_dir=base_dir)

    if ext in {".pdf", ".docx"}:
        from .pdf_extractor import extract_docling_file

        resolved_type = doc_type or ("dpr_pdf" if ext == ".pdf" else "dpr_docx")
        result = extract_docling_file(
            path,
            project_id=workspace.project_id,
            doc_type=resolved_type,
            use_vision_for_images=use_vision,
            do_docling_ocr=do_ocr,
            page_range=page_range,
        )
    elif ext in {".xlsx", ".xlsm"}:
        from .excel_extractor import extract_excel

        resolved_type = doc_type or "dpr_excel"
        result = extract_excel(
            path,
            project_id=workspace.project_id,
            doc_type=resolved_type,
            include_hidden=include_hidden,
            sheet_names=sheets,
        )
    elif ext == ".pptx":
        from .pptx_extractor import extract_pptx

        resolved_type = doc_type or "dpr_pptx"
        result = extract_pptx(
            path,
            project_id=workspace.project_id,
            doc_type=resolved_type,
            use_vision_for_image_only_slides=use_vision,
        )
    elif ext in {".kmz", ".kml"}:
        from .kml_extractor import extract_kml_or_kmz

        resolved_type = doc_type or "alignment_kmz"
        result = extract_kml_or_kmz(
            path,
            project_id=workspace.project_id,
            doc_type=resolved_type,
        )
    elif ext == ".csv":
        from .csv_extractor import extract_csv

        resolved_type = doc_type or "dpr_csv"
        result = extract_csv(
            path,
            project_id=workspace.project_id,
            doc_type=resolved_type,
        )
    elif ext in IMAGE_EXTENSIONS:
        from .image_extractor import extract_image_file

        resolved_type = doc_type or "dpr_image"
        result = extract_image_file(
            path,
            project_id=workspace.project_id,
            doc_type=resolved_type,
        )
    else:
        raise ValueError(f"Unsupported file extension for ingest.py: {ext}")

    json_path = workspace.save_extraction(result)

    store = ProjectQdrantStore(workspace)
    try:
        upserted = store.upsert_document(result)
        total_points = store.count()
        qdrant_col = store.collection_name
        qdrant_loc = store.location
    finally:
        store.close()

    return {
        "project_id": workspace.project_id,
        "doc_name": result.doc_name,
        "doc_type": resolved_type,
        "extractor": result.extractor_used,
        "pages_or_sheets": result.total_pages_or_sheets,
        "tables": len(result.tables),
        "image_flags": len(result.image_flags),
        "chunks_upserted": upserted,
        "total_project_vectors": total_points,
        "extracted_json": str(json_path),
        "qdrant_dir": str(workspace.qdrant_dir),
        "qdrant_collection": qdrant_col,
        "qdrant_url": qdrant_loc,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Extract a DPR file (.pdf, .docx, .xlsx, .pptx, .kmz, .kml, .csv, images), "
            "embed chunks, and store in per-project local Qdrant."
        )
    )
    parser.add_argument("--project", required=True, help="Project ID (folder name)")
    parser.add_argument("--file", required=True, help="Path to DPR file")
    parser.add_argument("--doc-type", default=None, help="Document role label")
    parser.add_argument("--base-dir", default="data/projects", help="Projects root dir")
    parser.add_argument("--no-vision", action="store_true", help="Disable Vision API fallback")
    parser.add_argument("--ocr", action="store_true", help="Enable Docling OCR for scanned PDFs")
    parser.add_argument(
        "--pages",
        default=None,
        help="Optional 1-based page range for PDFs, e.g. 1-2",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include hidden Excel sheets (useful for Curve Reports calculation tabs)",
    )
    parser.add_argument(
        "--sheets",
        nargs="*",
        default=None,
        help="Optional explicit list of Excel sheet names to extract",
    )
    args = parser.parse_args()

    page_range = None
    if args.pages:
        parts = [int(x.strip()) for x in args.pages.split("-", 1)]
        page_range = (parts[0], parts[1] if len(parts) > 1 else parts[0])

    summary = ingest_file(
        project_id=args.project,
        file_path=args.file,
        doc_type=args.doc_type,
        base_dir=args.base_dir,
        include_hidden=args.include_hidden,
        sheets=args.sheets,
        use_vision=not args.no_vision,
        do_ocr=args.ocr,
        page_range=page_range,
    )
    for k, v in summary.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
