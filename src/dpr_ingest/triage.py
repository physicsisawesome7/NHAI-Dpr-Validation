from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import pdfplumber


@dataclass
class PageTriage:
    page_no: int  # 1-based
    char_count: int
    image_count: int
    kind: str  # "digital_text" | "scanned_page" | "index_map"


@dataclass
class PdfTriageReport:
    file_path: str
    total_pages: int
    pages: list[PageTriage]
    needs_ocr: bool
    index_map_pages: list[int]


def triage_pdf(pdf_path: str | Path) -> PdfTriageReport:
    """Fast scan using pdfplumber to classify pages (digital, scanned, or index map)."""
    path = Path(pdf_path)
    pages: list[PageTriage] = []
    needs_ocr = False
    index_map_pages: list[int] = []

    with pdfplumber.open(path) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            stripped = text.strip()
            char_count = len(stripped)
            image_count = len(page.images)
            lower = stripped.lower()

            if (
                image_count > 0
                and ("index map" in lower or "location map" in lower)
                and char_count < 450
            ):
                kind = "index_map"
                index_map_pages.append(idx)
            elif char_count < 30 and image_count > 0:
                kind = "scanned_page"
                needs_ocr = True
            else:
                kind = "digital_text"

            pages.append(
                PageTriage(
                    page_no=idx,
                    char_count=char_count,
                    image_count=image_count,
                    kind=kind,
                )
            )

    return PdfTriageReport(
        file_path=str(path),
        total_pages=len(pages),
        pages=pages,
        needs_ocr=needs_ocr,
        index_map_pages=index_map_pages,
    )
