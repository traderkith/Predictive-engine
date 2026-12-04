"""Intraday desk: day trades in crude oil, opened and closed on the same day.

Research (round 16, 4 Dec 2026) on your TradingView hourly WTI data (CL1!, all hours, Jan 2023 - Dec 2026,
plus the day-session file from Oct 2021 as an extra check). 42 day-trade rules from the books were tested as
real trades after costs of $0.04 a barrel (IG's 2.8-point spread plus slippage). Every trade has a stop, so
results are in R: 1R = the amount you risk on the trade.

One setup passed (Crabel, "Day Trading with Short Term Price Patterns and Opening Range Breakout"):

  Narrow day, then New York opening-range breakout
  1. Yesterday's high-to-low range was the smallest of the last 7 days (an "NR7" day: the market is coiled).
  2. Today, mark the high and low of the first New York hour (9:00-10:00 New York time).
  3. Buy if price breaks above that high, sell if it breaks below that low (stop orders on both sides; the
     first one filled wins, cancel the other).
  4. Stop: the other side of the first hour. Exit at 15:00 New York time (just after settlement) if not stopped.

The live part checks every 5 minutes whether today is a setup day and, at 10:00 New York time, sends the two
order levels to your phone and Mac.
"""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
from zoneinfo import ZoneInfo

from ..core import CACHE_DIR, log, store

NY = ZoneInfo("America/New_York")
ACCOUNT_EUR = 3000
RISK_EUR = 30          # 1% of the account
EURUSD = 1.08
COST = 0.04            # $ per barrel, round trip

SETUP = {
    "id": "nr7_orb",
    "name": "Narrow day, then New York opening-range breakout",
    "book": "Toby Crabel, Day Trading with Short Term Price Patterns and Opening Range Breakout",
    "market": "WTI (IG: Oil - US Crude). Tested on WTI futures; IG's US Crude CFD follows the same contract.",
    "rule": ("If yesterday's high-to-low range was the smallest of the last 7 trading days: mark the high and low of "
             "today's first New York hour (9:00-10:00). Place a buy stop just above that high and a sell stop just below "
             "that low. When one fills, cancel the other. Stop loss: the other side of the hour. Close the trade at "
             "15:00 New York time if the stop was not hit. At most one trade a day."),
    "why": ("A very quiet day stores up energy; the first hour of the main session shows which way it releases. "
            "Crabel found this in the 1980s futures pits; it still holds in oil today."),
    "record": {
        "all": {"period": "Jan 2023 - Dec 2026", "trades": 126, "win_rate": 52, "avg_r": 0.21, "avg_win_r": 1.02,
                "avg_loss_r": -0.66, "total_r": 26.5, "max_drawdown_r": -5.9, "worst_streak": 6, "per_month": 2.7},
        "years": {"2023": 6.9, "2024": 5.5, "2025": 6.7, "2026": 7.5},
        "halves": [{"period": "2023-2024", "trades": 60, "avg_r": 0.21}, {"period": "2025-2026", "trades": 66, "avg_r": 0.21}],
        "extra_check": {"period": "Oct 2021 - Dec 2022 (separate day-session file, never used to pick the rule)",
                        "trades": 43, "win_rate": 51, "avg_r": 0.19},
        "sides": {"buy": {"trades": 65, "avg_r": 0.08}, "sell": {"trades": 61, "avg_r": 0.35}},
        "luck_checks": ["Same rule on 2,000 sets of random days: beaten only 3.9% of the time.",
                        "Same days with a coin-flip direction: beaten only 2.3% of the time."],
        "costs": "After $0.04 a barrel per trade. At double costs ($0.08) it still makes +0.15R a trade.",
        "risk_dollars": "The stop is usually $0.55 to $1.00 a barrel away (middle $0.74).",
    },
    "plain": ("About 2 to 3 trades a month. Roughly half win; winners average about 1R and losers about two thirds "
              "of 1R, because many trades are closed at 15:00 before the stop. Expect +0.2R a trade on average: with "
              "€30 risk, about +€6 a trade, or about +€16 a month. Every year since 2023 was positive."),
}

