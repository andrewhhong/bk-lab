"""Polite HTTP client shared by adapters: identifies itself, spaces requests per host, backs off on 429/5xx."""

from __future__ import annotations

import logging
import threading
import time
from urllib.parse import urlparse

import httpx

log = logging.getLogger(__name__)

USER_AGENT = "bk-lab-research/0.1 (personal research; low volume)"


class PoliteClient:
    def __init__(
        self,
        min_interval: float = 0.5,
        max_retries: int = 4,
        timeout: float = 20.0,
        transport: httpx.BaseTransport | None = None,
        sleep=time.sleep,
    ):
        self.min_interval = min_interval
        self.max_retries = max_retries
        self._sleep = sleep
        self._last: dict[str, float] = {}
        self._lock = threading.Lock()
        self._client = httpx.Client(
            timeout=timeout,
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            transport=transport,
            follow_redirects=True,
        )

    def _wait_turn(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            wait = self._last.get(host, 0) + self.min_interval - now
            if wait > 0:
                self._sleep(wait)
            self._last[host] = time.monotonic()

    def get_json(self, url: str, params: dict | None = None, headers: dict | None = None):
        host = urlparse(url).netloc
        delay = 2.0
        for attempt in range(self.max_retries + 1):
            self._wait_turn(host)
            try:
                r = self._client.get(url, params=params, headers=headers)
            except httpx.TransportError as e:
                if attempt == self.max_retries:
                    raise
                log.warning("transport error %s on %s; retry in %.0fs", e, host, delay)
                self._sleep(delay)
                delay *= 2
                continue
            if r.status_code == 429 or r.status_code >= 500:
                if attempt == self.max_retries:
                    r.raise_for_status()
                retry_after = r.headers.get("Retry-After")
                wait = float(retry_after) if retry_after and retry_after.isdigit() else delay
                log.warning("HTTP %s from %s; backing off %.0fs", r.status_code, host, wait)
                self._sleep(wait)
                delay *= 2
                continue
            r.raise_for_status()
            return r.json()
        raise RuntimeError("unreachable")

    def close(self) -> None:
        self._client.close()
