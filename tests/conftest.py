import datetime as dt
import json
from pathlib import Path

import pytest

FIX = Path(__file__).parent / "fixtures"
# Fixtures were captured 2026-12-02 ~16:20Z, before all the games in them.
TS = dt.datetime(2026, 12, 2, 17, 0, tzinfo=dt.UTC)


def load(name):
    return json.loads((FIX / name).read_text())


@pytest.fixture
def con():
    from bk_lab import db
    c = db.connect(":memory:")
    yield c
    c.close()
