from __future__ import annotations

import base64
from io import BytesIO
import json
import os
from pathlib import Path
import re
from typing import Any

from dotenv import load_dotenv
import httpx
from PIL import Image

DEFAULT_BASE_URL = "https://opencode.ai/zen/go/v1"
DEFAULT_VISION_MODEL = "deepseek-v4.1-flash"

_SKIP_CAPTION_RE = re.compile(
    r"(?:\bindex\s+map\b|\blocation\s+map\b|\bkey\s+map\b|\broute\s+map\b"
    r"|\bsite\s+photo\b|\btrial\s+pit\b|\btest\s+pit\b|\bphotograph\b|\blogo\b)",
    re.IGNORECASE,
)

_SKILL_PROMPTS: dict[str, str] = {
    "LEAD_CHART": (
        "Extract this highway Material Lead Chart into strict JSON with keys:\n"
        '{"image_type": "LEAD_CHART", "reference_chainage": str|null, '
        '"materials": [{"material": str, "source_location": str, "lead_km": float|null}], '
        '"notes": [str], "summary": str}.\n'
        "Only report values explicitly visible in the image."
    ),
    "TCS_DRAWING": (
        "Extract this Typical Cross Section (TCS) highway engineering drawing into strict JSON:\n"
        '{"image_type": "TCS_DRAWING", "tcs_id": str|null, "title": str|null, '
        '"prow_m": float|null, "carriageway_width_m": float|null, '
        '"paved_shoulder_m": float|null, "earthen_shoulder_m": float|null, '
        '"median_width_m": float|null, "service_road_m": float|null, '
        '"barrier_type": str|null, '
        '"crust_layers": [{"layer": str, "thickness_mm": float|null, "spec": str|null}], '
        '"chainage_table": [{"from_km": str, "to_km": str, "length_m": float|null}], '
        '"notes": [str], "summary": str}.\n'
        "Convert mm dimensions on cross-sections carefully (e.g. 7000 mm = 7.0 m). "
        "Only report values explicitly visible."
    ),
    "GAD_DRAWING": (
        "Extract this bridge/structure General Arrangement Drawing (GAD) into strict JSON:\n"
        '{"image_type": "GAD_DRAWING", "structure_id": str|null, "structure_type": str|null, '
        '"chainage": str|null, "span_arrangement": str|null, "total_length_m": float|null, '
        '"deck_width_m": float|null, "vertical_clearance_m": float|null, '
        '"lateral_clearance_m": float|null, "hfl_m": float|null, "soffit_level_m": float|null, '
        '"skew_angle_deg": float|null, "foundation_type": str|null, '
        '"notes": [str], "summary": str}.\n'
        "Only report values explicitly visible."
    ),
    "PASTED_TABLE_OR_DIAGRAM": (
        "Extract all tabular values, labels, equations, and totals from this engineering table/diagram into strict JSON:\n"
        '{"image_type": "PASTED_TABLE_OR_DIAGRAM", "title": str|null, '
        '"markdown_table": str, "key_metrics": {}, "summary": str}.\n'
        "Only report values explicitly visible."
    ),
    "AUTO_VISUAL": (
        "Classify this image from an Indian National Highway DPR.\n"
        "If it is a decorative photo, site/field photo, logo, or simple geographic location/index map with no engineering design table or dimensions, return ONLY:\n"
        '{"skip": true, "image_type": "PHOTO_OR_MAP", "summary": "<short 1-line description>"}.\n'
        "Otherwise, if it is a Lead Chart, TCS Drawing, Bridge/VUP GAD, Pasted Table Screenshot, or Traffic Flow Diagram, return strict JSON:\n"
        '{"skip": false, "image_type": "LEAD_CHART|TCS_DRAWING|GAD_DRAWING|PASTED_TABLE_OR_DIAGRAM", '
        '"title": str|null, "extracted": {}, "markdown_table": str|null, "summary": str}.\n'
        "Only report values explicitly visible in the image."
    ),
}


