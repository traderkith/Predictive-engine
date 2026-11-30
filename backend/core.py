"""Shared plumbing: settings, a small persistent cache, and an HTTP helper."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE_DIR = ROOT / "cache"
WEB = ROOT / "web"

load_dotenv(ROOT / ".env")

log = logging.getLogger("engine")

USER_AGENT = "PredictiveEngine/0.1 (personal research dashboard)"


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def load_json(name: str) -> Any:
    with open(DATA / name, encoding="utf-8") as fh:
        return json.load(fh)


@dataclass
class Entry:
    data: Any = None
    updated: float = 0.0          # when data last refreshed successfully (epoch seconds)
    error: str | None = None      # last error, if the most recent refresh failed
    source: str = ""              # human label of where it comes from
    latency: str = ""             # e.g. "15 min", "daily", "weekly"
    note: str = ""                # extra info for the status page (e.g. "add a key")


class Store:
    """In-memory cache with a JSON copy on disk, so the portal shows the
    last known data immediately after a restart or when a source is down."""

    def __init__(self) -> None:
        self._entries: dict[str, Entry] = {}
        CACHE_DIR.mkdir(exist_ok=True)

    def get(self, key: str) -> Entry:
        if key not in self._entries:
            path = CACHE_DIR / f"{key}.json"
            entry = Entry()
            if path.exists():
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    entry = Entry(**raw)
                except Exception:  # corrupt cache file: start fresh
                    pass
            self._entries[key] = entry
        return self._entries[key]

    def put(self, key: str, data: Any, **meta: Any) -> None:
        entry = self.get(key)
        entry.data = data
        entry.updated = time.time()
        entry.error = None
        for k, v in meta.items():
            setattr(entry, k, v)
        try:
            (CACHE_DIR / f"{key}.json").write_text(json.dumps(entry.__dict__), encoding="utf-8")
        except OSError as exc:
            log.warning("cache write failed for %s: %s", key, exc)

    def fail(self, key: str, error: str, **meta: Any) -> None:
        entry = self.get(key)
        entry.error = error[:300]
        for k, v in meta.items():
            setattr(entry, k, v)

    def payload(self, key: str) -> dict:
        e = self.get(key)
        return {
            "data": e.data,
            "updated": e.updated or None,
            "error": e.error,
            "source": e.source,
            "latency": e.latency,
            "note": e.note,
        }

    def status(self) -> dict:
        return {k: {kk: vv for kk, vv in self.payload(k).items() if kk != "data"} for k in self._entries}


store = Store()

_client: httpx.AsyncClient | None = None


def client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=15.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        )
    return _client


async def fetch(url: str, *, params: dict | None = None, headers: dict | None = None,
                retries: int = 3, ok_check: Callable[[httpx.Response], bool] | None = None) -> httpx.Response:
    """GET with retries and backoff. Raises the last error if all attempts fail."""
    last: Exception | None = None
    for attempt in range(retries):
        try:
            r = await client().get(url, params=params, headers=headers)
            if r.status_code == 429:
                raise httpx.HTTPStatusError("rate limited (429)", request=r.request, response=r)
            r.raise_for_status()
            if ok_check and not ok_check(r):
                raise ValueError(f"unexpected response: {r.text[:120]}")
            return r
        except Exception as exc:  # noqa: BLE001 - we retry on anything network-ish
            last = exc
            await asyncio.sleep(2 * (attempt + 1) + attempt * 3)
    assert last is not None
    raise last


@dataclass
class Job:
    key: str
    func: Callable[[], Awaitable[None]]
    every: float                    # seconds between refreshes
    first_delay: float = 0.0
    task: asyncio.Task | None = field(default=None, repr=False)


async def run_job(job: Job) -> None:
    await asyncio.sleep(job.first_delay)
    while True:
        try:
            await job.func()
        except Exception as exc:  # noqa: BLE001
            log.warning("%s refresh failed: %s", job.key, exc)
            store.fail(job.key, f"{type(exc).__name__}: {exc}")
        await asyncio.sleep(job.every)
