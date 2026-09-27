from __future__ import annotations

import json
import re
from typing import Any

SCALAR = (str, int, float, bool)


def flatten_scalars(obj: Any, prefix: str = "", limit: int = 160) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []

    def walk(x: Any, path: str) -> None:
        if len(out) >= limit:
            return
        if isinstance(x, dict):
            for k, v in x.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(x, list):
            for i, v in enumerate(x[:20]):
                walk(v, f"{path}[{i}]")
        elif isinstance(x, SCALAR) and x not in (None, ""):
            out.append((path, x))

    walk(obj, prefix)
    return out


def context_blob(*objs: Any) -> str:
    return " ".join(json.dumps(x, ensure_ascii=False, default=str) for x in objs if x is not None)


def numeric_tokens(text: str) -> list[str]:
    # Captures dates, percentages, rupee values and standalone numeric quantities.
    return re.findall(r"₹\s?[\d,]+(?:\.\d+)?|\b\d{4}-\d{1,2}-\d{1,2}\b|\b\d+(?:\.\d+)?%|\b\d+(?:\.\d+)?\b", text)


def normalize_number_token(token: str) -> str:
    return token.lower().replace(" ", "").replace(",", "")


def number_is_grounded(token: str, source_text: str, draft_text: str = "") -> bool:
    t = normalize_number_token(token)
    hay = normalize_number_token(source_text + " " + draft_text)
    if t in hay:
        return True

    # Percentages may be represented as decimals in JSON, e.g. 18% <- 0.18.
    if t.endswith("%"):
        try:
            pct = float(t[:-1]) / 100.0
            candidates = {str(pct), f"{pct:.1f}", f"{pct:.2f}", f"{pct:.3f}"}
            return any(c in hay for c in candidates)
        except Exception:
            return False
    return False


def validate_generated_body(
    body: str,
    *,
    category: dict[str, Any] | None,
    merchant: dict[str, Any] | None,
    trigger: dict[str, Any] | None,
    customer: dict[str, Any] | None,
    draft_body: str,
    taboos: list[str],
    max_chars: int = 900,
) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if not body or len(body) > max_chars:
        reasons.append("empty_or_too_long")
        return False, reasons

    lower = body.lower()
    for taboo in taboos:
        if taboo and taboo.lower() in lower:
            reasons.append(f"taboo:{taboo}")

    # One strong CTA is better than several competing asks.
    if body.count("?") > 1:
        reasons.append("multiple_questions")

    source = context_blob(category, merchant, trigger, customer)
    for token in numeric_tokens(body):
        if not number_is_grounded(token, source, draft_body):
            reasons.append(f"ungrounded_number:{token}")

    return not reasons, reasons


def compact_fact_lines(obj: dict[str, Any] | None, prefixes: tuple[str, ...], max_items: int = 5) -> list[str]:
    if not obj:
        return []
    facts = []
    for path, value in flatten_scalars(obj):
        low = path.lower()
        if any(p in low for p in prefixes):
            facts.append(f"{path}={value}")
            if len(facts) >= max_items:
                break
    return facts