# Round 16 rules that did not pass. Shown in the Test lab only.
REJECTED = [
    ("Intraday momentum (overnight move predicts the last hours)", "Gao, Han, Li and Zhou; Wen et al. (oil)",
     "Lost money: the morning direction did not carry into the close."),
    ("Opening-range breakout on every day (no narrow-day filter)", "Crabel",
     "Small plus (+0.06R) but not beyond luck; most of the edge comes from narrow days."),
    ("Opening-range breakout with the 20-day trend only", "Crabel / Murphy", "Small plus, not beyond luck."),
    ("London first-hour breakout (all days, after NR4, NR7 or inside days)", "Crabel",
     "Big winners in 2023 and 2026 but losing years in 2024 and 2025; the London range is tiny, so costs bite. Watched."),
    ("Asian range breakout into London and New York", "Crabel", "Flat."),
    ("Opening-range breakout after an inside day or an inside NR4 day", "Crabel", "Positive but too weak and too few trades."),
    ("Opening-range breakout after an NR4 day", "Crabel", "Positive in every period (+0.12R) but weaker than NR7. Watched."),
    ("Hold long or short through one session (Asia, London, New York, after settlement)", "Session drift",
     "No session drifts enough to beat costs; long in Asia and short after settlement lost clearly."),
    ("Fade or follow the New York opening gap", "Connors and Raschke", "Lost money both ways."),
    ("Follow or fade the EIA report hour (Wednesdays)", "Round 13 follow-up", "Lost money both ways."),
    ("Turtle Soup: fade a false break of yesterday's high or low", "Connors and Raschke, Street Smarts",
     "Small plus on sells only; not beyond luck."),
    ("Follow a break of yesterday's high or low", "Classic breakout", "Lost money."),
    ("Morning move followed or faded into settlement", "Intraday reversal", "Lost money both ways."),
    ("Asian move followed or faded in London", "Session spillover", "Lost money both ways."),
    ("Monday or Friday New York session, long or short", "Day-of-week effects", "Not stable: 2023-24 and 2025-26 disagree."),
    ("Noise-area breakout: trade a close outside the day's normal move band, flat by 15:00", "Zarattini, Aziz and Barbon 2024 (SSRN 4824172)",
     "Lost money on oil (-0.22R a trade, 382 trades); it works on US stocks but not on hourly WTI, even on narrow days."),
    ("First-hour candle direction, stop at its other end, 10R target or out by 15:00", "Zarattini and Aziz 2023 (SSRN 4416622)",
     "Lost money (-0.15R a trade, 987 trades). Waiting for a break of the first hour (the NR7 setup) works better than guessing from its colour."),
    ("Wednesday: follow or fade the 9:00-10:00 move into the EIA release and the hour after", "Rousse and Sevi (SSRN 2871932)",
     "Following lost money (-0.07R); fading was about flat (+0.01R, +0.11R after big moves on only 42 trades). Not an edge."),
    ("Narrow-day breakout split by calm or wild markets", "Kim (volatility regimes)",
     "Same result in both (+0.20R calm, +0.22R wild), so the filter adds nothing; the setup stays as it is."),
    ("After a big day (range 1.5x normal), follow or fade overnight", "Volatility follow-through",
     "Not stable between periods."),
]


def _bars15(wti: dict) -> list[tuple[dt.datetime, float, float, float, float]]:
    out = []
    for t, o, h, lo, c in wti.get("bars15") or []:
        if None in (o, h, lo, c):
            continue
        out.append((dt.datetime.fromtimestamp(t, NY), o, h, lo, c))
    return out


def session_date(now: dt.datetime) -> dt.date:
    """Oil's trading day runs 18:00 to 17:00 New York time; evening hours belong to the next day."""
    return (now.astimezone(NY) + dt.timedelta(hours=6)).date()


def is_nr7(daily_hl: list, today: dt.date) -> tuple[bool | None, list[float]]:
    """daily_hl: [[unix, high, low], ...] from Yahoo daily bars. Uses only finished days before today."""
    days = []
    for t, h, lo in daily_hl or []:
        if h is None or lo is None:
            continue
        d = dt.datetime.fromtimestamp(t, NY).date()
        if d < today:
            days.append((d, h - lo))
    days.sort()
    if len(days) < 7:
        return None, []
    last7 = [r for _, r in days[-7:]]
    return last7[-1] <= min(last7), last7


def opening_range(bars: list, day: dt.date) -> tuple[float, float] | None:
    """High and low of 9:00-10:00 New York time, from 15-minute bars (needs all 4)."""
    hour = [b for b in bars if b[0].date() == day and b[0].hour == 9]
    if len(hour) < 4:
        return None
    return max(b[2] for b in hour), min(b[3] for b in hour)


def size(risk_dollars: float) -> dict:
    bbl = RISK_EUR * EURUSD / risk_dollars if risk_dollars > 0 else 0
    return {"risk_eur": RISK_EUR, "barrels": round(bbl, 1), "eur_per_dollar_move": round(bbl / EURUSD, 1)}


def _local(day: dt.date, hour: int, minute: int = 0) -> dict:
    t = dt.datetime(day.year, day.month, day.day, hour, minute, tzinfo=NY)
    return {"unix": int(t.timestamp()), "new_york": t.strftime("%H:%M"), "local": t.astimezone().strftime("%H:%M")}


