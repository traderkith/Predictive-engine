"""Oil news history: daily counts and tone of oil news worldwide, from 2017 to today (GDELT, free, no key).

GDELT reads news sites in 65 languages and keeps daily article counts. Its DOC API returns, per day, how many
articles mention "crude oil", how many articles it read in total (to turn counts into a share), and their
average tone. That gives years of history at once instead of collecting it from now on.

The archive fills itself a few months per run (GDELT allows one request every 5 seconds and refuses big ones),
then keeps the last two months fresh. It is saved in the desk's state folder and copied to the lab's history,
where the Scoreboard tests it as the News desk (Handbook of News Analytics: news volume and tone).
"""
from __future__ import annotations

import asyncio
import csv
import datetime as dt
from pathlib import Path

from ..core import fetch, log

API = "https://api.gdeltproject.org/api/v2/doc/doc"
QUERY = '"crude oil"'
FIRST = dt.date(2017, 1, 1)
HEADER = ["date", "count", "all", "tone"]


def _months(until: dt.date) -> list[dt.date]:
    out, d = [], FIRST
    while d <= until:
        out.append(d)
        d = dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


def load(path: Path) -> dict[str, dict]:
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as fh:
        return {r["date"]: r for r in csv.DictReader(fh)}


def save(path: Path, rows: dict[str, dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=HEADER)
        w.writeheader()
        for d in sorted(rows):
            if all(rows[d].get(k) not in (None, "") for k in HEADER):
                w.writerow({k: rows[d][k] for k in HEADER})
    tmp.replace(path)


async def _timeline(mode: str, start: dt.date, end: dt.date) -> list[dict]:
    r = await fetch(API, params={"query": QUERY, "mode": mode, "format": "json",
                                 "startdatetime": start.strftime("%Y%m%d000000"),
                                 "enddatetime": end.strftime("%Y%m%d235959")}, retries=2)
    return r.json()["timeline"][0]["data"]


async def fetch_month(month: dt.date) -> dict[str, dict]:
    end = dt.date(month.year + (month.month == 12), month.month % 12 + 1, 1) - dt.timedelta(days=1)
    out: dict[str, dict] = {}
    for p in await _timeline("timelinevolraw", month, end):
        out.setdefault(p["date"][:4] + "-" + p["date"][4:6] + "-" + p["date"][6:8], {})
        out[p["date"][:4] + "-" + p["date"][4:6] + "-" + p["date"][6:8]].update(count=p["value"], all=p["norm"])
    await asyncio.sleep(6)
    for p in await _timeline("timelinetone", month, end):
        d = p["date"][:4] + "-" + p["date"][4:6] + "-" + p["date"][6:8]
        out.setdefault(d, {})["tone"] = round(p["value"], 4)
    for d in out:
        out[d]["date"] = d
    return out


async def step(path: Path, copies: list[Path], max_months: int = 3) -> str:
    """Fill up to `max_months` missing months (oldest first), then refresh the last two months."""
    rows = load(path)
    today = dt.date.today()
    have = {d[:7] for d in rows}
    months = _months(today)
    todo = [m for m in months[:-2] if m.isoformat()[:7] not in have][:max_months] + months[-2:]
    done = 0
    for m in todo:
        try:
            rows.update(await fetch_month(m))
            done += 1
        except Exception as exc:  # noqa: BLE001
            log.warning("news history %s failed: %s", m.isoformat()[:7], exc)
            break
        await asyncio.sleep(6)
    if rows:
        save(path, rows)
        for c in copies:
            save(c, rows)
    missing = len([m for m in months if m.isoformat()[:7] not in {d[:7] for d in rows}])
    return f"news archive: {len(rows)} days, {missing} months still to fetch ({done} fetched now)"