def detect_skill_from_context(caption: str, section: str, doc_type: str) -> str | None:
    """Return skill name, 'SKIP', or None (for AUTO_VISUAL) based on text context."""
    combined = f"{doc_type} {section} {caption}".strip()
    if _SKIP_CAPTION_RE.search(combined):
        return "SKIP"
    lower = combined.lower()
    if "lead chart" in lower or "location of material" in lower:
        return "LEAD_CHART"
    if "tcs" in lower or "typical cross section" in lower:
        return "TCS_DRAWING"
    if "gad" in lower or "general arrangement" in lower:
        return "GAD_DRAWING"
    if any(k in lower for k in ("nsdp", "iitpave", "turning movement", "flow diagram", "projected pci")):
        return "PASTED_TABLE_OR_DIAGRAM"
    return None


def _image_to_data_url(image: Image.Image, max_side: int = 2000) -> str:
    img = image.convert("RGB")
    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return {"raw_text": raw_text.strip(), "summary": raw_text.strip()[:400]}


class OpenCodeVisionClient:
    """OpenAI-compatible Vision client for OpenCode Go models."""

    def __init__(self, project_id: str = "default") -> None:
        load_dotenv(".env")
        from src.llm import gateway

        self.use_gemini = gateway.provider() == "vertex"
        self.api_key = os.environ.get("OPENCODE_API_KEY", "").strip()
        if not self.api_key and not self.use_gemini:
            raise RuntimeError("No vision model: configure Vertex ADC (VERTEX_PROJECT) or OPENCODE_API_KEY")
        self.base_url = os.environ.get("OPENCODE_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
        self.model = os.environ.get("OPENCODE_VISION_MODEL", DEFAULT_VISION_MODEL).strip()
        self.session_id = f"nhai-dpr-{project_id}"

    def extract_image(
        self,
        image: Image.Image,
        skill: str | None = None,
        context_hint: str = "",
    ) -> dict[str, Any]:
        chosen_skill = skill if skill in _SKILL_PROMPTS else "AUTO_VISUAL"
        prompt = _SKILL_PROMPTS[chosen_skill]
        if context_hint:
            prompt = f"Document context: {context_hint}\n\n{prompt}"

        if self.use_gemini:
            from io import BytesIO

            from src.llm import gateway

            buf = BytesIO()
            img = image.convert("RGB")
            img.thumbnail((2048, 2048))
            img.save(buf, format="PNG")
            res = gateway.generate(
                prompt + "\nReturn one JSON object only.",
                images=[(buf.getvalue(), "image/png")],
                schema={"type": "object"},
                max_tokens=6000,
                task=f"vision:{chosen_skill}",
            )
            parsed = res.data if isinstance(res.data, dict) else _extract_json_object(res.text)
            parsed["_model"] = res.model
            parsed["_skill"] = chosen_skill
            parsed["_tokens"] = res.tokens_in + res.tokens_out
            return parsed

        data_url = _image_to_data_url(image)
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": data_url}},
                    ],
                }
            ],
            "temperature": 0.0,
            "max_tokens": 8000,
            "reasoning_effort": "low",
            "response_format": {"type": "json_object"},
        }
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "x-opencode-session": self.session_id,
        }
        resp = httpx.post(
            f"{self.base_url}/chat/completions",
            headers=headers,
            json=payload,
            timeout=120.0,
        )
        resp.raise_for_status()
        body = resp.json()
        msg = body["choices"][0]["message"]
        content = (msg.get("content") or "").strip()
        if not content and msg.get("reasoning_content"):
            content = msg["reasoning_content"]
        parsed = _extract_json_object(content)
        parsed["_model"] = self.model
        parsed["_skill"] = chosen_skill
        parsed["_tokens"] = body.get("usage", {}).get("total_tokens")
        return parsed
