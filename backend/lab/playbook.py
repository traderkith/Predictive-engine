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
import bisect
import json
import math
import os
import statistics
import subprocess
import sys
import time

from ..core import CACHE_DIR, log, store
from . import engine, history, research

SETUPS = ["donchian55", "season", "carry_trend"]
RISK_PER_TRADE = 0.01   # suggested: risk 1% of your account on each trade
ACCOUNT_EUR = 3000      # the person's trading account (3 Dec 2026)
EURUSD = 1.08           # approximate; only used to turn euros of risk into barrels

KNOWLEDGE_GAPS = [
    {"what": "Nothing urgent right now",
     "why": "Your TradingView exports filled the futures curve (Brent and WTI, 1st and 2nd month, to today) and the hourly prices "
            "(2023 to today). The portal now collects analysts' EIA forecasts by itself each week, and OPEC meeting dates since "
            "2000 are on file. Day-trade rules on the hourly data were a coin flip; your trade journal is the best next source."},
]

# Round 5 (3 Dec 2026): complete trading systems from the 5 books you supplied, tested the same way
# (continuous positions, sized by volatility, after costs; futures index 1988-2012 and 2013-2024, Brent 2025-today; the index now runs to today with TradingView data).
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
    {"name": "15 more seasonal, trend and 1-5 day swing rules on Brent and WTI futures (1997-2026)", "book": "Round 8, your TradingView data",
     "verdict": "Rejected", "result": "Turn of month, January/December, weekday and EIA-day effects, pre-OPEC trend, 100/250-day breakouts, "
                                       "average crosses, volatility breakouts, weekly momentum, pullbacks and shock fades: none passed the "
                                       "lucky-hit check. Oil does fall over weekends on average, but by less than trading costs. "
                                       "The 250-day breakout is on watch (positive in both periods, not yet significant)."},
    {"name": "Current-market search: 270 rule, side and market combinations (2023-2026)", "book": "Round 9, your TradingView data",
     "verdict": "Passed", "result": "Only 2 held up when picked on 2023 to mid-2025 and checked on mid-2025 to today: follow the hedge fund flow, "
                                     "and 20-day breakout buys on Brent. Shown on the Playbook as current-market setups. Refinery runs, "
                                     "refiner margins, the dollar and weekly momentum looked good at first but failed the check."},
    {"name": "Trend in the days before OPEC meetings (113 meetings, 2000-2025)", "book": "Round 10, Ilmanen, Expected Returns",
     "verdict": "Rejected", "result": "Following the 20 or 60-day trend in the 5 or 10 days before a meeting won 57-65% of the time "
                                       "before 2013, but made nothing after 2013 on Brent or WTI futures."},
    {"name": "EIA weekly surprise (stocks change against the normal change for that week)", "book": "Round 10, Ilmanen / Kleinman",
     "verdict": "Rejected", "result": "The surprise does move price on the release day (a bigger build than normal pushes oil down), "
                                       "but the move is over by the close: trading it the day after lost money, and the small "
                                       "pullback is smaller than costs. Useful for day traders at 16:30 Dutch time, not for swing trades."},
    {"name": "Brent minus WTI price gap: trade it back to normal when it stretches (both legs)", "book": "Round 11, your TradingView data",
     "verdict": "Close", "result": "Lost money from 1997 to 2012 (the US banned crude exports then, so the gap could stay wide). Since "
                                    "2016 it won 70% of trades (+1.7% each), but it was flat in 2023 to mid-2025 and only strong since. "
                                    "Watched, not traded: two legs double the costs on a small account."},
    {"name": "Sell after a war spike (oil up 5-8% in a week while war news jumps)", "book": "Round 11, GPR war-news index",
     "verdict": "Rejected", "result": "Worked a little before 2013, lost money after 2013 on Brent and WTI: since then oil kept rising "
                                       "after war spikes more often than it faded. The hand-picked war list looks better but has only 13 "
                                       "events since 2013, chosen with hindsight."},
    {"name": "Calm or wild market (oil fear index OVX) as a filter on every setup", "book": "Round 11, Ilmanen / Carver",
     "verdict": "Passed", "result": "Only the season setup changes: in nervous markets it won 70-78% of trades on Brent and WTI, in calm "
                                     "markets it lost money since 2013. Added as 'Season trade in a nervous market'. The filter did not help "
                                     "the breakout, curve, hedge fund or 20-day setups."},
    {"name": "82 cross-product energy patterns: crude, gasoline, heating oil and natural gas (2001-2026)", "book": "Round 12, your NinjaTrader list",
     "verdict": "Rejected", "result": "Tested whether a big move in one product leads another the next day, refiner margin, oil versus gas "
                                       "and diesel versus gasoline price ratios returning to normal, one product's trend predicting another, "
                                       "and buying the strongest or selling the weakest energy each month. None passed the lucky-hit check. "
                                       "Closest: when the refiner margin is far from normal, crude followed it (positive in every period, "
                                       "but never clearly beyond luck). Watched, not traded."},
    {"name": "5 ideas from your SSRN papers (round 13)", "book": "Donninger; Kilian / Krokida; Rousse and Sevi; Hou and Hu",
     "verdict": "Rejected", "result": "Long Brent / short WTI by whichever curve is steeper: lost money in every period. Oil moves sorted "
                                       "into demand shocks (stocks up too) and supply shocks (stocks down): no steady follow-through. "
                                       "1 to 5-day momentum only when the fear index is high: worked after 2013 but lost before. "
                                       "Fading the first hour after the EIA report (hourly WTI, 2023-2026): lost money, the move tends "
                                       "to continue. Brent curve slope alone: positive but already covered by the curve and trend setup."},
    {"name": "Brent and diesel (ICE gasoil) price gap far from normal (round 14)", "book": "Cummins and Bucca; Granger (your SSRN papers)",
     "verdict": "Close", "result": "Betting the gap closes lost its edge after 2013. Trading Brent in the direction of the gap looked strong at "
                                    "first, but much of that came from contract roll days; cleaned up it is positive in every period but not "
                                    "clearly beyond luck, and it failed with US heating oil. Watched; retest when the 2nd-month gasoil arrives."},
    {"name": "6 ideas from the 14 new books (round 15)", "book": "Murphy; Meadows; Sornette; intermarket books",
     "verdict": "Rejected", "result": "Breakouts with rising or falling open interest, and trends with falling open interest: no steady "
                                       "difference. The dollar's trend 0 to 12 months earlier did not predict oil. The oil versus bond-yield "
                                       "ratio did not improve buy trades in the direction the books expect. Bubble-shaped run-ups did not "
                                       "fall more than normal. The rig count 12 months earlier (more rigs, then lower oil) was positive in "
                                       "every period but too weak to trade: watched. Selling when a war starts was already tested in round 11."},
    {"name": "Oil-news volume and tone (round 16, GDELT news counts 2013-today)", "book": "Handbook of News Analytics (HNA-0009, HNA-0054)",
     "verdict": "Rejected", "result": "Following big Brent moves on heavy oil-news days and fading big moves on quiet days: positive in "
                                       "2013-2019 but lost money since 2020 (fading quiet moves lost in every period). Extreme news days "
                                       "(top 5% news volume with very positive or negative tone), following the tone: too few trades and "
                                       "not steady across periods. The daily news series keeps growing on its own, so this is retested later."},
    {"name": "Trade against forecasters who are often wrong (round 16)", "book": "Your idea; EIA forecasts 2004-2026 (268 monthly reports)",
     "verdict": "Rejected", "result": "The EIA's Brent and WTI price forecasts were right about direction 47-57% of the time at 1, 3, 6 "
                                       "and 12 months: about a coin flip, never close to 9 out of 10 wrong. Trading against the forecast, "
                                       "against big forecast calls, or against monthly forecast upgrades did not hold in both 2004-2012 and "
                                       "2013-2026, and Brent and WTI futures disagreed. Forecasts in data/lab/history/steo_forecasts.csv."},
    {"name": "Trade against analyst consensus misses (round 16)", "book": "Your idea; analyst forecasts vs actual results 2007-2025",
     "verdict": "Close", "result": "No consensus is wrong most of the time: weekly US crude stocks, payrolls, CPI, ISM and retail "
                                     "sales land above the forecast 40-64% of the time, and one miss does not predict the next. One steady "
                                     "pattern: in July to September analysts expect smaller stock draws than happen (actual below forecast "
                                     "56-64% in every period). Buying WTI on EIA report day in those months won 62% (+0.5% a trade after "
                                     "costs) since 2020, but lost money in 2013-2019, so it is watched, not traded. Selling on report "
                                     "days in October-February and buying on payroll days made nothing."},
    {"name": "42 day-trade rules on hourly WTI (round 16, intraday desk)", "book": "Crabel; Connors and Raschke; Gao et al.; session and EIA effects",
     "verdict": "Passed", "result": "One passed: after the quietest day of the last 7, trade the break of the first New York hour, out by 15:00. "
                                     "126 trades 2023-2026, +0.21R each after costs, every year positive, and +0.19R in a separate 2021-2022 "
                                     "file. Shown on the Playbook as the day trade. The other 41 are listed under 'Day-trade ideas tested'."},
    {"name": "Follow the last 1 to 5 days only when oil swings hard", "book": "Cifarelli and Paladino (your SSRN papers, PAP-0026)",
     "verdict": "Rejected", "result": "On Brent and WTI since 1988, following short moves in the wildest third of markets lost money "
                                       "in almost every period; if anything, wild markets snap back."},
    {"name": "News tone shock: follow or fade over 1 to 10 days", "book": "Alfano et al. (your SSRN papers, PAP-0025)",
     "verdict": "Rejected", "result": "Days when the tone of oil news was far from normal (GDELT, 2013-2026, Brent futures): following "
                                       "the tone helped a little in 2013-2019 but lost money from 2020; fading it did the opposite. No "
                                       "steady edge either way."},
    {"name": "Inventory, trend-filter and value ideas (PAP-0031/32/36/37/38/41)", "book": "Gorton, Hayashi and Rouwenhorst; Antonacci; Gayed; Khandani and Lo; 151 Trading Strategies",
     "verdict": "Passed", "result": "Only one helped: the season trade taken on the same side as the 200-day average won 62-67% of trades "
                                     "(about +3-4% each) on Brent and WTI futures in both periods, while season trades against it made "
                                     "about nothing. Added as 'Season trade with the long-term trend'. Rejected: buying backwardation "
                                     "with low stocks, inventory splits of the setups, 12-month momentum as a filter (helped only on Brent), "
                                     "crowded hedge funds plus a hard break, and price versus its 5-year average."},
    {"name": "Fade short moves in wild markets; 1st-2nd month spread trades (PAP-0045/46/48)", "book": "Kim; Cummins and Bucca; index roll studies",
     "verdict": "Rejected", "result": "Fading 2-3 day moves (RSI2 or 2-day swings) in the wildest third of markets lost money on Brent and "
                                       "WTI. Trading the gap between the 1st and 2nd month back to normal: too few clean trades between "
                                       "monthly rolls, and losing on Brent. Selling the 1st month against the 2nd during the index-fund "
                                       "roll (business days 5-9) made a few cents a barrel on WTI (t 1.4 and 1.2): too small for your "
                                       "account and not offered as a CFD."},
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
    """A Mac notification (and a phone alert, if set up) the first time each new trade appears."""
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
    if os.environ.get("DESK_WATCH") == "1":   # the 24/7 desk (backend/watch.py) sends its own alerts
        return
    from .. import phone
    for it, o in fresh:
        side = "BUY" if o["dir"] > 0 else "SELL"
        msg = f"{side} Brent around ${o['now']}" + (f", stop ${o['stop']}" if o.get("stop") else "")
        phone.send(f"PLAYBOOK: {it['name']}\n{msg}")
        if sys.platform != "darwin":
            continue
        try:
            subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "Playbook: {it["name"]}" sound name "Glass"'],
                           timeout=5, check=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("notification failed: %s", exc)


