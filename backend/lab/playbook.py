"""The Playbook: the setups that survived the research desk, tracked live.

Research result (round 3, December 2026): 27 hypotheses from 8 desks were
tested. No single rule was strong enough on its own to pass every test,
but three independent ones were positive in every period and market, and
TOGETHER they pass the design test (1988-2012) and stay positive in the
confirmation years (2013 to today). They are traded as one small portfolio:

  1. 55-day breakout (technical desk)
  2. Spring strength, autumn weakness (fundamental desk, seasons)
  3. Carry and trend agree (fundamental + technical desks)

This module (a) computes the portfolio's track record, and (b) checks
every 30 minutes whether a setup has a trade open or fires a new one.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import statistics
import subprocess
import sys
import time

from ..core import CACHE_DIR, log, store
from . import engine, research

SETUPS = ["donchian55", "season", "carry_trend"]
RISK_PER_TRADE = 0.01   # suggested: risk 1% of your account on each trade

KNOWLEDGE_GAPS = [
    {"what": "Futures prices for 2024 to today, 1st to 4th month (a CSV export from your broker or TradingView)",
     "why": "Our free futures curve history stops in April 2024, so the 'carry and trend' setup can only be checked on Brent spot since then."},
    {"what": "Free intraday price history (years of 5-minute bars)",
     "why": "Free sources give only about 60 days, so day-trade setups can't be backtested properly yet. Your journal fills this gap."},
    {"what": "Analyst forecasts for the weekly EIA report, and an OPEC meeting calendar",
     "why": "The surprise against the forecast moves price, not the raw number; Ilmanen reports trend works best in the days before OPEC meetings."},
]

# Round 5 (3 Dec 2026): complete trading systems from the 5 books you supplied, tested the same way
# (continuous positions, sized by volatility, after costs; futures index 1988-2012 and 2013-2024, Brent 2025-today).
BOOK_SYSTEMS = [
    {"name": "Trend at three speeds (EWMAC)", "book": "Carver, Systematic Trading", "verdict": "Rejected",
     "result": "Sharpe 0.34 then 0.33, with drops of over 70%. Weaker than the playbook."},
    {"name": "Trend plus carry blend", "book": "Carver, Systematic Trading", "verdict": "Rejected",
     "result": "Sharpe 0.61 in 1988-2012 but only 0.26 after 2013: carry stopped paying in oil."},
    {"name": "Core trend model (100-day breakout with trend filter)", "book": "Clenow, Following the Trend", "verdict": "Rejected",
     "result": "Sharpe 0.50 then 0.34, and it lost money on Brent in 2025-2026."},
    {"name": "Buy the dip in a trend (counter-trend)", "book": "Clenow, Following the Trend", "verdict": "Rejected",
     "result": "Close to zero in both periods; lost 31% a year in 2025-2026."},
    {"name": "Curve carry (weekly)", "book": "Clenow, Following the Trend", "verdict": "Rejected",
     "result": "Sharpe 0.57 until 2012, then zero after 2013."},
    {"name": "Trend + counter-trend + carry mix", "book": "Clenow, Following the Trend", "verdict": "Rejected",
     "result": "Sharpe 0.47 then 0.13. In oil alone the mix does not work as it does across 80 markets."},
    {"name": "12-month momentum, weekly", "book": "Pedersen, Efficiently Inefficient", "verdict": "Rejected",
     "result": "Sharpe 0.32 then 0.22, with drops of over 75%."},
    {"name": "1, 3 and 12-month momentum blend, weekly", "book": "Pedersen, Efficiently Inefficient", "verdict": "Rejected",
     "result": "Sharpe 0.45 then 0.35; lost 13% a year in 2025-2026."},
    {"name": "Value plus momentum", "book": "Pedersen, Efficiently Inefficient", "verdict": "Rejected",
     "result": "Sharpe 0.11 then 0.08."},
    {"name": "12-month average trend rule (monthly)", "book": "Aronson / Ilmanen", "verdict": "Rejected",
     "result": "Sharpe 0.34 then 0.12."},
    {"name": "Cut positions when the fear index spikes", "book": "Ilmanen, Expected Returns", "verdict": "Rejected",
     "result": "Made the playbook worse in every period."},
    {"name": "55-day breakout with a trailing stop (4x daily move) instead of a 4-week exit", "book": "Carver, Systematic Trading",
     "verdict": "Close", "result": "Strong since 2013 (Sharpe 0.73) and positive in 2025-2026, but weak in 1988-2012 (t 1.3). Watched, not traded."},
    {"name": "Direction odds from all pillars (Brent and WTI, 4 weeks ahead)", "book": "Your idea, round 6 (backend/lab/odds.py)",
     "verdict": "Rejected", "result": "Walk-forward 2016-2026 with 31 inputs: once its odds were checked honestly, it was right 55.7% "
                                       "of the time on Brent, exactly as often as 'oil rises' (55.7%). No skill beyond oil's drift."},
    {"name": "Momentum tracker (will the trend continue or turn in 2 weeks?)", "book": "Your idea, round 6 (backend/lab/odds.py)",
     "verdict": "Rejected", "result": "No better than a coin flip on Brent or WTI; its confident calls were wrong more often than right."},
    {"name": "Random-timing check on the playbook itself", "book": "Aronson, Evidence-Based Technical Analysis", "verdict": "Passed",
     "result": "Moved to 200 random points in time, the same trades never did as well (p = 0.005). The edge is not luck."},
]


# ---------------------------------------------------------------- track record
def _daily_positions(m: research.Market, h: research.Hypothesis) -> list[float]:
    pos = [0.0] * len(m.p.px)
    for t in research.simulate(m, h):
        for j in range(t["i"] + 1, t["i"] + t["days"] + 1):
            pos[j] += t["dir"]
    return pos


VOL_TARGET = 0.30   # sizing: aim each position at oil's typical 30% a year swing (Carver, Clenow)


def vol_scale(m: research.Market) -> list[float]:
    """Position size multiplier per day: 30% / oil's realised volatility over the last 60 days (known the day
    before), capped at 2x. Bigger positions when oil is calm, smaller in a panic."""
    px, out = m.p.px, [1.0] * len(m.p.px)
    for j in range(61, len(px)):
        rs = [math.log(px[k] / px[k - 1]) for k in range(j - 60, j)]
        v = statistics.pstdev(rs) * math.sqrt(252)
        out[j] = min(2.0, VOL_TARGET / v) if v else 1.0
    return out


def portfolio(m: research.Market, ids: list[str], sized: bool = False) -> dict | None:
    hyps = {h.id: h for h in research.build(m)}
    use = [i for i in ids if i in hyps and hyps[i].signals]
    if not use:
        return None
    P = [0.0] * len(m.p.px)
    for i in use:
        P = [a + b for a, b in zip(P, _daily_positions(m, hyps[i]))]
    k, px = len(use), m.p.px
    if sized:
        sc = vol_scale(m)
        P = [a * sc[j] for j, a in enumerate(P)]
    rets, years = [], {}
    for j in range(1, len(px)):
        if m.p.dates[j] < research.START:
            continue
        r = P[j] / k * (px[j] / px[j - 1] - 1) - abs(P[j] - P[j - 1]) / k * research.COST / 2
        rets.append((m.p.dates[j], r))
        years[m.p.dates[j][:4]] = years.get(m.p.dates[j][:4], 1.0) * (1 + r)

    def part(sel):
        v = [r for _, r in sel]
        if len(v) < 250:
            return None
        mu, sd = statistics.fmean(v), statistics.pstdev(v)
        eq, peak, mdd = 1.0, 1.0, 0.0
        for r in v:
            eq *= 1 + r
            peak = max(peak, eq)
            mdd = min(mdd, eq / peak - 1)
        return {"sharpe": mu / sd * math.sqrt(252) if sd else 0, "per_year": mu * 252, "t": mu / sd * math.sqrt(len(v)) if sd else 0,
                "max_drawdown": mdd, "from": sel[0][0], "to": sel[-1][0]}
    return {"setups": use, "design": part([x for x in rets if x[0] < research.SPLIT]),
            "confirm": part([x for x in rets if x[0] >= research.SPLIT]), "all": part(rets),
            "years": {y: round(v - 1, 4) for y, v in years.items()},
            "up_years": sum(1 for v in years.values() if v > 1), "n_years": len(years)}


# ---------------------------------------------------------------- live tracking
def _live_market(base: research.Market) -> research.Market:
    """Brent spot history (EIA, a few days behind) extended to today with the futures feed, so setups fire
    on the day. Futures trade at a different level than spot (the curve), so each futures close is scaled by
    the spot/futures ratio on the last day both exist."""
    dates, px = list(base.p.dates), list(base.p.px)
    q = ((store.get("prices").data or {}).get("brent") or {})
    daily = {dt.datetime.utcfromtimestamp(t).date().isoformat(): c for t, c in (q.get("daily") or [])}
    if q.get("price") and q.get("time"):
        daily[dt.datetime.utcfromtimestamp(q["time"]).date().isoformat()] = float(q["price"])
    anchor = daily.get(dates[-1])
    if anchor:
        ratio = px[-1] / anchor
        for d in sorted(x for x in daily if x > dates[-1]):
            dates.append(d)
            px.append(round(daily[d] * ratio, 2))
    return research.Market._with_atr(engine.Prices(dates, px))


def _open_trade(m: research.Market, h: research.Hypothesis) -> dict | None:
    """The trade this setup would have open right now (or None), using the same rules as the backtest."""
    px, last, free_at, current = m.p.px, len(m.p.px) - 1, -1, None
    for i in sorted(h.signals):
        e = i + h.entry_delay
        if e <= free_at or e > last:
            continue
        d = h.signals[i]
        stop_dist = h.stop_atr * m.atr[e] if h.stop_atr and m.atr[e] else None
        x, stopped = e + h.hold, False
        for j in range(e + 1, min(e + h.hold, last) + 1):
            if stop_dist and d * (px[j] - px[e]) <= -stop_dist:
                x, stopped = j, True
                break
        free_at = x
        if x > last and not stopped:
            days_left = x - last
            current = {"dir": d, "entry_date": m.p.dates[e], "entry": round(px[e], 2), "new_today": e == last,
                       "stop": round(px[e] - d * stop_dist, 2) if stop_dist else None,
                       "stop_dist": round(stop_dist, 2) if stop_dist else None,
                       "stop_pct": round(stop_dist / px[e] * 100, 1) if stop_dist else None,
                       "exit_by": (dt.date.fromisoformat(m.p.dates[last]) + dt.timedelta(days=math.ceil(days_left * 7 / 5))).isoformat(),
                       "days_left": days_left, "now": round(px[last], 2),
                       "pnl_pct": round(d * (px[last] / px[e] - 1) * 100, 2)}
    return current


def live(research_result: dict) -> list[dict]:
    m = _live_market(research_result["_brent"])
    hyps = {h.id: h for h in research.build(m)}
    out = []
    for sid in SETUPS:
        info = next((x for x in research_result["hypotheses"] if x["id"] == sid), None)
        if not info:
            continue
        item = {"id": sid, "name": info["name"], "dept": info["dept"], "rule": info["rule"], "why": info["why"],
                "books": info["books"], "hold_days": info["hold_days"], "stop_atr": info["stop_atr"],
                "verdict": info["verdict"], "full": info["full"], "design": info["design"], "confirm": info["confirm"],
                "brent_since_2013": info["brent_since_2013"], "recent_trades": info["recent_trades"]}
        if sid == "carry_trend":
            c = (store.get("curve").data or {}).get("brent")
            carry = {"backwardation": 1, "contango": -1}.get(c.get("shape")) if c else None
            trend = hyps["tsmom"].signals.get(len(m.p.px) - 1)
            item["reading"] = {"carry": carry, "trend": trend}
            if carry and carry == trend:
                item["open"] = {"dir": carry, "state": True, "now": round(m.p.px[-1], 2),
                                "note": "Curve and trend agree today. Re-checked every day; the trade ends when they disagree or after 4 weeks."}
            else:
                item["open"] = None
                item["waiting"] = ("Waiting for the live futures curve." if carry is None else
                                   "Curve and trend disagree today, so no trade.")
        else:
            item["open"] = _open_trade(m, hyps[sid])
            if not item["open"]:
                item["waiting"] = _next_trigger(sid, m)
        out.append(item)
    _notify_new(out)
    return out


def _next_trigger(sid: str, m: research.Market) -> str:
    px = m.p.px
    if sid == "donchian55":
        w = px[-56:-1]
        return f"Buy if Brent closes above ${max(w):.2f} (55-day high); sell if it closes below ${min(w):.2f} (55-day low)."
    if sid == "season":
        mth = int(m.p.dates[-1][5:7])
        nxt = next(x for x in list(range(mth + 1, 13)) + list(range(1, mth + 1)) if x in (2, 3, 4, 9, 10, 11))
        name = dt.date(2000, nxt, 1).strftime("%B")
        return f"Next trade: {'buy' if nxt in (2, 3, 4) else 'sell'} on the first trading day of {name}."
    return ""


SEEN = CACHE_DIR / "playbook_seen.json"


def _notify_new(items: list[dict]) -> None:
    """A Mac notification the first time each new trade appears."""
    try:
        seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    except Exception:  # noqa: BLE001
        seen = set()
    fresh = []
    for it in items:
        o = it.get("open")
        if not o:
            continue
        key = f"{it['id']}:{o.get('entry_date') or dt.date.today().isoformat()[:7]}:{o['dir']}"
        if key not in seen:
            seen.add(key)
            fresh.append((it, o))
    SEEN.write_text(json.dumps(sorted(seen)))
    if sys.platform != "darwin":
        return
    for it, o in fresh:
        side = "BUY" if o["dir"] > 0 else "SELL"
        msg = f"{side} Brent around ${o['now']}" + (f", stop ${o['stop']}" if o.get("stop") else "")
        try:
            subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "Playbook: {it["name"]}" sound name "Glass"'],
                           timeout=5, check=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("notification failed: %s", exc)


# ---------------------------------------------------------------- entry points
_research: dict | None = None
_research_at = 0.0


def refresh(force: bool = False) -> dict:
    """Heavy research once a day; live check every call."""
    global _research, _research_at
    if force or _research is None or time.time() - _research_at > 20 * 3600:
        _research = research.run()
        _research_at = time.time()
        # Round 4: sizing by volatility raised the futures Sharpe in both periods (0.61 -> 0.69 and 0.35 -> 0.53)
        # and cut the worst drawdown from -48% to -38%, so the playbook is now sized that way.
        _research["portfolio"] = {"futures": portfolio(_research["_fut"], SETUPS, sized=True),
                                  "brent": portfolio(_research["_brent"], SETUPS, sized=True),
                                  "futures_plain": portfolio(_research["_fut"], SETUPS)}
    r = _research
    depts: dict[str, dict] = {}
    for h in r["hypotheses"]:
        d = depts.setdefault(h["dept"], {"dept": h["dept"], "tested": 0, "kept": [], "rejected": []})
        d["tested"] += 1
        (d["kept"] if h["id"] in SETUPS else d["rejected"]).append(h["name"])
    lm = _live_market(r["_brent"])
    size_now = round(vol_scale(lm)[-1], 2)
    return {"setups": live(r), "portfolio": r["portfolio"], "size_now": size_now, "hypotheses": r["hypotheses"], "departments": list(depts.values()),
            "tested": r["tested"], "as_of": r["as_of"], "futures_until": r["futures_until"], "split": r["split"], "cost": r["cost"],
            "risk_per_trade": RISK_PER_TRADE, "knowledge_gaps": KNOWLEDGE_GAPS, "book_systems": BOOK_SYSTEMS, "checked": time.time()}
