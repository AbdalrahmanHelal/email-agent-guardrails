import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from demo import world  # noqa: E402


@pytest.fixture
def directory():
    return world.directory()


@pytest.fixture
def svc(tmp_path):
    return world.service(tmp_path)


def run_all(svc, start=300, step=60, polls=12):
    """Poll until the mailbox is empty; return {email id: [outcomes in order]}."""
    seen = {}
    t = start
    for _ in range(polls):
        outs = svc.poll(t)
        if not outs:
            break
        for o in outs:
            seen.setdefault(o.email, []).append(o)
        t += step
    return seen


@pytest.fixture
def ran(svc):
    return svc, run_all(svc)