# ---------------------------------------------------------------- high-probability selection (round 7)
# Chosen 3 Dec 2026 from 8 pre-written combinations of the playbook setups: kept only those that won at least
# about 60% of their trades in BOTH 1988-2012 and 2013 onwards, on the futures index and on Brent. They fire
# rarely (one to three times a year), so each result rests on few trades. Plain 'spring buy' also passed
# but is kept out: adding the trend condition gave higher returns on the same trades.
HIGH_PROB = [
    {"id": "all_agree_long", "name": "Full agreement: buy",
     "rule": "Buy when all 3 setups lean up at once (breakout long, spring season, curve and trend up). Hold 4 weeks."},
    {"id": "spring_with_trend", "name": "Spring buy with the trend",
     "rule": "Buy on the first trading day of February, March or April, but only if Brent is up over 1, 3 and 12 months combined. Hold 4 weeks."},
    {"id": "autumn_break_short", "name": "Autumn breakdown in a wild market: sell",
     "rule": "Sell when the 55-day breakout is short AND the autumn season is short AND oil swings more than its 1-year normal. Hold 4 weeks."},
    {"id": "season_nervous", "name": "Season trade in a nervous market",
     "rule": "Take the season trade (buy in February to April, sell in September to November) only when the oil fear index (OVX) "
             "is above its 1-year middle value. In calm markets, skip it. Hold 4 weeks. The fear index only exists since 2007, "
             "so its early record is short."},
    {"id": "season_trend200", "name": "Season trade with the long-term trend",
     "rule": "Take the season trade only when Brent is on the same side of its 200-day average: buy in February to April only "
             "above it, sell in September to November only below it. Hold 4 weeks."},
]


