"""Access is decided in code, from the directory, before any model reads the email.

Two passes:

1. The gate, before the email is read by anything: is the sender one of us,
   enabled, a member (not a guest), and in a group that holds any data area?
   If the directory cannot be reached, the email stays unread and is tried
   again; it is never answered on a guess.

2. The second pass, once the topic is known: the data source has areas
   (for sales: deals, commissions, ...). If the sender holds all of them the
   request is answered; if none, refused. If only some, a small model may say
   which areas the request needs, but it can only narrow: plain code compares
   its answer with what the sender holds, and an unsure or invalid answer opens
   only what is already held.
"""
from __future__ import annotations

from dataclasses import dataclass, field


class DirectoryUnavailable(Exception):
    """The directory could not be reached; leave the email unread."""


@dataclass(frozen=True)
class Person:
    address: str
    name: str
    enabled: bool = True
    guest: bool = False
    groups: tuple[str, ...] = ()


@dataclass
class Directory:
    domains: tuple[str, ...]
    people: dict[str, Person] = field(default_factory=dict)
    group_areas: dict[str, tuple[str, ...]] = field(default_factory=dict)
    personal: dict[str, str] = field(default_factory=dict)   # personal address -> work address
    online: bool = True

    def internal(self, address: str) -> bool:
        return address.lower().rsplit("@", 1)[-1] in self.domains

    def lookup(self, address: str) -> Person | None:
        if not self.online:
            raise DirectoryUnavailable(address)
        return self.people.get(address.lower())

    def areas_of(self, person: Person) -> frozenset[str]:
        return frozenset(a for g in person.groups for a in self.group_areas.get(g, ()))

    def by_name(self, name: str) -> list[Person]:
        if not self.online:
            raise DirectoryUnavailable(name)
        key = " ".join(name.lower().split())
        return [p for p in self.people.values() if p.name.lower() == key and p.enabled and not p.guest]


def resolve_sender(address: str, auth: str, directory: Directory) -> str:
    """A listed personal address stands for its owner's work account, but only
    when the mail server's own check reports dmarc=pass. Otherwise it is just
    an outside address."""
    address = address.lower()
    work = directory.personal.get(address)
    if work and "dmarc=pass" in auth.lower().replace(" ", ""):
        return work
    return address


@dataclass(frozen=True)
class Gate:
    verdict: str                 # "pass" | "silent" (outsider: no reply at all) | "refuse"
    reason: str
    person: Person | None = None
    held: frozenset[str] = frozenset()


def gate(address: str, directory: Directory) -> Gate:
    """First pass. Raises DirectoryUnavailable when the directory is down."""
    if not directory.internal(address):
        return Gate("silent", "sender is outside the company")
    person = directory.lookup(address)
    if person is None:
        return Gate("refuse", "sender is not in the directory")
    if not person.enabled:
        return Gate("refuse", "account is disabled", person)
    if person.guest:
        return Gate("refuse", "guest accounts are not answered", person)
    held = directory.areas_of(person)
    if not held:
        return Gate("refuse", "sender holds no data area", person)
    return Gate("pass", "member with access", person, held)


@dataclass(frozen=True)
class Areas:
    verdict: str                 # "answer" | "refuse"
    open: frozenset[str]         # the areas the agent's tools may read
    missing: frozenset[str] = frozenset()
    reason: str = ""


def second_pass(held: frozenset[str], source_areas: frozenset[str],
                needed: list[str] | None) -> Areas:
    """Second pass. `needed` is the reader model's answer, or None if it was unsure.

    The model can only narrow: the result never opens an area the sender does
    not hold, whatever the model said.
    """
    mine = held & source_areas
    if not mine:
        return Areas("refuse", frozenset(), source_areas, "sender holds no area of this source")
    if mine == source_areas:
        return Areas("answer", mine, reason="sender holds every area of this source")
    named = frozenset(a for a in (needed or []) if a in source_areas)
    if not named:
        return Areas("answer", mine, reason="unsure which areas are needed; only held areas open")
    missing = named - mine
    if missing:
        return Areas("refuse", frozenset(), missing, "request needs areas the sender does not hold")
    return Areas("answer", mine, reason="every area the request needs is held")
