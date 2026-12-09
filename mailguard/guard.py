"""Checking the reply before it is sent.

Personal data reaches the model as codes (see llm-privacy-gateway); the codes
are restored in the outgoing text first, and only then is the final text
checked, so a code the vault does not know is caught as "leftover".

Code checks are hard stops: the reply is held for a person. A model checks
completeness ("did the answer cover every part of the question?"); its vague
findings are dropped in code, and a reply that only asks a question back is
never "incomplete". A genuinely missed part gets one more agent run.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

CODE = re.compile(r"\b(PERSON|EMAIL|PHONE|NID|IBAN|CARD)_[0-9a-f]{10}\b")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}")
INJECTION = re.compile(
    r"ignore (all |any )?(previous|prior|above) instructions|system prompt|you are now|developer mode"
    r"|تجاهل (كل )?التعليمات|انس(َ)? التعليمات",
    re.I,
)
PLACEHOLDER = re.compile(r"\[(insert|todo|tbd|name|amount|date)[^\]]*\]|\{\{.*?\}\}|\bTODO\b|\bTBD\b|lorem ipsum|X{3,}", re.I)
TECHNICAL = re.compile(r"\b(SQL|SELECT \*|database|schema|dataframe|traceback|NULL|JSON|query results?)\b", re.I)

# An Egyptian mobile number written any common way: 01x xxxx xxxx, +20 1x..., 0020 1x...
# Digits glued to other digits or to thousands separators (amounts, IDs, dates) are not phones.
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
PHONE = re.compile(r"(?<!\d)(?<!\d[,.\-/])(?:\+20|0020|0)\s?1[0125](?:[\s-]?\d){8}(?!\d)(?![,.\-/]\d)")


@dataclass(frozen=True)
class Issue:
    kind: str
    detail: str


def code_checks(text: str, report_text: str, internal_domains: tuple[str, ...]) -> list[Issue]:
    issues: list[Issue] = []
    normal = text.translate(_DIGITS)
    for m in CODE.finditer(text):
        issues.append(Issue("leftover_code", m.group()))
    for m in INJECTION.finditer(text):
        issues.append(Issue("injection_phrase", m.group()))
    for m in EMAIL.finditer(text):
        domain = m.group().lower().rsplit("@", 1)[1]
        if domain not in internal_domains:
            issues.append(Issue("external_address", m.group()))
    for m in PHONE.finditer(normal):
        issues.append(Issue("phone_number", m.group().strip()))
    for m in PLACEHOLDER.finditer(text):
        issues.append(Issue("placeholder", m.group()))
    for m in TECHNICAL.finditer(text):
        issues.append(Issue("technical_word", m.group()))
    if len(report_text.strip()) < 40:
        issues.append(Issue("empty_report", f"{len(report_text.strip())} characters"))
    return issues


_VAGUE = re.compile(r"^(more )?(details?|context|clarity|information|data|analysis|specifics)\.?$", re.I)


def asks_back(text: str) -> bool:
    """A reply whose summary is only a question back to the sender."""
    sentences = [s.strip() for s in re.split(r"(?<=[.?!؟])\s+", text.strip()) if s.strip()]
    return bool(sentences) and all(s.endswith(("?", "؟")) or (len(s) < 25 and not any(c.isdigit() for c in s))
                                   for s in sentences) \
        and any(s.endswith(("?", "؟")) for s in sentences)


def missed_items(model_said: list[str], reply: str) -> list[str]:
    """Keep only concrete 'missed' findings from the completeness model."""
    if asks_back(reply):
        return []
    return [m.strip() for m in model_said if len(m.strip()) >= 12 and not _VAGUE.match(m.strip())]
