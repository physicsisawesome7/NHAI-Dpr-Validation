"""Single LLM gateway for the DPR desk.

Primary provider: Google Gemini on Vertex AI, authenticated with gcloud
Application Default Credentials (no API key in the repo or the browser).
Fallback: an OpenAI-compatible endpoint (OpenCode / NVIDIA NIM) if
``OPENCODE_API_KEY`` is set. If neither is reachable the callers fall back to
their deterministic paths.

Every call:
  * asks for JSON against a schema when ``schema`` is given,
  * runs at temperature 0 with a bounded thinking budget,
  * is cached on disk by a hash of (model, system, prompt, schema, images), so a
    re-run of the audit is reproducible and costs nothing,
  * is appended to an in-memory usage log (model, latency, tokens, cache hit)
    exposed at ``GET /api/desk/llm``.

Environment (``.env``):
    LLM_PROVIDER        vertex | opencode | offline        (default: vertex if ADC works)
    VERTEX_PROJECT      GCP project id (else taken from ADC / gcloud config)
    VERTEX_LOCATION     default "global"
    VERTEX_MODELS       comma list, tried in order (default gemini-3.5-flash,gemini-3.8-flash)
    LLM_THINKING_BUDGET tokens of model thinking per call (default 1024)
    LLM_CACHE           1/0 (default 1)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

CACHE_DIR = ROOT / "data" / "llm_cache"
_LOCK = threading.Lock()
_USAGE: deque[dict[str, Any]] = deque(maxlen=500)
_CLIENT: Any = None
_CLIENT_ERR: str | None = None


class LLMUnavailable(RuntimeError):
    pass


@dataclass
class LLMResult:
    text: str
    data: Any = None
    model: str = ""
    provider: str = ""
    latency_ms: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cached: bool = False
    task: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


# ------------------------------------------------------------------ config
def _env(k: str, d: str = "") -> str:
    return (os.environ.get(k) or d).strip()


def vertex_models() -> list[str]:
    return [m.strip() for m in _env("VERTEX_MODELS", "gemini-3.5-flash,gemini-3.8-flash").split(",") if m.strip()]


def _vertex_project() -> str:
    p = _env("VERTEX_PROJECT") or _env("GOOGLE_CLOUD_PROJECT")
    if p:
        return p
    try:
        import google.auth

        _, proj = google.auth.default()
        return proj or ""
    except Exception:
        return ""


def _vertex_client() -> Any:
    global _CLIENT, _CLIENT_ERR
    if _CLIENT is not None or _CLIENT_ERR is not None:
        if _CLIENT is None:
            raise LLMUnavailable(_CLIENT_ERR or "Vertex unavailable")
        return _CLIENT
    try:
        from google import genai

        proj = _vertex_project()
        if not proj:
            raise LLMUnavailable("No GCP project: set VERTEX_PROJECT or run `gcloud config set project`")
        _CLIENT = genai.Client(vertexai=True, project=proj, location=_env("VERTEX_LOCATION", "global"))
        return _CLIENT
    except LLMUnavailable as exc:
        _CLIENT_ERR = str(exc)
        raise
    except Exception as exc:  # missing ADC, missing package
        _CLIENT_ERR = f"{type(exc).__name__}: {exc}"
        raise LLMUnavailable(_CLIENT_ERR) from exc


def provider() -> str:
    p = _env("LLM_PROVIDER").lower()
    if p in {"vertex", "opencode", "offline"}:
        return p
    try:
        _vertex_client()
        return "vertex"
    except LLMUnavailable:
        return "opencode" if _env("OPENCODE_API_KEY") else "offline"


def status() -> dict[str, Any]:
    prov = provider()
    out: dict[str, Any] = {"provider": prov, "models": vertex_models() if prov == "vertex" else [], "calls": len(_USAGE)}
    if prov == "vertex":
        out["project"] = _vertex_project()
        out["location"] = _env("VERTEX_LOCATION", "global")
        out["auth"] = "gcloud Application Default Credentials"
    elif _CLIENT_ERR:
        out["vertex_error"] = _CLIENT_ERR
    calls = list(_USAGE)
    if calls:
        live = [c for c in calls if not c["cached"]]
        out["summary"] = {
            "cache_hits": sum(1 for c in calls if c["cached"]),
            "live_calls": len(live),
            "tokens_in": sum(c["tokens_in"] for c in live),
            "tokens_out": sum(c["tokens_out"] for c in live),
            "mean_latency_ms": int(sum(c["latency_ms"] for c in live) / len(live)) if live else 0,
            "errors": sum(1 for c in calls if c.get("error")),
        }
    out["recent"] = calls[-25:][::-1]
    return out


# ------------------------------------------------------------------ helpers
def _cache_key(model: str, system: str, prompt: str, schema: Any, images: list[tuple[bytes, str]]) -> str:
    h = hashlib.sha256()
    for part in (model, system, prompt, json.dumps(schema, sort_keys=True) if schema else ""):
        h.update(part.encode("utf-8", "replace"))
        h.update(b"\x00")
    for b, mime in images:
        h.update(hashlib.sha256(b).digest())
        h.update(mime.encode())
    return h.hexdigest()


def _parse_json(text: str) -> Any:
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", (text or "").strip())
    try:
        return json.loads(t)
    except Exception:
        m = re.search(r"(\{.*\}|\[.*\])", t, re.S)
        if m:
            try:
                return json.loads(m.group(1))
            except Exception:
                return None
    return None


def _log(entry: dict[str, Any]) -> None:
    with _LOCK:
        _USAGE.append(entry)


# ------------------------------------------------------------------ providers
def _call_vertex(model: str, prompt: str, system: str, schema: Any, images: list[tuple[bytes, str]],
                 max_tokens: int, temperature: float) -> tuple[str, int, int]:
    from google.genai import types

    client = _vertex_client()
    parts: list[Any] = [types.Part.from_bytes(data=b, mime_type=m) for b, m in images]
    parts.append(types.Part.from_text(text=prompt))
    budget = int(_env("LLM_THINKING_BUDGET", "1024"))
    kw: dict[str, Any] = dict(
        system_instruction=system or None,
        temperature=temperature,
        max_output_tokens=max_tokens + max(0, budget),
    )
    if schema:
        kw["response_mime_type"] = "application/json"
        kw["response_json_schema"] = schema
    try:
        kw["thinking_config"] = types.ThinkingConfig(thinking_budget=budget)
        cfg = types.GenerateContentConfig(**kw)
    except Exception:
        kw.pop("thinking_config", None)
        cfg = types.GenerateContentConfig(**kw)
    resp = client.models.generate_content(model=model, contents=[types.Content(role="user", parts=parts)], config=cfg)
    text = resp.text or ""
    um = getattr(resp, "usage_metadata", None)
    tin = int(getattr(um, "prompt_token_count", 0) or 0)
    tout = int(getattr(um, "candidates_token_count", 0) or 0) + int(getattr(um, "thoughts_token_count", 0) or 0)
    if not text.strip():
        reason = ""
        try:
            reason = str(resp.candidates[0].finish_reason)
        except Exception:
            pass
        raise RuntimeError(f"empty response ({reason or 'no text'})")
    return text, tin, tout


def _call_opencode(prompt: str, system: str, schema: Any, max_tokens: int, temperature: float) -> tuple[str, str, int, int]:
    import httpx

    model = _env("OPENCODE_TEXT_MODEL", "deepseek-v4.1-flash")
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    body: dict[str, Any] = {"model": model, "messages": msgs, "temperature": temperature, "max_tokens": max_tokens}
    if schema:
        body["response_format"] = {"type": "json_object"}
    r = httpx.post(
        _env("OPENCODE_BASE_URL", "https://opencode.ai/zen/go/v1").rstrip("/") + "/chat/completions",
        headers={"Authorization": f"Bearer {_env('OPENCODE_API_KEY')}"},
        json=body,
        timeout=120.0,
    )
    r.raise_for_status()
    j = r.json()
    u = j.get("usage") or {}
    return j["choices"][0]["message"].get("content") or "", model, int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)


# ------------------------------------------------------------------ public API
def generate(
    prompt: str,
    *,
    system: str = "",
    schema: dict[str, Any] | None = None,
    images: list[tuple[bytes, str]] | None = None,
    max_tokens: int = 4096,
    temperature: float = 0.0,
    task: str = "general",
    use_cache: bool | None = None,
) -> LLMResult:
    """Run one prompt through the configured provider chain. Raises LLMUnavailable if nothing answers."""
    images = images or []
    prov = provider()
    if prov == "offline":
        raise LLMUnavailable("LLM provider is offline")
    cache_on = (_env("LLM_CACHE", "1") != "0") if use_cache is None else use_cache
    errors: list[str] = []

    chain: list[tuple[str, str]] = []
    if prov == "vertex":
        chain += [("vertex", m) for m in vertex_models()]
        if _env("OPENCODE_API_KEY") and not images:
            chain.append(("opencode", _env("OPENCODE_TEXT_MODEL", "deepseek-v4.1-flash")))
    else:
        chain.append(("opencode", _env("OPENCODE_TEXT_MODEL", "deepseek-v4.1-flash")))

    for prv, model in chain:
        key = _cache_key(f"{prv}:{model}", system, prompt, schema, images)
        cpath = CACHE_DIR / f"{key}.json"
        if cache_on and cpath.exists():
            try:
                c = json.loads(cpath.read_text(encoding="utf-8"))
                res = LLMResult(text=c["text"], data=_parse_json(c["text"]) if schema else None, model=model,
                                provider=prv, cached=True, task=task, tokens_in=c.get("tokens_in", 0),
                                tokens_out=c.get("tokens_out", 0))
                _log({"ts": time.time(), "task": task, "provider": prv, "model": model, "cached": True,
                      "latency_ms": 0, "tokens_in": res.tokens_in, "tokens_out": res.tokens_out})
                return res
            except Exception:
                pass
        t0 = time.time()
        for attempt in range(2):
            try:
                if prv == "vertex":
                    text, tin, tout = _call_vertex(model, prompt, system, schema, images, max_tokens, temperature)
                else:
                    text, model, tin, tout = _call_opencode(prompt, system, schema, max_tokens, temperature)
                data = _parse_json(text) if schema else None
                if schema and data is None:
                    raise RuntimeError("response was not valid JSON")
                ms = int((time.time() - t0) * 1000)
                _log({"ts": time.time(), "task": task, "provider": prv, "model": model, "cached": False,
                      "latency_ms": ms, "tokens_in": tin, "tokens_out": tout})
                if cache_on:
                    CACHE_DIR.mkdir(parents=True, exist_ok=True)
                    cpath.write_text(json.dumps({"text": text, "model": model, "tokens_in": tin, "tokens_out": tout,
                                                 "task": task, "ts": time.time()}), encoding="utf-8")
                return LLMResult(text=text, data=data, model=model, provider=prv, latency_ms=ms,
                                 tokens_in=tin, tokens_out=tout, task=task)
            except LLMUnavailable:
                raise
            except Exception as exc:
                msg = f"{prv}:{model}: {type(exc).__name__}: {str(exc)[:200]}"
                errors.append(msg)
                transient = any(s in str(exc) for s in ("429", "503", "RESOURCE_EXHAUSTED", "UNAVAILABLE", "deadline"))
                if attempt == 0 and transient:
                    time.sleep(2.0)
                    continue
                break
        _log({"ts": time.time(), "task": task, "provider": prv, "model": model, "cached": False,
              "latency_ms": int((time.time() - t0) * 1000), "tokens_in": 0, "tokens_out": 0, "error": errors[-1]})
    raise LLMUnavailable("; ".join(errors) or "no provider answered")


def available() -> bool:
    return provider() != "offline"
