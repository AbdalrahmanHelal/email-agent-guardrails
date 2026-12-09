"""Who gets the reply, and whether it is sent or left as a draft."""
from __future__ import annotations

from dataclasses import dataclass

from .access import Directory
from .mailbox import Email


@dataclass(frozen=True)
class Delivery:
    to: tuple[str, ...]
    cc: tuple[str, ...]
    removed: tuple[str, ...]      # outside addresses cut from reply-all
    auto_send: bool               # False: left as a draft for a person


def reply_all(email: Email, agent: str, directory: Directory, sender: str) -> Delivery:
    """Reply-all in the thread, cut to the company's own domains. Sent
    automatically only when the (resolved) sender is inside them."""
    agent = agent.lower()
    seen = {agent}
    keep, removed = [], []
    for a in (*email.to, *email.cc):
        a = a.lower()
        if a in seen:
            continue
        seen.add(a)
        (keep if directory.internal(a) else removed).append(a)
    to = (sender,)
    cc = tuple(a for a in keep if a != sender)
    return Delivery(to, cc, tuple(removed), directory.internal(sender))
