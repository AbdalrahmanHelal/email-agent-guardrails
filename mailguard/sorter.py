"""Sorting an email: a small model proposes, code validates and overrides.

The model must return strict JSON {category, data_source, reason}. Anything
else is a failure: the email stays unread and goes into back-off. Values outside
the allowed sets are corrected in code, and a few deterministic rules run after
the model so that neither the model nor a crafted email can overrule them.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

CATEGORIES = ("question", "handoff", "capabilities", "other")


class SortError(Exception):
    """The sorter's answer could not be used; retry later."""


@dataclass(frozen=True)
class Sort:
    category: str
    data_source: str
    reason: str


def parse(raw: str, sources: tuple[str, ...]) -> Sort:
    try:
        data = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise SortError(f"not JSON: {exc}") from None
    if not isinstance(data, dict) or not {"category", "data_source"} <= data.keys():
        raise SortError("missing fields")
    category = data["category"] if data["category"] in CATEGORIES else "other"
    source = data["data_source"]
    allowed = set(sources) | {"both", "none"}
    if source not in allowed:
        source = "both" if category == "question" else "none"
    return Sort(category, source, str(data.get("reason", ""))[:300])


# Deterministic overrides, checked in order after the model.
# (pattern over subject + the sender's own words, category, data_source or None to keep)
OVERRIDES: list[tuple[re.Pattern, str, str | None, str]] = [
    (re.compile(r"\b(open|raise|create)\s+(a\s+)?ticket\b|افتح\s+تذكرة", re.I),
     "question", "customer_care", "ticket requests go to customer care"),
    (re.compile(r"\b(create|prepare|draft)\s+(an?\s+)?(offer|quotation)\b|اعمل\s+عرض", re.I),
     "handoff", "none", "offer creation is done by another system"),
]


def override(sort: Sort, text: str) -> Sort:
    for pattern, category, source, why in OVERRIDES:
        if pattern.search(text):
            return Sort(category, source if source is not None else sort.data_source, why)
    return sort
