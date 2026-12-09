"""Which unread emails to start now.

Rules:
- an email already in progress is never started twice;
- a second email of a conversation waits until the first one is finished,
  so a follow-up is answered with the earlier answer in its thread;
- an email in back-off waits for its time;
- at most `slots` emails are answered at once per mailbox.
"""
from __future__ import annotations

from .mailbox import Email


class Backoff:
    """Exponential back-off for emails whose sorting failed: 60 s doubling to 30 min.

    Kept per email id. The email itself stays unread, so it is retried by the
    normal poll once its time has come.
    """

    def __init__(self, base: int = 60, cap: int = 1800):
        self.base, self.cap = base, cap
        self._fails: dict[str, int] = {}
        self._until: dict[str, int] = {}

    def fail(self, email_id: str, now: int) -> int:
        n = self._fails.get(email_id, 0) + 1
        self._fails[email_id] = n
        wait = min(self.base * 2 ** (n - 1), self.cap)
        self._until[email_id] = now + wait
        return wait

    def ready(self, email_id: str, now: int) -> bool:
        return now >= self._until.get(email_id, 0)

    def clear(self, email_id: str) -> None:
        self._fails.pop(email_id, None)
        self._until.pop(email_id, None)

    def failures(self, email_id: str) -> int:
        return self._fails.get(email_id, 0)


def pick(unread: list[Email], in_progress: dict[str, str], backoff: Backoff, now: int,
         slots: int = 2) -> list[Email]:
    """Emails to start now. `in_progress` maps email id -> conversation."""
    free = slots - len(in_progress)
    busy = set(in_progress.values())
    chosen: list[Email] = []
    for email in sorted(unread, key=lambda e: (e.received, e.id)):
        if free <= 0:
            break
        if email.id in in_progress or email.conversation in busy:
            continue
        if not backoff.ready(email.id, now):
            continue
        chosen.append(email)
        busy.add(email.conversation)
        free -= 1
    return chosen
