"""Free price history for the strategy test lab.

Sources (US government, free, no key):
  EIA daily spot prices    Brent since 1987, WTI since 1986
  EIA daily futures        WTI month 1 and month 4 (1983 to April 2024, EIA stopped)
  EIA weekly US crude stocks (excluding the emergency reserve) since 1982
  CFTC Commitments of Traders, WTI hedge fund ("managed money") positions since 2006

A copy of every series is kept in data/lab/history/ so the lab works
offline. The daily refresh writes newer copies to cache/lab/.
"""
from __future__ import annotations

import csv
import datetime as dt
from pathlib import Path

from ..core import CACHE_DIR, DATA, fetch

SNAPSHOT = DATA / "lab" / "history"
FRESH = CACHE_DIR / "lab"

EIA_XLS = "https://www.eia.gov/dnav/pet/hist_xls/{code}.xls"
SERIES = {
    "brent": "RBRTEd",    # Europe Brent spot, $/barrel, daily
    "wti": "RWTCd",       # WTI Cushing spot, $/barrel, daily
    "fut1": "RCLC1d",     # WTI futures, nearest month
    "fut4": "RCLC4d",     # WTI futures, 4th month
    "stocks": "WCESTUS1w",  # US crude stocks excl. SPR, thousand barrels, weekly
    "gasoline": "EER_EPMRU_PF4_Y35NY_DPGd",  # New York Harbor gasoline spot, $/gallon, daily
    "heating": "EER_EPD2F_PF4_Y35NY_DPGd",   # New York Harbor heating oil spot, $/gallon, daily
}
COT_URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
WTI_CODE = "067651"


def parse_xls(content: bytes) -> list[tuple[str, float]]:
    import xlrd  # small pure-Python reader for EIA's .xls files

    book = xlrd.open_workbook(file_contents=content)
    sheet = book.sheet_by_name("Data 1")
    out = []
    for i in range(3, sheet.nrows):
        d, v = sheet.cell_value(i, 0), sheet.cell_value(i, 1)
        if isinstance(d, float) and isinstance(v, float) and v:
            out.append((xlrd.xldate_as_datetime(d, book.datemode).date().isoformat(), v))
    return out


def parse_cot(rows: list[dict]) -> list[tuple[str, float, float, float, float, float]]:
    """-> (date, open interest, hedge fund long, hedge fund short, producer long, producer short), oldest first."""
    out = []
    for r in rows:
        try:
            out.append((r["report_date_as_yyyy_mm_dd"][:10], float(r["open_interest_all"]),
                        float(r["m_money_positions_long_all"]), float(r["m_money_positions_short_all"]),
                        float(r["prod_merc_positions_long"]), float(r["prod_merc_positions_short"])))
        except (KeyError, TypeError, ValueError):
            continue
    out.sort()
    return out


def _write(name: str, header: list[str], rows: list[tuple]) -> None:
    FRESH.mkdir(parents=True, exist_ok=True)
    tmp = FRESH / f"{name}.csv.tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    tmp.replace(FRESH / f"{name}.csv")


async def download() -> list[str]:
    """Fetch every series. Returns notes about any that failed (the old copy is kept)."""
    notes = []
    for name, code in SERIES.items():
        try:
            r = await fetch(EIA_XLS.format(code=code), headers={"User-Agent": "Mozilla/5.0"})
            rows = parse_xls(r.content)
            if len(rows) < 500:
                raise ValueError(f"only {len(rows)} rows")
            _write(name, ["date", "value"], rows)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{name}: {exc}")
    try:
        r = await fetch(COT_URL, params={
            "cftc_contract_market_code": WTI_CODE, "$limit": "5000", "$order": "report_date_as_yyyy_mm_dd",
            "$select": "report_date_as_yyyy_mm_dd,open_interest_all,m_money_positions_long_all,m_money_positions_short_all,"
                       "prod_merc_positions_long,prod_merc_positions_short"})
        rows = parse_cot(r.json())
        if len(rows) < 300:
            raise ValueError(f"only {len(rows)} rows")
        _write("cot", ["date", "open_interest", "mm_long", "mm_short", "prod_long", "prod_short"], rows)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"cot: {exc}")
    return notes


def _path(name: str) -> Path:
    fresh = FRESH / f"{name}.csv"
    snap = SNAPSHOT / f"{name}.csv"
    if fresh.exists() and (not snap.exists() or fresh.stat().st_mtime >= snap.stat().st_mtime):
        return fresh
    return snap


def load(name: str) -> list[tuple]:
    """Rows oldest first: (date, value) or, for cot, (date, oi, long, short)."""
    p = _path(name)
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as fh:
        r = csv.reader(fh)
        next(r, None)
        return [(row[0], *map(float, row[1:])) for row in r if len(row) >= 2]


def as_of(name: str) -> str | None:
    rows = load(name)
    return rows[-1][0] if rows else None


def to_date(s: str) -> dt.date:
    return dt.date.fromisoformat(s)
