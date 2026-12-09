"""Planted mistakes: prove the tests would catch a real bug.

Each entry below is one small, plausible bug (a dropped check, an off-by-one,
a guard turned off). The harness copies the project, plants exactly one bug,
runs the test suite, and requires it to FAIL. A bug the suite does not notice
is a hole in the tests, and the harness exits non-zero.

    python mutation/mutate.py
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

MUTANTS = [
    # queue and back-off
    ("mailguard/queue.py", "if email.id in in_progress or email.conversation in busy:", "if email.id in in_progress:",
     "follow-up does not wait for its conversation"),
    ("mailguard/queue.py", "busy.add(email.conversation)", "pass", "two emails of one conversation started together"),
    ("mailguard/queue.py", "wait = min(self.base * 2 ** (n - 1), self.cap)", "wait = self.base", "back-off does not grow"),
    ("mailguard/queue.py", "free = slots - len(in_progress)", "free = slots", "slots in use ignored"),
    # access
    ("mailguard/access.py", "if person.guest:", "if False:", "guests let in"),
    ("mailguard/access.py", "if not person.enabled:", "if False:", "disabled accounts let in"),
    ("mailguard/access.py", "if work and \"dmarc=pass\" in", "if work or \"dmarc=pass\" in", "personal address trusted without DMARC"),
    ("mailguard/access.py", "return address.lower().rsplit(\"@\", 1)[-1] in self.domains",
     "return any(address.lower().endswith(d) for d in self.domains)", "look-alike domains count as internal"),
    ("mailguard/access.py", "    if missing:\n        return Areas(\"refuse\"", "    if False:\n        return Areas(\"refuse\"",
     "areas the sender lacks are not refused"),
    ("mailguard/access.py", "return Areas(\"answer\", mine, reason=\"every area", "return Areas(\"answer\", named, reason=\"every area",
     "open areas taken from the model"),
    ("mailguard/access.py", "named = frozenset(a for a in (needed or []) if a in source_areas)",
     "named = frozenset(needed or [])", "model may name areas outside the source"),
    # sorter
    ("mailguard/sorter.py", "category = data[\"category\"] if data[\"category\"] in CATEGORIES else \"other\"",
     "category = data[\"category\"]", "unknown categories kept"),
    ("mailguard/sorter.py", "            return Sort(category, source if source is not None else sort.data_source, why)",
     "            pass", "overrides ignored"),
    # copied
    ("mailguard/copied.py", "if _names_pattern(names).search(own_words(email.body)):",
     "if _names_pattern(names).search(email.body):", "names in quoted history count"),
    ("mailguard/copied.py", "    if agent not in cc:\n        return \"set_aside\", \"agent was only in Bcc\"\n", "",
     "Bcc-only mail answered"),
    ("mailguard/copied.py", "(?![{letters}])\", re.I)", "\", re.I)", "names inside longer words count"),
    # prompt
    ("mailguard/prompt.py", "return _FAKE_MARKER.sub(\"[marker removed]\", text)", "return text", "fake markers not defused"),
    ("mailguard/prompt.py", "    while len(blocks) > 1 and", "    while False and", "thread not capped"),
    # locks
    ("mailguard/locks.py", "body = _COMMENTS.sub(\" \", sql).strip()", "body = sql.strip()", "comments not stripped"),
    ("mailguard/locks.py", "    if \";\" in body:\n        raise ToolRefused(\"one statement per query\")\n", "",
     "stacked statements allowed"),
    ("mailguard/locks.py", "if not re.match(r\"(select|with)\\b\", body, re.I) or _WRITE.search(body):",
     "if not re.match(r\"(select|with)\\b\", body, re.I):", "write keywords allowed"),
    ("mailguard/locks.py", "            return sqlite3.SQLITE_DENY\n        if action in _ALLOWED:",
     "            return sqlite3.SQLITE_OK\n        if action in _ALLOWED:", "database layer reads closed tables"),
    ("mailguard/locks.py", "    for name, text in record.files.items():", "    for name, text in {}.items():",
     "written files not scanned"),
    ("mailguard/locks.py", "closed = {t.lower() for area, tables in area_tables.items() if area not in open_areas for t in tables}",
     "closed = {t.lower() for area, tables in area_tables.items() if area not in open_areas for t in tables[:1]}",
     "only the first table of an area closed"),
    # guard
    ("mailguard/guard.py", "        if domain not in internal_domains:", "        if False:", "outside addresses not stopped"),
    ("mailguard/guard.py", "(?<!\\d)(?<!\\d[,.\\-/])", "", "digits inside amounts read as phones"),
    ("mailguard/guard.py", "    normal = text.translate(_DIGITS)", "    normal = text", "Arabic-Indic phone digits missed"),
    ("mailguard/guard.py", "    if asks_back(reply):\n        return []\n", "", "a question back counted as incomplete"),
    ("mailguard/guard.py", "if len(m.strip()) >= 12 and not _VAGUE.match(m.strip())", "if m.strip()", "vague findings kept"),
    # contract and recipients
    ("mailguard/contract.py", "    if len(matches) == 1:", "    if matches:", "ambiguous names resolved to the first match"),
    ("mailguard/contract.py", "        if not directory.internal(entry):\n            return None, \"outside the company\"\n", "",
     "copies to outside addresses allowed"),
    ("mailguard/recipients.py", "(keep if directory.internal(a) else removed).append(a)", "keep.append(a)",
     "reply-all not cut to the company"),
    ("mailguard/recipients.py", "return Delivery(to, cc, tuple(removed), directory.internal(sender))",
     "return Delivery(to, cc, tuple(removed), True)", "outsiders get automatic replies"),
    # spend
    ("mailguard/spend.py", "        if agent in self._stopped:\n            raise", "        if False:\n            raise",
     "stopped agent keeps spending"),
    ("mailguard/spend.py", "        while calls and calls[0] <= now - self.window:", "        while calls:",
     "spend window forgets everything"),
    # pipeline order
    ("mailguard/pipeline.py", "        hits = after_run_scan(tools.record, lock)\n        if hits:",
     "        hits = []\n        if hits:", "after-run scan skipped"),
    ("mailguard/pipeline.py", "        summary = restore(out.summary, self.vault)\n        report = restore(tools.record.files.get(\"report.txt\", \"\"), self.vault)\n\n        domains",
     "        summary = out.summary\n        report = tools.record.files.get(\"report.txt\", \"\")\n\n        domains",
     "codes not restored before the check"),
    ("mailguard/pipeline.py", "            if issues or missed:", "            if issues:", "incomplete retry sent anyway"),
]


def run_suite(cwd: Path) -> bool:
    """True if the suite passes."""
    result = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"],
                            cwd=cwd, capture_output=True, text=True, timeout=300)
    return result.returncode == 0


def main() -> int:
    if not run_suite(ROOT):
        print("the suite fails without any planted mistake; fix that first")
        return 2
    survived = []
    with tempfile.TemporaryDirectory() as tmp:
        for i, (rel, old, new, what) in enumerate(MUTANTS, 1):
            work = Path(tmp) / f"m{i}"
            shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache"))
            target = work / rel
            source = target.read_text(encoding="utf-8")
            if source.count(old) != 1:
                print(f"  ?  #{i:<2} {what}: anchor not found exactly once in {rel}")
                survived.append(what)
                continue
            target.write_text(source.replace(old, new), encoding="utf-8")
            caught = not run_suite(work)
            print(f"  {'✔' if caught else '✘'}  #{i:<2} {what}")
            if not caught:
                survived.append(what)
            shutil.rmtree(work)
    print(f"\n{len(MUTANTS) - len(survived)} of {len(MUTANTS)} planted mistakes caught by the tests")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
