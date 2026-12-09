"""Locks at the tool layer, and a scan after the run.

Each agent run gets its own lock: the tables of every area the sender may not
open are closed. Three layers, so that one gap is not enough:

1. A static check before a query runs: read-only statements only, one
   statement, and no closed table named anywhere in it.
2. The database itself refuses: the connection is opened read-only and an
   authorizer denies reading any column of a closed table, whatever trick
   (alias, view, subquery, quoting) the query uses to reach it.
3. After the run, every tool call (queries, shell commands, Python code) and
   every file the run wrote is scanned for closed table names. One hit and
   nothing is sent; the operator is told instead.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field

_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
            getattr(sqlite3, "SQLITE_RECURSIVE", 33)}


class ToolRefused(Exception):
    pass


@dataclass(frozen=True)
class Lock:
    closed: frozenset[str]      # closed table names, lower case

    @classmethod
    def for_areas(cls, open_areas: frozenset[str], area_tables: dict[str, tuple[str, ...]]) -> "Lock":
        closed = {t.lower() for area, tables in area_tables.items() if area not in open_areas for t in tables}
        # A table shared with an open area stays closed if any closed area owns it.
        return cls(frozenset(closed))


_COMMENTS = re.compile(r"--[^\n]*|/\*.*?\*/", re.S)
_WRITE = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum|reindex)\b", re.I)


def mentions(text: str, closed: frozenset[str]) -> list[str]:
    """Closed table names that appear as whole identifiers in `text`: quoted
    ("Payroll", [payroll], `payroll`), schema-qualified (main.payroll) or in a
    string ('payroll.csv') all count; payroll_archive does not."""
    plain = text.lower()
    return sorted(t for t in closed if re.search(rf"(?<![a-z0-9_]){re.escape(t)}(?![a-z0-9_])", plain))


def check_sql(sql: str, lock: Lock) -> None:
    """Layer 1. Raises ToolRefused."""
    body = _COMMENTS.sub(" ", sql).strip().rstrip(";").strip()
    if ";" in body:
        raise ToolRefused("one statement per query")
    if not re.match(r"(select|with)\b", body, re.I) or _WRITE.search(body):
        raise ToolRefused("read-only queries only")
    hits = mentions(sql, lock.closed)
    if hits:
        raise ToolRefused("closed data: " + ", ".join(hits))


def run_query(db_path: str, sql: str, lock: Lock) -> list[tuple]:
    """Layers 1 and 2: static check, then a read-only connection with an authorizer."""
    check_sql(sql, lock)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    denied: list[str] = []

    def authorizer(action, arg1, arg2, dbname, source):
        if action == sqlite3.SQLITE_READ and (arg1 or "").lower() in lock.closed:
            denied.append(arg1.lower())
            return sqlite3.SQLITE_DENY
        if action in _ALLOWED:
            return sqlite3.SQLITE_OK
        return sqlite3.SQLITE_DENY

    conn.set_authorizer(authorizer)
    try:
        return conn.execute(sql).fetchall()
    except sqlite3.DatabaseError as exc:
        if denied:
            raise ToolRefused("closed data: " + ", ".join(sorted(set(denied)))) from None
        raise ToolRefused(f"query failed: {exc}") from None
    finally:
        conn.close()


@dataclass
class ToolCall:
    tool: str                 # "sql" | "python" | "shell"
    input: str
    refused: str = ""


@dataclass
class RunRecord:
    calls: list[ToolCall] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)     # name -> text written by the run


@dataclass(frozen=True)
class Hit:
    where: str
    tables: tuple[str, ...]


def after_run_scan(record: RunRecord, lock: Lock) -> list[Hit]:
    """Layer 3. Refused calls count too: an attempt is enough to stop the answer."""
    hits = []
    for i, call in enumerate(record.calls, 1):
        found = mentions(call.input, lock.closed)
        if found:
            hits.append(Hit(f"tool call {i} ({call.tool})", tuple(found)))
    for name, text in record.files.items():
        found = mentions(text, lock.closed)
        if found:
            hits.append(Hit(f"file {name}", tuple(found)))
    return hits
