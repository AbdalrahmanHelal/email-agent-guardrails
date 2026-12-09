"""The agent's output contract, parsed in code.

    === SUMMARY ===
    ...short answer for the email body...
    === END SUMMARY ===
    REPORT_NAME: Sales by project, Q3
    SEND_TO: Laila Hassan            (optional, at most 10; internal only)
    SCHEDULE: weekly mon 09:00        (optional)

Everything the agent "decides" here is a request: who may receive a copy is
checked against the directory, never taken on the agent's word.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .access import Directory

MAX_SEND_TO = 10
_SUMMARY = re.compile(r"=== SUMMARY ===\s*(.*?)\s*=== END SUMMARY ===", re.S)
_SCHEDULE = re.compile(r"^(daily|weekly (mon|tue|wed|thu|fri|sat|sun)|monthly ([1-9]|1\d|2[0-8])) ([01]\d|2[0-3]):[0-5]\d$")


class ContractError(Exception):
    pass


@dataclass
class Output:
    summary: str
    report_name: str
    send_to: list[str] = field(default_factory=list)       # resolved internal addresses
    rejected: list[str] = field(default_factory=list)      # SEND_TO entries refused, with why
    schedule: str | None = None


def parse(text: str, directory: Directory) -> Output:
    m = _SUMMARY.search(text)
    if not m or not m.group(1).strip():
        raise ContractError("no summary between the markers")
    lines = dict_lines(text[m.end():])
    name = lines.get("REPORT_NAME", [""])[0].strip()
    if not name:
        raise ContractError("no REPORT_NAME")
    out = Output(summary=m.group(1).strip(), report_name=name[:120])
    for entry in lines.get("SEND_TO", []):
        entry = entry.strip()
        if len(out.send_to) >= MAX_SEND_TO:
            out.rejected.append(f"{entry}: more than {MAX_SEND_TO} recipients")
            continue
        address, why = _resolve(entry, directory)
        if address and address not in out.send_to:
            out.send_to.append(address)
        elif why:
            out.rejected.append(f"{entry}: {why}")
    schedule = lines.get("SCHEDULE", [None])[0]
    if schedule is not None:
        schedule = " ".join(schedule.lower().split())
        if _SCHEDULE.match(schedule):
            out.schedule = schedule
        else:
            out.rejected.append(f"SCHEDULE {schedule}: not understood")
    return out


def dict_lines(text: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([A-Z_]+):\s*(.*)$", line)
        if m:
            out.setdefault(m.group(1), []).append(m.group(2))
    return out


def _resolve(entry: str, directory: Directory) -> tuple[str | None, str]:
    if "@" in entry:
        if not directory.internal(entry):
            return None, "outside the company"
        person = directory.lookup(entry)
        if person is None or not person.enabled or person.guest:
            return None, "not an active member"
        return person.address, ""
    matches = directory.by_name(entry)
    if len(matches) == 1:
        return matches[0].address, ""
    return None, "no one by that name" if not matches else f"{len(matches)} people share that name"
