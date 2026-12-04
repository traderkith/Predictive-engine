"""Brent and WTI prices.

Default: Yahoo Finance futures quotes (free, about 10-15 minutes delayed,
unofficial; fine for the screen, not for exact signals).
If IG demo credentials are set in .env, IG CFD prices are used for the
headline quote instead (real time).
"""
from __future__ import annotations

import datetime as dt
import time

from ..core import env, fetch, log, store

YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"
MONTH_CODES = "FGHJKMNQUVXZ"
MARKETS = {"brent": "BZ", "wti": "CL"}


def _parse_chart(js: dict) -> dict:
    res = js["chart"]["result"][0]
    meta = res["meta"]
    ts = res.get("timestamp") or []
    closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    series = [[t, round(c, 3)] for t, c in zip(ts, closes) if c is not None]
    return {
        "symbol": meta.get("symbol"),
        "price": meta.get("regularMarketPrice"),
        "change_pct": meta.get("regularMarketChangePercent"),
        "time": meta.get("regularMarketTime"),
        "series": series,
    }


def _ohlc(js: dict) -> list[list]:
    """[[unix, open, high, low, close], ...] for the intraday desk (needs highs and lows, not just closes)."""
    res = js["chart"]["result"][0]
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    cols = [q.get(k) or [] for k in ("open", "high", "low", "close")]
    return [[t, *(round(c[i], 3) if i < len(c) and c[i] is not None else None for c in cols)]
            for i, t in enumerate(res.get("timestamp") or [])]


async def _yahoo(sym: str, rng: str, interval: str) -> dict:
    r = await fetch(YAHOO.format(sym=sym), params={"range": rng, "interval": interval},
                    headers={"User-Agent": "Mozilla/5.0"}, retries=2)
    js = r.json()
    out = _parse_chart(js)
    out["ohlc"] = _ohlc(js)
    return out


def approx_expiry(root: str, year: int, month: int) -> dt.date:
    """Approximate last trading day. Brent: last day of the second month before
    delivery. WTI: around the 20th of the month before delivery."""
    if root == "BZ":
        first = dt.date(year, month, 1)
        prev2 = (first - dt.timedelta(days=1)).replace(day=1) - dt.timedelta(days=1)
        return prev2
    first = dt.date(year, month, 1)
    return (first - dt.timedelta(days=1)).replace(day=20)


def curve_symbols(root: str, today: dt.date, n: int = 12) -> list[tuple[str, str]]:
    """Next n tradable monthly contracts as Yahoo symbols, e.g. CLF27.NYM,
    skipping contracts that expire within 3 days (their prices get erratic)."""
    out = []
    y, m = today.year, today.month
    i = 0
    while len(out) < n and i < n + 4:
        i += 1
        mm = (m - 1 + i) % 12
        yy = y + (m - 1 + i) // 12
        if (approx_expiry(root, yy, mm + 1) - today).days < 3:
            continue
        out.append((f"{root}{MONTH_CODES[mm]}{str(yy)[-2:]}.NYM", f"{yy}-{mm + 1:02d}"))
    return out


async def refresh_prices() -> None:
    out: dict = {}
    for name, root in MARKETS.items():
        intraday = await _yahoo(f"{root}=F", "5d", "15m")
        daily = await _yahoo(f"{root}=F", "1y", "1d")
        # Yahoo's own day change for the front contract (a simple close-to-close
        # comparison breaks on the day the front month rolls)
        chg = round(intraday["change_pct"], 2) if intraday.get("change_pct") is not None else None
        out[name] = {
            "price": intraday["price"],
            "change_pct": chg,
            "time": intraday["time"],
            "intraday": intraday["series"][-200:],
            "daily": daily["series"],
            "feed": "Yahoo (delayed ~15 min)",
            # for the intraday desk: 15-minute bars with highs/lows, and the last 30 daily ranges
            "bars15": intraday["ohlc"][-200:],
            "daily_hl": [[t, h, lo] for t, _o, h, lo, _c in daily["ohlc"][-30:]],
        }
    if out.get("brent", {}).get("price") and out.get("wti", {}).get("price"):
        out["spread"] = round(out["brent"]["price"] - out["wti"]["price"], 2)

    ig = await ig_quotes()
    if ig:
        for name, q in ig.items():
            if name in out and q.get("price"):
                out[name]["price"] = q["price"]
                out[name]["feed"] = "IG demo (live CFD)"
                out[name]["time"] = int(time.time())
        if out.get("brent", {}).get("price") and out.get("wti", {}).get("price"):
            out["spread"] = round(out["brent"]["price"] - out["wti"]["price"], 2)

    feed = "IG demo (live) + Yahoo charts" if ig else "Yahoo Finance futures (delayed ~15 min)"
    store.put("prices", out, source=feed, latency="live" if ig else "15 min")


