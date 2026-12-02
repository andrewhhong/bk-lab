import httpx
import pytest

from bk_lab.ingest.http import PoliteClient


def test_backoff_on_429_then_success():
    calls = {"n": 0}
    sleeps = []

    def handler(req):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json={"ok": True})

    c = PoliteClient(min_interval=0, transport=httpx.MockTransport(handler), sleep=sleeps.append)
    assert c.get_json("https://example.test/x") == {"ok": True}
    assert calls["n"] == 3 and sleeps.count(7.0) == 2


def test_gives_up_after_retries():
    c = PoliteClient(min_interval=0, max_retries=1, sleep=lambda s: None,
                     transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(httpx.HTTPStatusError):
        c.get_json("https://example.test/x")


def test_identifies_itself():
    seen = {}

    def handler(req):
        seen["ua"] = req.headers["user-agent"]
        return httpx.Response(200, json=[])

    PoliteClient(min_interval=0, transport=httpx.MockTransport(handler)).get_json("https://example.test/")
    assert seen["ua"].startswith("bk-lab-research")
