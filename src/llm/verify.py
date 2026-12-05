"""Evidence verification for model output.

A model-produced quote is accepted only if it can be found in the source text
the model was shown (exactly after normalisation, or as a near-verbatim window
with similarity >= threshold). Numeric values a finding relies on must also
appear in the verified quote. Anything that fails is dropped or downgraded by
the caller, so every AI finding that reaches the officer is anchored to text
that really exists on the cited page.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher

_WS = re.compile(r"\s+")
_PUNCT = re.compile(r"[‐-―\-–—_|*#`\"'“”‘’()\[\]{}]")


def norm(s: str) -> str:
    s = (s or "").lower().replace(" ", " ")
    s = _PUNCT.sub(" ", s)
    return _WS.sub(" ", s).strip()


def find_quote(quote: str, source: str, threshold: float = 0.86) -> tuple[bool, float]:
    """Return (verified, score). Exact normalised containment scores 1.0."""
    q, s = norm(quote), norm(source)
    if not q or not s or len(q) < 4:
        return False, 0.0
    if q in s:
        return True, 1.0
    # sliding window over the source with the quote's length, seeded at shared anchors
    n = len(q)
    best = 0.0
    anchors = {m.start() for w in q.split()[:3] if len(w) > 3 for m in re.finditer(re.escape(w), s)}
    if not anchors:
        anchors = set(range(0, max(1, len(s) - n + 1), max(1, n // 2)))
    for a in list(anchors)[:400]:
        for start in (max(0, a - n // 3), a):
            win = s[start:start + n + n // 5]
            r = SequenceMatcher(None, q, win, autojunk=False).ratio()
            if r > best:
                best = r
                if best >= 0.99:
                    return True, best
    return best >= threshold, round(best, 3)


_NUM = re.compile(r"\d+(?:[.,]\d+)*")


def numbers(s: str) -> set[str]:
    return {n.replace(",", "") for n in _NUM.findall(s or "")}


_WORDS = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6", "seven": "7",
          "eight": "8", "nine": "9", "ten": "10", "twelve": "12", "single": "1", "double": "2"}


def _word_numbers(s: str) -> set[str]:
    return {_WORDS[w] for w in re.findall(r"[a-z]+", (s or "").lower()) if w in _WORDS}


def value_in_quote(value: str, quote: str) -> bool:
    """Every number in the claimed value must appear in the quote (e.g. 56.23 km must be quoted, not inferred)."""
    want = numbers(value)
    if not want:
        return norm(value) in norm(quote) if value else False
    have = numbers(quote) | _word_numbers(quote)

    def eq(a: str, b: str) -> bool:
        try:
            return abs(float(a) - float(b)) < 1e-9
        except ValueError:
            return a == b
    return all(any(eq(w, h) for h in have) for w in want)