def _ovx_high(m: research.Market) -> list[bool | None]:
    """Was the oil fear index (OVX, known the day before) above its own 1-year median? None before 2007."""
    rows = history.load("ovx")
    if len(rows) < 260:
        return [None] * len(m.p.px)
    od, ov = [r[0] for r in rows], [r[1] for r in rows]
    out = []
    for d in m.p.dates:
        j = bisect.bisect_left(od, d) - 1
        out.append(ov[j] > statistics.median(ov[j - 249:j + 1]) if j >= 250 else None)
    return out


def _high_prob_signals(m: research.Market) -> dict[str, dict[int, int]]:
    hy = {h.id: h for h in research.build(m)}
    px, n = m.p.px, len(m.p.px)
    pos = {k: _daily_positions(m, hy[k]) for k in ("donchian55", "season", "carry_trend", "tsmom") if k in hy}
    trio = ["donchian55", "season", "carry_trend"] if "carry_trend" in pos else ["donchian55", "season", "tsmom"]
    nxt = lambda k, i: pos[k][min(i + 1, n - 1)]
    lr = [0.0] + [math.log(px[i] / px[i - 1]) for i in range(1, n)]
    wild = [i >= 250 and statistics.pstdev(lr[i - 19:i + 1]) > statistics.pstdev(lr[i - 249:i + 1]) for i in range(n)]
    ovx_hi = _ovx_high(m)

    def first(sig):
        out, prev = {}, None
        for i in sorted(sig):
            if prev is None or i != prev + 1:
                out[i] = sig[i]
            prev = i
        return out
    return {
        "all_agree_long": first({i: 1 for i in range(n) if sum(nxt(k, i) for k in trio) == 3}),
        "spring_with_trend": {i: 1 for i, d in hy["season"].signals.items() if d > 0 and nxt("tsmom", i) > 0},
        "autumn_break_short": first({i: -1 for i in range(n) if nxt("donchian55", i) < 0 and nxt("season", i) < 0 and wild[i]}),
        "season_nervous": {i: d for i, d in hy["season"].signals.items() if ovx_hi[i]},
        "season_trend200": {i: d for i, d in hy["season"].signals.items()
                            if i >= 200 and (px[i] > statistics.fmean(px[i - 200:i])) == (d > 0)},
    }