async def refresh_curve() -> None:
    today = dt.date.today()
    curves = {}
    for name, root in MARKETS.items():
        pts = []
        for sym, label in curve_symbols(root, today):
            try:
                q = await _yahoo(sym, "5d", "1d")
                if q["price"] and q["time"]:
                    pts.append({"contract": label, "symbol": sym, "price": q["price"], "time": q["time"]})
            except Exception as exc:  # noqa: BLE001 - some far months may not be listed
                log.debug("curve %s: %s", sym, exc)
        if pts:
            newest = max(p["time"] for p in pts)
            pts = [p for p in pts if newest - p["time"] < 4 * 86400][:12]  # drop expired months
        if len(pts) >= 2:
            m1, m6 = pts[0]["price"], pts[min(5, len(pts) - 1)]["price"]
            shape = "backwardation" if m1 > m6 else "contango"
            curves[name] = {"points": pts, "m1_m6": round(m1 - m6, 2), "shape": shape}
    store.put("curve", curves, source="Yahoo Finance futures (delayed)", latency="15 min")


# ---------- IG demo (optional, real time) ----------
_ig_session: dict = {}
IG_BASE = "https://demo-api.ig.com/gateway/deal"


async def _ig_login() -> dict | None:
    key, user, pw = env("IG_API_KEY"), env("IG_USERNAME"), env("IG_PASSWORD")
    if not (key and user and pw):
        return None
    from ..core import client
    r = await client().post(
        f"{IG_BASE}/session",
        json={"identifier": user, "password": pw},
        headers={"X-IG-API-KEY": key, "Version": "2", "Accept": "application/json; charset=UTF-8"},
    )
    r.raise_for_status()
    _ig_session.update({
        "CST": r.headers.get("CST"), "X-SECURITY-TOKEN": r.headers.get("X-SECURITY-TOKEN"),
        "at": time.time(), "epics": _ig_session.get("epics", {}),
    })
    return _ig_session


async def _ig_headers() -> dict | None:
    if not _ig_session or time.time() - _ig_session.get("at", 0) > 5 * 3600:
        if not await _ig_login():
            return None
    return {
        "X-IG-API-KEY": env("IG_API_KEY"), "CST": _ig_session["CST"],
        "X-SECURITY-TOKEN": _ig_session["X-SECURITY-TOKEN"], "Accept": "application/json; charset=UTF-8",
    }


async def _ig_epic(name: str, headers: dict) -> str | None:
    configured = env(f"IG_EPIC_{name.upper()}")
    if configured:
        return configured
    if name in _ig_session.get("epics", {}):
        return _ig_session["epics"][name]
    term = {"brent": "Oil - Brent Crude", "wti": "Oil - US Crude"}[name]
    from ..core import client
    r = await client().get(f"{IG_BASE}/markets", params={"searchTerm": term}, headers=headers)
    r.raise_for_status()
    markets = r.json().get("markets", [])
    # prefer the rolling daily ("spot") CFD
    pick = next((m for m in markets if m.get("expiry") in ("-", "DFB")), markets[0] if markets else None)
    if pick:
        _ig_session.setdefault("epics", {})[name] = pick["epic"]
        return pick["epic"]
    return None


async def ig_quotes() -> dict | None:
    if not env("IG_API_KEY"):
        return None
    try:
        headers = await _ig_headers()
        if not headers:
            return None
        from ..core import client
        out = {}
        for name in MARKETS:
            epic = await _ig_epic(name, headers)
            if not epic:
                continue
            r = await client().get(f"{IG_BASE}/markets/{epic}", headers={**headers, "Version": "3"})
            r.raise_for_status()
            snap = r.json().get("snapshot", {})
            bid, offer = snap.get("bid"), snap.get("offer")
            if bid and offer:
                # IG quotes oil in cents per barrel for some epics; convert if needed
                mid = (bid + offer) / 2
                if mid > 1000:
                    mid /= 100
                out[name] = {"price": round(mid, 2), "epic": epic}
        return out or None
    except Exception as exc:  # noqa: BLE001
        log.warning("IG quotes failed, using Yahoo: %s", exc)
        _ig_session.clear()
        return None