def status(prices: dict, now: dt.datetime | None = None) -> dict:
    """Where today's setup stands: not a setup day / waiting for the first hour / orders placed / in a trade / done."""
    now = (now or dt.datetime.now(NY)).astimezone(NY)
    wti = prices.get("wti") or {}
    today = session_date(now)
    out = {"date": today.isoformat(), "opens": _local(today, 10), "closes": _local(today, 15)}
    if today.weekday() >= 5:
        return {**out, "state": "closed", "text": "Weekend: no oil trading."}
    nr7, ranges = is_nr7(wti.get("daily_hl") or [], today)
    if nr7 is None:
        return {**out, "state": "no_data", "text": "Waiting for daily WTI prices."}
    out["ranges"] = [round(r, 2) for r in ranges]
    if not nr7:
        return {**out, "state": "no_setup",
                "text": f"No setup today: yesterday's range (${ranges[-1]:.2f}) was not the smallest of the last 7 days "
                        f"(smallest ${min(ranges):.2f}). Checked again tomorrow."}
    if now.hour < 10:
        return {**out, "state": "waiting",
                "text": "Setup day! Yesterday was the quietest of the last 7 days. Wait for the first New York hour to "
                        "finish at 10:00 New York time, then place the two orders shown here."}
    rng = opening_range(_bars15(wti), today)
    if not rng:
        return {**out, "state": "no_data", "text": "Setup day, but the first-hour prices are missing from the feed."}
    hi, lo = rng
    risk = hi - lo
    out.update({"high": round(hi, 2), "low": round(lo, 2), "risk": round(risk, 2), "size": size(risk)})
    after = [b for b in _bars15(wti) if b[0].date() == today and 10 <= b[0].hour < 15]
    trade = None
    for b in after:
        up, dn = b[2] > hi, b[3] < lo
        if up and dn:
            trade = {"dir": 0}
            break
        if up or dn:
            trade = {"dir": 1 if up else -1, "entry": round(hi if up else lo, 2), "stop": round(lo if up else hi, 2),
                     "since": b[0].strftime("%H:%M")}
            break
    if trade and trade["dir"]:
        tail = [b for b in after if b[0].strftime("%H:%M") >= trade["since"]]
        stopped = any((b[3] <= trade["stop"]) if trade["dir"] > 0 else (b[2] >= trade["stop"]) for b in tail[1:])
        trade["stopped"] = stopped
        trade["now"] = round(after[-1][4], 2) if after else None
    out["trade"] = trade
    if now.hour >= 15:
        out["state"] = "done"
        out["text"] = "Today's trade window has closed (15:00 New York time)."
    elif trade and trade["dir"]:
        out["state"] = "stopped" if trade["stopped"] else "in_trade"
        side = "BUY" if trade["dir"] > 0 else "SELL"
        out["text"] = (f"{side} filled at ${trade['entry']} (stop ${trade['stop']}). " +
                       ("The stop was hit; done for today." if trade["stopped"] else "Close it at 15:00 New York time."))
    elif trade:
        out["state"] = "skip"
        out["text"] = "Both sides broke in the same 15 minutes: skip today."
    else:
        out["state"] = "orders"
        out["text"] = (f"Place a BUY stop at ${hi:.2f} and a SELL stop at ${lo:.2f} (WTI). When one fills, cancel the other. "
                       f"Stop loss at the opposite level. Close at 15:00 New York time.")
    return out


SEEN = CACHE_DIR / "intraday_seen.json"


def notify(st: dict) -> None:
    """One phone/Mac alert per day, when the two order levels are known."""
    if st.get("state") not in ("orders", "in_trade"):
        return
    try:
        seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    except Exception:  # noqa: BLE001
        seen = set()
    key = f"nr7_orb:{st['date']}"
    if key in seen:
        return
    seen.add(key)
    SEEN.write_text(json.dumps(sorted(seen)[-60:]))
    sz = st.get("size") or {}
    msg = (f"Buy stop ${st['high']}, sell stop ${st['low']} (WTI / IG US Crude). Stop = other side (${st['risk']} away). "
           f"Size about {sz.get('barrels')} barrels for €{RISK_EUR} risk. Close at 15:00 New York "
           f"({st['closes']['local']} your time).")
    from .. import phone
    phone.send(f"DAY TRADE: {SETUP['name']}\n{st['text'] if st['state'] == 'in_trade' else ''}\n{msg}".replace("\n\n", "\n"))
    if sys.platform == "darwin":
        try:
            subprocess.run(["osascript", "-e", f'display notification "{msg}" with title "Day trade: NR7 breakout" sound name "Glass"'],
                           timeout=5, check=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("notification failed: %s", exc)


def refresh() -> dict:
    st = status(store.get("prices").data or {})
    try:
        notify(st)
    except Exception as exc:  # noqa: BLE001
        log.warning("intraday alert failed: %s", exc)
    return {"setup": SETUP, "today": st, "cost": COST,
            "rejected": [{"name": n, "book": b, "result": r} for n, b, r in REJECTED]}
