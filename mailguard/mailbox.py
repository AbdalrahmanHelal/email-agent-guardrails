"""A mailbox whose unread flag is the work queue.

An email that is still unread will be tried again on the next poll; marking it
read is the only way an email leaves the queue. That makes the queue survive
retries, quota waits and restarts without a database: nothing is lost (it stays
unread) and nothing is answered twice (it is read).

This module is an in-memory stand-in for a real mail API, with just the calls
the service needs.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Email:
    id: str
    conversation: str
    sender: str
    to: tuple[str, ...]
    subject: str
    body: str
    received: int                      # seconds; oldest first
    cc: tuple[str, ...] = ()
    auth: str = "dmarc=pass"           # the mail server's own authentication result
    attachments: tuple[str, ...] = ()


@dataclass
class Reply:
    in_reply_to: str
    to: tuple[str, ...]
    cc: tuple[str, ...]
    subject: str
    body: str
    attachments: tuple[str, ...] = ()


@dataclass
class Mailbox:
    address: str
    emails: dict[str, Email] = field(default_factory=dict)
    read: set[str] = field(default_factory=set)
    sent: list[Reply] = field(default_factory=list)
    drafts: list[Reply] = field(default_factory=list)

    def deliver(self, email: Email) -> None:
        self.emails[email.id] = email

    def unread(self, limit: int = 25) -> list[Email]:
        """Unread mail, oldest first, at most `limit` at a time."""
        waiting = [e for e in self.emails.values() if e.id not in self.read]
        return sorted(waiting, key=lambda e: (e.received, e.id))[:limit]

    def mark_read(self, email_id: str) -> None:
        self.read.add(email_id)

    def thread(self, conversation: str) -> list[Email | Reply]:
        """Every message of a conversation, the agent's own sent replies included."""
        mine = [e for e in self.emails.values() if e.conversation == conversation]
        ids = {e.id for e in mine}
        replies = [r for r in self.sent if r.in_reply_to in ids]
        out: list[Email | Reply] = []
        for e in sorted(mine, key=lambda e: (e.received, e.id)):
            out.append(e)
            out.extend(r for r in replies if r.in_reply_to == e.id)
        return out

    def send(self, reply: Reply) -> None:
        self.sent.append(reply)

    def save_draft(self, reply: Reply) -> None:
        self.drafts.append(reply)
