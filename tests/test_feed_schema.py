"""The feed schema is the contract a feed consumer (dashboard backend) builds against. Fixtures must validate; bad
payloads must not."""

import copy
import json

import jsonschema
import pytest

from bk_lab.config import ROOT

SCHEMA = json.loads((ROOT / "schemas" / "lab-feed.v1.json").read_text())
V = jsonschema.Draft202012Validator(SCHEMA, format_checker=jsonschema.Draft202012Validator.FORMAT_CHECKER)
FIX = ROOT / "fixtures" / "feed"


def errors(doc):
    return [e.message for e in V.iter_errors(doc)]


def test_schema_is_valid():
    jsonschema.Draft202012Validator.check_schema(SCHEMA)


@pytest.mark.parametrize("name", ["normal", "empty", "stale"])
def test_fixtures_validate(name):
    assert errors(json.loads((FIX / f"{name}.json").read_text())) == []


def test_minimal_doc_ok_arrays_optional():
    assert errors({"schemaVersion": 1, "generatedAt": "2026-12-02T23:05:00Z"}) == []


def _normal():
    return copy.deepcopy(json.loads((FIX / "normal.json").read_text()))


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(schemaVersion=2),
    lambda d: d.pop("generatedAt"),
    lambda d: d.update(generatedAt="yesterday"),
    lambda d: d.update(extra=1),                                     # unknown top-level field
    lambda d: d["suggestions"][0].update(bookPrice=50),                # invalid American odds
    lambda d: d["suggestions"][0].update(bookPrice=-110.5),            # must be an integer
    lambda d: d["suggestions"][0].update(stake=12),                  # outside configured stake band
    lambda d: d["suggestions"][0].update(stake=4),
    lambda d: d["suggestions"][0].update(status="maybe"),
    lambda d: d["suggestions"][0].update(ev_pct=2.1),                # snake_case is not the contract
    lambda d: d["suggestions"][0].pop("fairPrice"),
    lambda d: d["boosts"][0].pop("boostName"),
    lambda d: d["suggestions"][0].update(boostName="x"),             # boost-only field on a suggestion
    lambda d: d["injuries"][0]["props"][0].pop("repriced"),
    lambda d: d["clv"][0].update(n=0),
    lambda d: d["clv"][0].update(beatClosePct=120),
    lambda d: d["notes"][0].update(verdict="maybe"),
    lambda d: d["notes"][0].update(date="12/02/2026"),
    lambda d: d["suggestions"][0]["reason"].update(sharpPrice=50),
    lambda d: d["suggestions"][0]["reason"].update(sharp_book="pinnacle"),
    lambda d: d["suggestions"][0]["reason"]["lineMovement"][0].pop("at"),
    lambda d: d["boosts"][0]["reason"].update(extra=1),
    lambda d: d["clv"][0]["series"][0].update(n=0),
    lambda d: d["clv"][0]["series"][0].update(date="2026-12-02T00:00:00Z"),
    lambda d: d["clv"][0].update(ciLowPct="low"),
    lambda d: d["clv"][0].update(kind="model"),
])

def test_invalid_payloads_rejected(mutate):
    d = _normal()
    mutate(d)
    assert errors(d), "payload should be rejected"


def test_new_optional_fields_present_in_normal_absent_in_empty():
    normal = json.loads((FIX / "normal.json").read_text())
    assert all("reason" in s for s in normal["suggestions"] + normal["boosts"])
    assert normal["clv"][0]["series"] and "ciLowPct" in normal["clv"][0]
    empty = (FIX / "empty.json").read_text()
    assert "reason" not in empty and "series" not in empty and "ciLowPct" not in empty


def test_clv_kind_optional_and_valid():
    d = _normal()
    for k in ("live", "paper", "backtest"):
        d["clv"][0]["kind"] = k
        assert errors(d) == []
    assert all("kind" not in r for r in _normal()["clv"])  # fixtures mirror emit_clv_kind = false
