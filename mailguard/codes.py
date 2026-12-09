"""Restoring privacy codes in the outgoing text.

In the full setup every model call goes through a privacy gateway that turns
personal data into stable codes (PERSON_3f9a1c07b2) and back. The agent's own
written output can still contain codes; they are restored here, on the
service's machine, before the reply is checked and sent. A code that the vault
does not know is left in place, and the reply check stops it.
"""
from __future__ import annotations

from .guard import CODE


def restore(text: str, vault: dict[str, str]) -> str:
    return CODE.sub(lambda m: vault.get(m.group(), m.group()), text)
