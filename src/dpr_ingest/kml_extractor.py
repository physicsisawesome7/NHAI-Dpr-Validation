from __future__ import annotations

import math
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

from .chainage import extract_chainages_m, make_chunk_id
from .models import DocumentExtractionResult, ExtractedChunk
from .table_utils import build_table_record_and_chunks, clean_cell

_EARTH_RADIUS_M = 6_371_000.0


def _haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    return 2.0 * _EARTH_RADIUS_M * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))


def _parse_coord_list(raw: str) -> list[tuple[float, float, float]]:
    coords: list[tuple[float, float, float]] = []
    for token in raw.strip().split():
        parts = token.split(",")
        if len(parts) >= 2:
            lon = float(parts[0])
            lat = float(parts[1])
            alt = float(parts[2]) if len(parts) >= 3 and parts[2] else 0.0
            coords.append((lon, lat, alt))
    return coords


def _linestring_length_m(coords: list[tuple[float, float, float]]) -> float:
    total = 0.0
    for (lon1, lat1, _), (lon2, lat2, _) in zip(coords, coords[1:]):
        total += _haversine_m(lon1, lat1, lon2, lat2)
    return total


def _read_kml_bytes(path: Path) -> tuple[str, bytes]:
    if path.suffix.lower() == ".kmz":
        with zipfile.ZipFile(path, "r") as zf:
            kml_names = [n for n in zf.namelist() if n.lower().endswith(".kml")]
            if not kml_names:
                raise ValueError(f"No .kml file found inside {path.name}")
            chosen = "doc.kml" if "doc.kml" in kml_names else kml_names[0]
            return chosen, zf.read(chosen)
    return path.name, path.read_bytes()


def extract_kml_or_kmz(
    geo_path: str | Path,
    project_id: str,
    doc_type: str = "alignment_kmz",
) -> DocumentExtractionResult:
    """Extract alignment placemarks, coordinates, and Haversine length from KMZ/KML."""
    path = Path(geo_path).resolve()
    doc_name = path.name
    inner_kml, kml_bytes = _read_kml_bytes(path)
    root = ET.fromstring(kml_bytes)

    placemark_rows: list[list[str]] = []
    total_line_length_m = 0.0
    line_count = 0
    point_count = 0

    for pm in root.iter():
        if not pm.tag.endswith("Placemark"):
            continue
        name = ""
        desc = ""
        for child in pm:
            if child.tag.endswith("name") and child.text:
                name = clean_cell(child.text)
            elif child.tag.endswith("description") and child.text:
                desc = clean_cell(child.text)

        geom_type = "Unknown"
        coords: list[tuple[float, float, float]] = []
        for el in pm.iter():
            if el.tag.endswith("LineString"):
                geom_type = "LineString"
            elif el.tag.endswith("Point") and geom_type == "Unknown":
                geom_type = "Point"
            elif el.tag.endswith("Polygon") and geom_type == "Unknown":
                geom_type = "Polygon"
            if el.tag.endswith("coordinates") and el.text:
                coords.extend(_parse_coord_list(el.text))

        if geom_type == "LineString" and len(coords) >= 2:
            line_count += 1
            seg_len = _linestring_length_m(coords)
            total_line_length_m += seg_len
            start = f"{coords[0][1]:.6f}, {coords[0][0]:.6f}"
            end = f"{coords[-1][1]:.6f}, {coords[-1][0]:.6f}"
            placemark_rows.append(
                [
                    name or f"Line_{line_count}",
                    geom_type,
                    str(len(coords)),
                    f"{seg_len:.2f}",
                    f"{seg_len / 1000.0:.3f}",
                    start,
                    end,
                    desc[:120],
                ]
            )
        elif coords:
            point_count += 1
            start = f"{coords[0][1]:.6f}, {coords[0][0]:.6f}"
            placemark_rows.append(
                [
                    name or f"Point_{point_count}",
                    geom_type,
                    str(len(coords)),
                    "0.00",
                    "0.000",
                    start,
                    start,
                    desc[:120],
                ]
            )

    headers = [
        "Placemark Name",
        "Geometry",
        "Vertices",
        "Length (m)",
        "Length (km)",
        "Start (Lat, Lon)",
        "End (Lat, Lon)",
        "Description",
    ]
    table_id = f"{Path(doc_name).stem}_placemarks"
    table_rec, tbl_chunks = build_table_record_and_chunks(
        project_id=project_id,
        doc_name=doc_name,
        doc_type=doc_type,
        chunk_type="table",
        table_id=table_id,
        page_or_sheet=inner_kml,
        section_path="Alignment Placemarks",
        headers=headers,
        rows=placemark_rows,
        id_prefix="kmz_tbl",
        caption=f"total_line_length_km={total_line_length_m / 1000.0:.3f}; lines={line_count}; points={point_count}",
        label_prefix=f"[{doc_name} | {inner_kml} | Alignment Geometry | Batch {{batch}}/{{total}}]",
    )

    line_summaries = [
        f"  - {r[0]}: {r[4]} km ({r[2]} vertices, {r[5]} -> {r[6]})"
        for r in placemark_rows
        if r[1] == "LineString"
    ]
    summary_text = (
        f"[{doc_name} | {inner_kml} | Alignment Summary]\n"
        f"LineStrings: {line_count}, Points: {point_count}\n"
        + ("\n".join(line_summaries) if line_summaries else "No LineStrings found.")
    )
    summary_chunk = ExtractedChunk(
        chunk_id=make_chunk_id(project_id, doc_name, "kmz_summary"),
        project_id=project_id,
        doc_name=doc_name,
        doc_type=doc_type,
        chunk_type="text",
        section_path="Alignment Summary",
        page_or_sheet=inner_kml,
        chainage_tags=extract_chainages_m(summary_text),
        text=summary_text,
        metadata={
            "inner_kml": inner_kml,
            "line_count": line_count,
            "point_count": point_count,
            "combined_linestrings_km": round(total_line_length_m / 1000.0, 4),
        },
    )

    chunks = [summary_chunk] + (tbl_chunks if placemark_rows else [])
    tables = [table_rec] if placemark_rows else []

    return DocumentExtractionResult(
        project_id=project_id,
        source_file=str(path),
        doc_name=doc_name,
        doc_type=doc_type,
        extractor_used="kml_haversine",
        total_pages_or_sheets=1,
        chunks=chunks,
        tables=tables,
    )
