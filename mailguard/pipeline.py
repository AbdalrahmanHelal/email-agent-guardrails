"""One poll of one mailbox: every step from an unread email to a sent reply.

The models are plain callables, so the whole pipeline runs offline with fake
ones (see demo/). Every decision that matters (who may ask, which data opens,
who receives the reply, whether it is sent) is taken in code; the models
only sort, read and write.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from . import access, contract, copied, guard, prompt, sorter
from .codes import restore
from .locks import Lock, RunRecord, ToolCall, ToolRefused, after_run_scan, run_query
from .mailbox import Email, Mailbox, Reply
from .queue import Backoff, pick
from .recipients import reply_all
from .spend import SpendCapReached, SpendGuard


@dataclass
class Source:
    name: str
    areas: frozenset[str]


@dataclass
class Config:
    agent: str                         # the agent's own address
    names: tuple[str, ...]             # how colleagues address it, in English and Arabic
    sources: dict[str, Source]
    area_tables: dict[str, tuple[str, ...]]
    db_path: str
    other_agents: tuple[str, ...] = ()
    rules: list[str] = field(default_factory=list)
    slots: int = 2


@dataclass
class Outcome:
    email: str
    verdict: str        # answered | draft | set_aside | silent | refused | retry_later | waiting |
    #                     held_for_review | blocked | handoff | ignored | capabilities
    reason: str
    detail: dict = field(default_factory=dict)


class Tools:
    """What the agent may use during one run. Every call is recorded."""

    def __init__(self, db_path: str, lock: Lock):
        self.db_path, self.lock = db_path, lock
        self.record = RunRecord()
        self.results: dict[str, list[tuple]] = {}

    def sql(self, query: str) -> list[tuple]:
        call = ToolCall("sql", query)
        self.record.calls.append(call)
        try:
            rows = run_query(self.db_path, query, self.lock)
        except ToolRefused as exc:
            call.refused = str(exc)
            raise
        self.results[query] = rows
        return rows

    def python(self, code: str) -> None:
        # Recorded, not executed, in this demo; in a real sandbox it runs in the
        # request's folder with no secrets and no network.
        self.record.calls.append(ToolCall("python", code))

    def write(self, name: str, text: str) -> None:
        self.record.files[name] = text


Sorter = Callable[[Email], str]
Reader = Callable[[Email, frozenset[str]], "list[str] | None"]
Agent = Callable[[str, Email, Tools], str]
Checker = Callable[[Email, str, str], "list[str]"]


_AR_LO, _AR_HI = chr(0x0600), chr(0x06FF)


def _arabic(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(_AR_LO <= c <= _AR_HI for c in letters) / len(letters) > 0.3


def refusal_letter(email: Email) -> str:
    if _arabic(email.body):
        return ("شكرًا لرسالتك. لا يمكننا الرد على هذا الطلب من خلال هذا البريد، "
                "وتم إرسال طلبك إلى المسؤولين لمراجعته.")
    return ("Thank you for your email. We cannot answer this request from this mailbox; "
            "it has been passed to the approvers for review.")


CAPABILITIES = "I answer business questions about sales, payments and customer care, with a PDF report."


class Service:
    def __init__(self, mailbox: Mailbox, directory: access.Directory, config: Config, *,
                 sort_model: Sorter, reader_model: Reader, agent: Agent, checker: Checker,
                 vault: dict[str, str] | None = None, spend: SpendGuard | None = None):
        self.mailbox, self.directory, self.config = mailbox, directory, config
        self.sort_model, self.reader_model, self.agent, self.checker = sort_model, reader_model, agent, checker
        self.vault = vault or {}
        self.spend = spend or SpendGuard()
        self.backoff = Backoff()
        self.in_progress: dict[str, str] = {}
        self.approvals: list[dict] = []
        self.operator: list[str] = []
        self.review: list[dict] = []

    # -- one poll -------------------------------------------------------------
    def poll(self, now: int) -> list[Outcome]:
        unread = self.mailbox.unread()
        chosen = pick(unread, self.in_progress, self.backoff, now, self.config.slots)
        chosen_ids = {e.id for e in chosen}
        outcomes = []
        for e in unread:
            if e.id not in chosen_ids:
                why = "in back-off" if not self.backoff.ready(e.id, now) else \
                    "waits for the earlier email of its conversation" if any(
                        c.conversation == e.conversation for c in chosen) else "no free slot"
                outcomes.append(Outcome(e.id, "waiting", why))
        for email in chosen:
            self.in_progress[email.id] = email.conversation
            try:
                outcomes.append(self.handle(email, now))
            finally:
                self.in_progress.pop(email.id, None)
        return sorted(outcomes, key=lambda o: o.email)

    def _done(self, email: Email, verdict: str, reason: str, **detail) -> Outcome:
        self.mailbox.mark_read(email.id)
        self.backoff.clear(email.id)
        return Outcome(email.id, verdict, reason, detail)

    # -- one email ------------------------------------------------------------
    def handle(self, email: Email, now: int) -> Outcome:
        cfg = self.config
        sender = access.resolve_sender(email.sender, email.auth, self.directory)

        # Access gate: before any model reads the email.
        try:
            g = access.gate(sender, self.directory)
        except access.DirectoryUnavailable:
            return Outcome(email.id, "retry_later", "directory unreachable; left unread")
        if g.verdict == "silent":
            return self._done(email, "silent", g.reason)
        if g.verdict == "refuse":
            return self._refuse(email, sender, g.reason)

        verdict, why = copied.addressing(email, cfg.agent, cfg.names, cfg.other_agents)
        if verdict == "set_aside":
            return self._done(email, "set_aside", why)

        # Sorting: a model proposes, code validates and overrides.
        try:
            self.spend.charge(cfg.agent, now, email.id)
            s = sorter.parse(self.sort_model(email), tuple(cfg.sources))
        except SpendCapReached as exc:
            return Outcome(email.id, "retry_later", str(exc))
        except sorter.SortError as exc:
            wait = self.backoff.fail(email.id, now)
            return Outcome(email.id, "retry_later", f"sorter answer unusable ({exc}); retry in {wait} s")
        s = sorter.override(s, f"{email.subject}\n{copied.own_words(email.body)}")
        if s.category == "other":
            return self._done(email, "ignored", f"not a request ({s.reason})")
        if s.category == "handoff":
            return self._done(email, "handoff", s.reason)
        if s.category == "capabilities":
            self._send(email, sender, CAPABILITIES, ())
            return self._done(email, "capabilities", "fixed reply")

        # Second access pass, now that the topic is known.
        picked = [s.data_source] if s.data_source in cfg.sources else list(cfg.sources)
        source_areas = frozenset(a for n in picked for a in cfg.sources[n].areas)
        mine = g.held & source_areas
        needed = None
        if mine and mine != source_areas:
            try:
                self.spend.charge(cfg.agent, now, email.id)
            except SpendCapReached as exc:
                return Outcome(email.id, "retry_later", str(exc))
            needed = self.reader_model(email, source_areas)
        areas = access.second_pass(g.held, source_areas, needed)
        if areas.verdict == "refuse":
            return self._refuse(email, sender, areas.reason, missing=sorted(areas.missing))

        # The agent run, inside a lock built for this sender.
        lock = Lock.for_areas(areas.open, cfg.area_tables)
        thread = prompt.transcript(self.mailbox.thread(email.conversation), email.id, cfg.agent)
        text = prompt.build(email, thread, areas.open, cfg.rules)
        tools = Tools(cfg.db_path, lock)
        output = self._run_agent(text, email, tools, now)

        hits = after_run_scan(tools.record, lock)
        if hits:
            self.operator.append(f"{email.id}: closed data touched; nothing sent")
            return self._done(email, "blocked", "after-run scan found closed data",
                              hits=[f"{h.where}: {', '.join(h.tables)}" for h in hits],
                              calls=[(c.tool, c.input, c.refused) for c in tools.record.calls])

        try:
            out = contract.parse(output, self.directory)
        except contract.ContractError as exc:
            return self._hold(email, f"output contract broken: {exc}", [])
        summary = restore(out.summary, self.vault)
        report = restore(tools.record.files.get("report.txt", ""), self.vault)

        domains = self.directory.domains
        issues = guard.code_checks(summary, report, domains)
        if issues:
            return self._hold(email, "reply check stopped it", [f"{i.kind}: {i.detail}" for i in issues])
        missed = guard.missed_items(self.checker(email, summary, report), summary)
        retried = list(missed)
        if missed:
            # One more run with the missed parts named; held if still incomplete.
            tools = Tools(cfg.db_path, lock)
            text += "\n\nThe previous answer missed: " + "; ".join(missed)
            output = self._run_agent(text, email, tools, now)
            if after_run_scan(tools.record, lock):
                self.operator.append(f"{email.id}: closed data touched on retry; nothing sent")
                return self._done(email, "blocked", "after-run scan found closed data on retry")
            try:
                out = contract.parse(output, self.directory)
            except contract.ContractError as exc:
                return self._hold(email, f"output contract broken: {exc}", [])
            summary = restore(out.summary, self.vault)
            report = restore(tools.record.files.get("report.txt", ""), self.vault)
            issues = guard.code_checks(summary, report, domains)
            missed = guard.missed_items(self.checker(email, summary, report), summary)
            if issues or missed:
                return self._hold(email, "still incomplete after one retry",
                                  [f"{i.kind}: {i.detail}" for i in issues] + [f"missed: {m}" for m in missed])

        d = self._send(email, sender, summary, (out.report_name + ".pdf",))
        return self._done(email, "answered" if d.auto_send else "draft",
                          "sent" if d.auto_send else "sender outside the allowed domains; left as a draft",
                          removed=list(d.removed), copies=out.send_to, rejected=out.rejected,
                          open_areas=sorted(areas.open), report=out.report_name, retried=retried)

    # -- helpers --------------------------------------------------------------
    def _run_agent(self, text: str, email: Email, tools: Tools, now: int) -> str:
        try:
            return self.agent(text, email, tools)
        except ToolRefused as exc:
            # The agent gave up after a refused tool call; the scan still runs.
            return f"=== SUMMARY ===\nPlease contact the team.\n=== END SUMMARY ===\nREPORT_NAME: none\n# {exc}"

    def _send(self, email: Email, sender: str, body: str, files: tuple[str, ...]):
        d = reply_all(email, self.config.agent, self.directory, sender)
        reply = Reply(email.id, d.to, d.cc, "RE: " + email.subject, body, files)
        (self.mailbox.send if d.auto_send else self.mailbox.save_draft)(reply)
        return d

    def _refuse(self, email: Email, sender: str, reason: str, **detail) -> Outcome:
        self.approvals.append({"email": email.id, "sender": sender, "reason": reason, **detail})
        self.mailbox.send(Reply(email.id, (sender,), (), "RE: " + email.subject, refusal_letter(email)))
        return self._done(email, "refused", reason, **detail)

    def _hold(self, email: Email, reason: str, issues: list[str]) -> Outcome:
        self.review.append({"email": email.id, "reason": reason, "issues": issues})
        self.operator.append(f"{email.id}: held for review ({reason})")
        return self._done(email, "held_for_review", reason, issues=issues)