def high_prob_record(fut: research.Market, brent: research.Market) -> dict:
    out = {}
    for mk, m in (("futures", fut), ("brent", brent)):
        for sid, sig in _high_prob_signals(m).items():
            tr = research.simulate(m, research.Hypothesis(sid, "", sid, "", "", [], 20, None, sig))
            def st(T):
                if not T:
                    return None
                r = [t["ret"] for t in T]
                return {"n": len(r), "win_rate": sum(x > 0 for x in r) / len(r), "avg": statistics.fmean(r)}
            o = out.setdefault(sid, {})
            o[mk] = {"design": st([t for t in tr if t["date"] < research.SPLIT]),
                     "confirm": st([t for t in tr if t["date"] >= research.SPLIT]),
                     "last": [{x: t[x] for x in ("date", "dir", "exit_date", "ret")} for t in tr[-5:]]}
    return out


def high_prob_live(setups: list[dict], m: research.Market, record: dict) -> list[dict]:
    o = {s["id"]: (s.get("open") or {}) for s in setups}
    d = lambda k: o.get(k, {}).get("dir", 0)
    px = m.p.px
    lr = [math.log(px[i] / px[i - 1]) for i in range(len(px) - 250, len(px))]
    wild = statistics.pstdev(lr[-20:]) > statistics.pstdev(lr)
    hy = {h.id: h for h in research.build(m)}
    trend_up = (hy["tsmom"].signals.get(len(px) - 1) or 0) > 0
    active = {"all_agree_long": d("donchian55") > 0 and d("season") > 0 and d("carry_trend") > 0,
              "spring_with_trend": d("season") > 0 and trend_up,
              "autumn_break_short": d("donchian55") < 0 and d("season") < 0 and wild,
              "season_nervous": d("season") != 0 and bool(_ovx_high(m)[-1]),
              "season_trend200": d("season") != 0 and (px[-1] > statistics.fmean(px[-201:-1])) == (d("season") > 0)}
    dirs = {"autumn_break_short": -1, "season_nervous": d("season") or 1, "season_trend200": d("season") or 1}
    return [{**x, "active": active[x["id"]], "dir": dirs.get(x["id"], 1),
             "record": record.get(x["id"], {})} for x in HIGH_PROB]


