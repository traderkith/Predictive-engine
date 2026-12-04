"""Free price history for the strategy test lab.

Sources (US government, free, no key):
  EIA daily spot prices    Brent since 1987, WTI since 1986
  EIA daily futures        WTI month 1 and month 4 (1983 to April 2024, EIA stopped)
  EIA weekly US crude stocks (excluding the emergency reserve) since 1982
  CFTC Commitments of Traders, WTI hedge fund ("managed money") positions since 2006
  GDELT daily news files    oil-news article count and tone, every day since April 2013

A copy of every series is kept in data/lab/history/ so the lab works
offline. The daily refresh writes newer copies to cache/lab/.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import statistics
import zipfile
from pathlib import Path

from ..core import CACHE_DIR, DATA, fetch

SNAPSHOT = DATA / "lab" / "history"
FRESH = CACHE_DIR / "lab"

EIA_XLS = "https://www.eia.gov/dnav/pet/hist_xls/{code}.xls"
SERIES = {
    "brent": "RBRTEd",    # Europe Brent spot, $/barrel, daily
    "wti": "RWTCd",       # WTI Cushing spot, $/barrel, daily
    "fut1": "RCLC1d",     # WTI futures, nearest month
    "fut2": "RCLC2d",     # WTI futures, 2nd month
    "fut3": "RCLC3d",     # WTI futures, 3rd month
    "fut4": "RCLC4d",     # WTI futures, 4th month
    "stocks": "WCESTUS1w",  # US crude stocks excl. SPR, thousand barrels, weekly
    "gasoline": "EER_EPMRU_PF4_Y35NY_DPGd",  # New York Harbor gasoline spot, $/gallon, daily
    "heating": "EER_EPD2F_PF4_Y35NY_DPGd",   # New York Harbor heating oil spot, $/gallon, daily
    "gas_stocks": "WGTSTUS1w",      # US gasoline stocks, thousand barrels, weekly
    "dist_stocks": "WDISTUS1w",     # US distillate (diesel, heating oil) stocks, weekly
    "refinery_util": "WPULEUS3w",   # US refinery use of capacity, %, weekly
    "cushing": "W_EPC0_SAX_YCUOK_MBBLw",  # Cushing, Oklahoma crude stocks (WTI delivery hub), weekly
    "us_output": "WCRFPUS2w",       # US crude production, thousand barrels a day, weekly
}
# Markets that move with oil (Yahoo Finance daily history, free, no key)
YAHOO = {"dxy": "DX-Y.NYB", "spx": "^GSPC", "vix": "^VIX", "tnx": "^TNX",
         "ovx": "^OVX"}   # OVX: the oil "fear index" (options-implied volatility of oil), daily since 2007
# Monthly series EIA republishes from other agencies
EIA_MONTHLY = {
    "rigs": "https://www.eia.gov/dnav/ng/hist_xls/E_ERTRRO_XR0_NUS_Cm.xls",  # US crude oil rigs (Baker Hughes), monthly
}
YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
# Geopolitical Risk index (Caldara and Iacoviello, Federal Reserve Board): counts newspaper
# articles about wars, terrorism and tensions. Daily since 1985 and monthly per country.
GPR_DAILY = "https://www.matteoiacoviello.com/gpr_files/data_gpr_daily_recent.xls"
GPR_MONTHLY = "https://www.matteoiacoviello.com/gpr_files/data_gpr_export.xls"
GPR_COUNTRIES = ["SAU", "ISR", "RUS", "UKR", "VEN", "EGY", "TUR", "USA", "CHN"]
COT_URL = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
# Daily oil-news volume and tone (GDELT 1.0 daily event files, free, no key, every day since April 2013).
# Each file lists the news articles GDELT read that day; we count the articles whose web address is
# about oil (crude, OPEC, Brent, refinery, tanker...) and average their tone (negative = gloomy).
GDELT_DAILY = "https://data.gdeltproject.org/events/{day}.export.CSV.zip"
OIL_NEWS_WORDS = re.compile(r"(?:^|[^a-z])(oil|crude|opec|brent|wti|petroleum|refiner(?:y|ies)?|tankers?|barrels?|"
                            r"aramco|gasoline|diesel)(?:[^a-z]|$)")
OIL_NEWS_START = "2013-04-01"
OIL_NEWS_DAYS_PER_RUN = 60   # catch up at most two months per refresh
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


def parse_yahoo(j: dict) -> list[tuple[str, float]]:
    import datetime as _dt
    r = j["chart"]["result"][0]
    closes = r["indicators"]["quote"][0]["close"]
    out = {}
    for t, c in zip(r["timestamp"], closes):
        if c:
            out[_dt.datetime.utcfromtimestamp(t).date().isoformat()] = round(c, 4)
    return sorted(out.items())


def parse_gpr_daily(content: bytes) -> list[tuple]:
    import xlrd
    sh = xlrd.open_workbook(file_contents=content).sheet_by_index(0)
    head = [str(sh.cell_value(0, c)) for c in range(sh.ncols)]
    ci = {h: head.index(h) for h in ("DAY", "GPRD", "GPRD_ACT", "GPRD_THREAT")}
    out = []
    for i in range(1, sh.nrows):
        day = sh.cell_value(i, ci["DAY"])
        vals = [sh.cell_value(i, ci[k]) for k in ("GPRD", "GPRD_ACT", "GPRD_THREAT")]
        if str(day).strip()[:8].isdigit() and all(isinstance(v, float) for v in vals):
            d = str(day).strip()[:8] if isinstance(day, str) else str(int(day))
            out.append((f"{d[:4]}-{d[4:6]}-{d[6:]}", *[round(v, 3) for v in vals]))
    return out


def parse_gpr_monthly(content: bytes) -> list[tuple]:
    import xlrd
    book = xlrd.open_workbook(file_contents=content)
    sh = book.sheet_by_index(0)
    head = [str(sh.cell_value(0, c)) for c in range(sh.ncols)]
    cols = ["GPR"] + [f"GPRC_{c}" for c in GPR_COUNTRIES]
    idx = [head.index(c) for c in cols]
    out = []
    for i in range(1, sh.nrows):
        m = sh.cell_value(i, head.index("month"))
        if not isinstance(m, float):
            continue
        vals = [sh.cell_value(i, j) for j in idx]
        if all(isinstance(v, float) for v in vals):
            out.append((xlrd.xldate_as_datetime(m, book.datemode).date().isoformat(), *[round(v, 4) for v in vals]))
    return out


def parse_gdelt_day(raw: bytes) -> tuple[int, int, float]:
    """One GDELT 1.0 daily events file -> (oil articles, all articles, average tone of the oil articles)."""
    z = zipfile.ZipFile(io.BytesIO(raw))
    text = z.read(z.namelist()[0]).decode("utf-8", "replace")
    every, oil = set(), {}
    for line in text.split("\n"):
        f = line.split("\t")
        if len(f) < 58:
            continue
        url = f[57].strip().lower()
        if not url:
            continue
        every.add(url)
        if OIL_NEWS_WORDS.search(url.split("?")[0]):
            try:
                oil.setdefault(url, []).append(float(f[34]))
            except ValueError:
                continue
    tones = [statistics.fmean(v) for v in oil.values()]
    return len(oil), len(every), round(statistics.fmean(tones), 3) if tones else 0.0


async def update_oil_news() -> str | None:
    """Add the days missing from the oil-news series (yesterday's file appears early the next morning)."""
    rows = load("oil_news")
    have = rows[-1][0] if rows else OIL_NEWS_START
    day = dt.date.fromisoformat(have) + dt.timedelta(days=1 if rows else 0)
    last = dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)
    added, note = 0, None
    while day <= last and added < OIL_NEWS_DAYS_PER_RUN:
        try:
            r = await fetch(GDELT_DAILY.format(day=day.strftime("%Y%m%d")), headers={"User-Agent": "Mozilla/5.0"})
            oil, every, tone = parse_gdelt_day(r.content)
        except Exception as exc:  # noqa: BLE001
            if day >= last - dt.timedelta(days=1):
                break   # not published yet: try again on the next refresh
            note = f"oil_news: GDELT has no file for {day} ({exc}), skipped"
            day += dt.timedelta(days=1)
            continue
        rows.append((day.isoformat(), oil, every, tone))
        added += 1
        day += dt.timedelta(days=1)
    if added:
        _write("oil_news", ["date", "oil_articles", "all_articles", "oil_tone"],
               [(d, int(o), int(a), t) for d, o, a, t in rows])
    return note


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
    for name, url in EIA_MONTHLY.items():
        try:
            rows = parse_xls((await fetch(url, headers={"User-Agent": "Mozilla/5.0"})).content)
            if len(rows) < 300:
                raise ValueError(f"only {len(rows)} rows")
            _write(name, ["date", "value"], rows)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{name}: {exc}")
    for name, sym in YAHOO.items():
        try:
            r = await fetch(YAHOO_URL.format(sym=sym), params={"period1": "0", "period2": "4102444800", "interval": "1d"},
                            headers={"User-Agent": "Mozilla/5.0"})
            rows = parse_yahoo(r.json())
            if len(rows) < 1000:
                raise ValueError(f"only {len(rows)} rows")
            _write(name, ["date", "value"], rows)
        except Exception as exc:  # noqa: BLE001
            notes.append(f"{name}: {exc}")
    for name, url, parser, header in (
            ("gpr", GPR_DAILY, parse_gpr_daily, ["date", "gpr", "acts", "threats"]),
            ("gpr_country", GPR_MONTHLY, parse_gpr_monthly, ["month", "gpr"] + [c.lower() for c in GPR_COUNTRIES])):
        try:
            rows = parser((await fetch(url, headers={"User-Agent": "Mozilla/5.0"})).content)
            if len(rows) < 300:
                raise ValueError(f"only {len(rows)} rows")
            _write(name, header, rows)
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
    try:
        note = await update_oil_news()
        if note:
            notes.append(note)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"oil_news: {exc}")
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
