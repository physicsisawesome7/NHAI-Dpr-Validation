from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field

Severity = Literal["Critical", "Major", "Minor", "Advisory"]


class SourceRef(BaseModel):
    doc_name: str
    page_or_sheet: str | int = ""
    table_id: str | None = None
    row_idx: int | None = None
    raw_value: str = ""


class CanonicalInterval(BaseModel):
    kind: Literal[
        "tcs",
        "tcs_summary",
        "speed_deviation",
        "highway_section",
        "built_up",
        "curve_speed",
        "generic_chainage",
    ]
    label: str
    from_m: int | None = None
    to_m: int | None = None
    declared_length_m: float | None = None
    extra: dict[str, Any] = Field(default_factory=dict)
    source: SourceRef


class CanonicalStructure(BaseModel):
    category: str  # MJB | MNB | Flyover | VUP | LVUP | SVUP | PUP | FOB | ROB | Culvert
    design_chainage_m: int | None = None
    existing_chainage_m: int | None = None
    span_raw: str = ""
    spans: list[tuple[int, float]] = Field(default_factory=list)
    total_length_m: float | None = None
    deck_width_m: float | None = None
    clearance_m: float | None = None
    skew_deg: float | None = None
    proposal: str = ""
    amount_rs: float | None = None
    source: SourceRef


class CanonicalCostLine(BaseModel):
    sub_estimate_no: str
    description: str
    amount_rs: float | None = None
    amount_cr: float | None = None
    source: SourceRef


class ConsistencyObservation(BaseModel):
    obs_id: str
    suite: str
    severity: Severity
    title: str
    description: str
    evidence_a: SourceRef
    evidence_b: SourceRef | None = None
    delta: str = ""
    suggested_action: str
    review_status: str = "PENDING_OFFICER_REVIEW"
    officer_note: str = ""


class ConsistencyReport(BaseModel):
    project_id: str
    generated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    documents_checked: list[str] = Field(default_factory=list)
    severity_counts: dict[str, int] = Field(default_factory=dict)
    suite_counts: dict[str, int] = Field(default_factory=dict)
    completeness_matrix: list[dict[str, Any]] = Field(default_factory=list)
    observations: list[ConsistencyObservation] = Field(default_factory=list)