# ---------------------------------------------------------------- current-market setups (round 9)
# Searched 270 rule/side/market combinations on Brent and WTI futures (your TradingView data): picked on
# Jan 2023 - Jun 2025, then checked on Jul 2025 - Dec 2026, which the pick never saw. Kept only those that
# were positive in both windows AND since 2013. They work in today's market but lack the long proof of the
# main playbook (hedge fund data only exists since 2006), so they are labelled separately.
CURRENT = [
    {"id": "cot_flow", "side": 0, "name": "Follow the hedge fund flow",
     "rule": "If hedge funds added to their net bet on rising oil over the last 4 weekly CFTC reports, buy; if they cut it, sell. Hold 4 weeks.",
     "record": [
         {"market": "WTI futures", "pick": "30 trades, won 57%, average +2.4%", "check": "16 trades, won 69%, average +6.4%", "since_2013": "166 trades, average +1.9%"},
         {"market": "Brent futures", "pick": "31 trades, won 55%, average +0.5%", "check": "16 trades, won 62%, average +5.2%", "since_2013": "170 trades, average +1.6%"}]},
    {"id": "donchian20", "side": 1, "name": "20-day breakout, buys only",
     "rule": "Buy when Brent closes above its highest close of the last 20 days. Stop 2x the average daily move. Hold 2 weeks. Ignore the sell signals.",
     "record": [
         {"market": "Brent futures", "pick": "17 trades, won 47%, average +1.6%", "check": "14 trades, won 50%, average +3.2%", "since_2013": "126 trades, average +1.1%"}]},
]


def current_live(m: research.Market) -> list[dict]:
    hy = {h.id: h for h in research.build(m)}
    out = []
    for c in CURRENT:
        h = hy.get(c["id"])
        if h and c["side"]:
            h.signals = {i: d for i, d in h.signals.items() if d == c["side"]}
        o = _open_trade(m, h) if h else None
        out.append({**c, "open": o})
    return out


# ---------------------------------------------------------------- meters
METER_H = 20   # the direction meter speaks about 4 weeks (20 trading days) ahead


def vote_table(m: research.Market, ids: list[str], horizon: int = METER_H) -> dict:
    """For each number of setups leaning up (+) or down (-), how often oil was higher `horizon` days later,
    on the futures index since 1988, split into the design and confirmation years."""
    hyps = {h.id: h for h in research.build(m)}
    pos = [_daily_positions(m, hyps[i]) for i in ids if i in hyps]
    px, out = m.p.px, {}
    for i in range(m.p.at_or_after(research.START) or 0, len(px) - horizon):
        v = int(sum(p[i + 1] for p in pos))
        per = "design" if m.p.dates[i] < research.SPLIT else "confirm"
        c = out.setdefault(str(v), {"design": [0, 0], "confirm": [0, 0]})
        c[per][0] += px[i + horizon] > px[i]
        c[per][1] += 1
    return {v: {"p_up": (c["design"][0] + c["confirm"][0]) / max(1, c["design"][1] + c["confirm"][1]),
                "days": c["design"][1] + c["confirm"][1],
                "p_up_design": c["design"][0] / max(1, c["design"][1]),
                "p_up_confirm": c["confirm"][0] / max(1, c["confirm"][1])} for v, c in out.items()}


