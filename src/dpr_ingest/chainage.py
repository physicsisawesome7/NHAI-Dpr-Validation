from __future__ import annotations

import re

# Matches formats like "116+670", "116+670.00m", "Km 123.450", "Ch. 140+940"
_PLUS_RE = re.compile(r"(?<!\d)(\d{1,3})\s*\+\s*(\d{3}(?:\.\d+)?)(?!\d)")
_KM_DEC_RE = re.compile(r"(?:km|ch\.?|chainage)\s*[:=\-]?\s*(\d{1,3})\.(\d{3})(?!\d)", re.IGNORECASE)


def extract_chainages_m(text: str) -> list[int]:
    """Extract unique chainages normalized to integer meters (e.g. '116+670' -> 116670)."""
    if not text:
        return []
    found: set[int] = set()
    for km_str, m_str in _PLUS_RE.findall(text):
        km = int(km_str)
        m = int(round(float(m_str)))
        if 0 <= m < 1000:
            found.add(km * 1000 + m)
    for km_str, m_str in _KM_DEC_RE.findall(text):
        found.add(int(km_str) * 1000 + int(m_str))
    return sorted(found)


def make_chunk_id(project_id: str, doc_name: str, suffix: str) -> str:
    import hashlib

    raw = f"{project_id}::{doc_name}::{suffix}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
