"""Was the agent really asked?

- Mail addressed to another agent is that agent's.
- Bcc-only mail (the agent is in neither To nor Cc) is set aside.
- Cc-only mail is answered only when the sender asks the agent by name in the
  sender's own words: a name inside quoted history or a forwarded message
  does not count, or every reply-all in a long thread would wake the agent.
"""
from __future__ import annotations

import re

from .mailbox import Email

# Lines where quoted history starts, in English and Arabic mail clients.
_HISTORY = re.compile(
    r"^\s*(>|-{2,}\s*(original message|forwarded message)|from:\s|sent:\s|on .{3,120} wrote:\s*$"
    r"|من:\s|أرسلت:\s|في .{3,120} كتب:?\s*$)",
    re.I | re.M,
)


def own_words(body: str) -> str:
    """The part of the body the sender wrote, before any quoted history."""
    m = _HISTORY.search(body)
    return body[: m.start()] if m else body


def _names_pattern(names: tuple[str, ...]) -> re.Pattern:
    alts = "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True))
    # Not glued to other letters (Latin or Arabic) on either side; an Arabic
    # name may carry the vocative "يا" or a leading و ("and").
    letters = r"A-Za-z" + chr(0x0621) + "-" + chr(0x064A)
    return re.compile(rf"(?<![{letters}])(?:يا\s*|و)?(?:{alts})(?![{letters}])", re.I)


def addressing(email: Email, agent: str, names: tuple[str, ...], other_agents: tuple[str, ...] = ()) -> tuple[str, str]:
    """Return (verdict, reason). verdict is "answer" or "set_aside"."""
    agent = agent.lower()
    to = {a.lower() for a in email.to}
    cc = {a.lower() for a in email.cc}
    if agent in to:
        return "answer", "agent is in To"
    if to & {a.lower() for a in other_agents}:
        return "set_aside", "addressed to another agent"
    if agent not in cc:
        return "set_aside", "agent was only in Bcc"
    if _names_pattern(names).search(own_words(email.body)):
        return "answer", "copied, and asked by name in the sender's own words"
    return "set_aside", "only copied, and not asked by name"