def direction_meter(setups: list[dict], table: dict) -> dict:
    leans = [{"name": s["name"], "dir": (s.get("open") or {}).get("dir", 0)} for s in setups]
    v = sum(x["dir"] for x in leans)
    row = table.get(str(v)) or table.get("0")
    p_up = row["p_up"]
    return {"vote": v, "of": len(leans), "p_up": round(p_up, 3), "days": row["days"],
            "p_up_design": round(row["p_up_design"], 3), "p_up_confirm": round(row["p_up_confirm"], 3),
            "horizon_weeks": METER_H // 5, "leans": leans,
            "strong": abs(v) == len(leans),
            "note": ("All setups agree: the strongest reading the team has found." if abs(v) == len(leans) else
                     "Setups disagree or are flat: close to a coin flip." if abs(v) <= 1 else
                     "Most setups agree: a modest edge.")}


def momentum_meter(m: research.Market) -> dict:
    """Live trend strength (Carver's EWMAC blend, -20 to +20) and whether it is building or fading over the
    last week. Descriptive, not a forecast: the team's momentum forecasts failed their tests."""
    from . import systems
    f = systems.ewmac(m.p.px)
    now, week = f[-1] or 0.0, f[-6] or 0.0
    change = now - week
    word = ("strong up" if now >= 10 else "up" if now >= 3 else "strong down" if now <= -10 else "down" if now <= -3 else "no clear trend")
    pace = ("building" if change * (1 if now >= 0 else -1) > 2 else "fading" if change * (1 if now >= 0 else -1) < -2 else "steady")
    return {"strength": round(now, 1), "week_ago": round(week, 1), "label": word, "pace": pace,
            "curve": [round(x, 1) if x is not None else None for x in f[-60:]], "dates": m.p.dates[-60:]}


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
        _research["vote_table"] = vote_table(_research["_fut"], SETUPS)
        _research["high_prob"] = high_prob_record(_research["_fut"], _research["_brent"])
    r = _research
    depts: dict[str, dict] = {}
    for h in r["hypotheses"]:
        d = depts.setdefault(h["dept"], {"dept": h["dept"], "tested": 0, "kept": [], "rejected": []})
        d["tested"] += 1
        (d["kept"] if h["id"] in SETUPS else d["rejected"]).append(h["name"])
    lm = _live_market(r["_brent"])
    size_now = round(vol_scale(lm)[-1], 2)
    risk_eur = ACCOUNT_EUR * RISK_PER_TRADE
    dist = 2 * lm.atr[-1]
    barrels = risk_eur * EURUSD / dist if dist else 0
    sizing = {"account_eur": ACCOUNT_EUR, "risk_eur": risk_eur, "risk_distance": round(dist, 2),
              "barrels": round(barrels, 1), "eur_per_dollar_move": round(barrels / EURUSD, 1)}
    setups = live(r)
    from . import intraday
    try:
        day = intraday.refresh()
    except Exception as exc:  # noqa: BLE001
        log.warning("intraday desk failed: %s", exc)
        day = None
    return {"intraday": day, "setups": setups, "high_prob": high_prob_live(setups, lm, r["high_prob"]), "current": current_live(lm), "meters": {"direction": direction_meter(setups, r["vote_table"]), "momentum": momentum_meter(lm),
                                         "vote_table": r["vote_table"]},
            "portfolio": r["portfolio"], "size_now": size_now, "sizing": sizing, "hypotheses": r["hypotheses"], "departments": list(depts.values()),
            "tested": r["tested"], "as_of": r["as_of"], "futures_until": r["futures_until"], "split": r["split"], "cost": r["cost"],
            "risk_per_trade": RISK_PER_TRADE, "knowledge_gaps": KNOWLEDGE_GAPS, "book_systems": BOOK_SYSTEMS, "checked": time.time()}
