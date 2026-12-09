"""Spend guard: a hard cap on paid model calls per agent per hour.

When an agent reaches the cap it is stopped, and it stays stopped until a
person resumes it: a loop that keeps retrying the same email cannot run up a
bill on its own. A separate alarm fires when one email has been tried too many
times in a day, which is usually the first sign of such a loop.
"""
from __future__ import annotations

from collections import defaultdict, deque


class SpendCapReached(Exception):
    pass


class SpendGuard:
    def __init__(self, max_calls: int = 200, window: int = 3600, email_alarm: int = 5):
        self.max_calls, self.window, self.email_alarm = max_calls, window, email_alarm
        self._calls: dict[str, deque[int]] = defaultdict(deque)
        self._stopped: set[str] = set()
        self._tries: dict[tuple[str, int], int] = defaultdict(int)
        self.alarms: list[str] = []

    def charge(self, agent: str, now: int, email_id: str | None = None) -> None:
        """Record one paid call. Raises SpendCapReached instead of making it."""
        if agent in self._stopped:
            raise SpendCapReached(f"{agent} is stopped until a person resumes it")
        calls = self._calls[agent]
        while calls and calls[0] <= now - self.window:
            calls.popleft()
        if len(calls) >= self.max_calls:
            self._stopped.add(agent)
            self.alarms.append(f"{agent}: {self.max_calls} paid calls in an hour; stopped")
            raise SpendCapReached(f"{agent} reached {self.max_calls} calls in an hour")
        calls.append(now)
        if email_id is not None:
            key = (email_id, now // 86_400)
            self._tries[key] += 1
            if self._tries[key] == self.email_alarm:
                self.alarms.append(f"{email_id}: tried {self.email_alarm} times today")

    def stopped(self, agent: str) -> bool:
        return agent in self._stopped

    def resume(self, agent: str) -> None:
        self._stopped.discard(agent)
        self._calls[agent].clear()
