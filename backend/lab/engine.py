"""The strategy test lab.

Each rule from the books is turned into a signal that says "up" or "down"
on a given day. The lab then looks at what Brent actually did over the
next few weeks, every time the signal fired in the past, and compares
that with what happens on any random day (so a rule doesn't get credit
just because oil went up over 40 years).

Honesty rules:
  * Only data known on that day is used (no peeking at the future).
  * Overlapping trades are thinned out, so one long trend isn't counted 20 times.
  * Every rule is checked in older years AND recent years separately.
    A rule only "works" if it worked in both.
  * The combined odds are tested walk-forward: at each month in the past,
    the odds use only the scores known at that time.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import math
import statistics
from dataclasses import dataclass, field

from ..core import DATA
from . import history

SHRINK = 20  # pull small samples towards "chance": 20 imaginary average cases


@dataclass
class Prices:
    dates: list[str]
    px: list[float]

    def at_or_after(self, day: str) -> int | None:
        i = bisect.bisect_left(self.dates, day)
        return i if i < len(self.dates) else None

    def at_or_before(self, day: str) -> int | None:
        i = bisect.bisect_right(self.dates, day) - 1
        return i if i >= 0 else None

    def fwd(self, i: int, h: int) -> float | None:
        j = i + h
        return self.px[j] / self.px[i] - 1 if j < len(self.px) else None


@dataclass
class Rule:
    id: str
    name: str
    idea: str            # what the books say, in plain words
    how: str             # how it was tested, in plain words
    books: list[str]
    horizon: int         # trading days held
    kind: str            # "state" (a condition that is on or off) or "event"
    split: str           # date dividing "older years" and "recent years"
    obs: list[tuple[int, int]] = field(default_factory=list)   # (price index, +1 up / -1 down)
    labels: dict[int, str] = field(default_factory=dict)       # event names by index
    combine: bool = False  # used in the combined 4-week odds
    round: int = 1         # 1 = classic rules, 2 = second batch (declared before testing)


def _add_days(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


def thin(obs: list[tuple[int, int]], h: int) -> list[tuple[int, int]]:
    """Keep a new observation only once the previous trade has ended."""
    out, last = [], -10**9
    for i, d in sorted(obs):
        if i >= last + h:
            out.append((i, d))
            last = i
    return out


# ---------------------------------------------------------------- signals
def sma_state(p: Prices, n: int = 200) -> dict[int, int]:
    out, run = {}, 0.0
    for i, v in enumerate(p.px):
        run += v
        if i >= n:
            run -= p.px[i - n]
        if i >= n - 1:
            out[i] = 1 if v > run / n else -1
    return out


def momentum_state(p: Prices, lookback: int = 252) -> dict[int, int]:
    return {i: (1 if p.px[i] > p.px[i - lookback] else -1) for i in range(lookback, len(p.px))}


def curve_state(p: Prices, f1: list[tuple], f4: list[tuple]) -> dict[int, int]:
    m4 = {d: v for d, v in f4}
    out = {}
    for d, v in f1:
        if d in m4:
            i = p.at_or_after(d)
            if i is not None and p.dates[i] == d:
                out[i] = 1 if v > m4[d] else -1
    return out


def seasonal_norm(stocks: list[tuple], k: int, years: int = 5) -> tuple[float, float] | None:
    """Average level and average weekly change for the same week of the year, prior `years` years."""
    d0 = dt.date.fromisoformat(stocks[k][0])
    levels, changes = [], []
    for y in range(1, years + 1):
        target = d0 - dt.timedelta(days=round(365.25 * y))
        # nearest weekly row to the same date y years ago
        j = bisect.bisect_left([s[0] for s in stocks[max(0, k - 53 * y - 3):k]], target.isoformat())
        j += max(0, k - 53 * y - 3)
        if j >= 1 and (j >= k or abs((dt.date.fromisoformat(stocks[j - 1][0]) - target).days)
                       < abs((dt.date.fromisoformat(stocks[j][0]) - target).days)):
            j -= 1   # the nearer of the two weeks around that date
        if 1 <= j < k and abs((dt.date.fromisoformat(stocks[j][0]) - target).days) <= 4:
            levels.append(stocks[j][1])
            changes.append(stocks[j][1] - stocks[j - 1][1])
    if len(levels) < years:
        return None
    return sum(levels) / len(levels), sum(changes) / len(changes)


def stocks_signals(p: Prices, stocks: list[tuple]) -> tuple[list, list, dict]:
    """Level vs 5-year norm (4-week rule) and weekly change vs normal (1-week rule)."""
    level, change, latest = [], [], {}
    for k in range(260, len(stocks)):
        norm = seasonal_norm(stocks, k)
        if not norm:
            continue
        avg_level, avg_change = norm
        released = _add_days(stocks[k][0], 5)  # week ends Friday, EIA publishes Wednesday
        i = p.at_or_after(released)
        gap = stocks[k][1] / avg_level - 1
        surprise = (stocks[k][1] - stocks[k - 1][1]) - avg_change   # thousand barrels
        lvl = 1 if gap < -0.02 else -1 if gap > 0.02 else 0
        chg = 1 if surprise < -2000 else -1 if surprise > 2000 else 0
        latest = {"week": stocks[k][0], "gap_pct": round(gap * 100, 1), "surprise_mb": round(surprise / 1000, 1),
                  "level_dir": lvl, "change_dir": chg}
        if i is None:
            continue
        if lvl:
            level.append((i, lvl))
        if chg:
            change.append((i, chg))
    return level, change, latest


def cot_signals(p: Prices, cot: list[tuple]) -> tuple[list, list, dict]:
    crowd, flow, latest = [], [], {}
    nets = [(r[0], (r[2] - r[3]) / r[1]) for r in cot if r[1]]
    for k in range(156, len(nets)):
        window = [x[1] for x in nets[k - 155:k + 1]]
        pct = 100 * sum(1 for x in window if x <= nets[k][1]) / len(window)
        c = 1 if pct <= 15 else -1 if pct >= 85 else 0
        f = 1 if nets[k][1] > nets[k - 4][1] else -1
        latest = {"week": nets[k][0], "percentile": round(pct), "crowd_dir": c, "flow_dir": f,
                  "net_pct_oi": round(nets[k][1] * 100, 1)}
        i = p.at_or_after(_add_days(nets[k][0], 3))  # positions as of Tuesday, published Friday
        if i is None:
            continue
        if c:
            crowd.append((i, c))
        flow.append((i, f))
    return crowd, flow, latest


def move_state(p: Prices, look: int = 20) -> dict[int, float]:
    return {i: p.px[i] / p.px[i - look] - 1 for i in range(look, len(p.px))}


# ---------------------------------------------------------------- scoring
def _windows(p: Prices, h: int, start: int, end: int) -> list[float]:
    return [r for i in range(start, end, h) if (r := p.fwd(i, h)) is not None]


def score(p: Prices, rule: Rule, obs: list[tuple[int, int]] | None = None, until: int | None = None) -> dict | None:
    """Hit rate and average move of the rule, against chance. `until` = only trades finished by that index."""
    obs = rule.obs if obs is None else obs
    trades = []
    for i, d in obs:
        r = p.fwd(i, rule.horizon)
        if r is None or (until is not None and i + rule.horizon > until):
            continue
        trades.append((i, d, math.log1p(r)))   # log moves: one freak month (April 2020) can't dominate
    if len(trades) < 3:
        return None
    first, last = trades[0][0], trades[-1][0] + 1
    base = [math.log1p(x) for x in _windows(p, rule.horizon, first, last)]
    mu = statistics.fmean(base)
    up = sum(1 for r in base if r > 0) / len(base)
    hits = sum(1 for _, d, r in trades if d * r > 0)
    excess = [d * r - d * mu for _, d, r in trades]
    n = len(trades)
    sd = statistics.stdev(excess) if n > 2 else 0
    t = statistics.fmean(excess) / (sd / math.sqrt(n)) if sd else 0.0
    chance = statistics.fmean(up if d > 0 else 1 - up for _, d, _ in trades)

    def part(sel):
        if not sel:
            return None
        h = sum(1 for _, d, r in sel if d * r > 0)
        return {"n": len(sel), "hit": h / len(sel), "avg": math.expm1(statistics.fmean(d * r for _, d, r in sel)),
                "edge": statistics.fmean(d * r - d * mu for _, d, r in sel)}

    split = p.at_or_after(rule.split) or len(p.px)
    return {"n": n, "hits": hits, "hit": hits / n, "chance": chance, "avg": math.expm1(statistics.fmean(d * r for _, d, r in trades)),
            "avg_chance": math.expm1(statistics.fmean(d * mu for _, d, _ in trades)), "t": t,
            "older": part([x for x in trades if x[0] < split]), "recent": part([x for x in trades if x[0] >= split]),
            "up_share": up, "from": p.dates[first], "to": p.dates[trades[-1][0]],
            "longs": sum(1 for _, d, _ in trades if d > 0), "shorts": sum(1 for _, d, _ in trades if d < 0)}


def verdict(s: dict | None) -> tuple[str, str]:
    """-> (key, plain words)."""
    if not s:
        return "nodata", "Not enough history to test."
    both = s["older"] and s["recent"] and s["older"]["edge"] > 0 and s["recent"]["edge"] > 0
    better = s["hit"] - s["chance"]
    if s["t"] <= -2:
        return "reverse", "History says the opposite: oil tended to move against this rule."
    if s["n"] >= 25 and s["t"] >= 2 and better >= 0.03 and both:
        return "works", "Works: beat chance clearly, in older and recent years."
    if s["t"] >= 1.3 and both and better > 0:
        return "promising", "Promising: beat chance in older and recent years, but the edge is small or the sample is short."
    if (s["t"] >= 1.3 and better > 0) or (better >= 0.05 and s["t"] > 0.5):
        return "faded", ("Right more often than chance, but not proven: it failed in older or recent years, "
                         "or the losing trades were big enough to cancel most of the wins.")
    return "no", "Does not beat chance. Moves after this signal look like random days."


def odds(s: dict, direction: int) -> float:
    """Chance the rule's call is right, pulled towards plain chance when the sample is small."""
    chance = s["up_share"] if direction > 0 else 1 - s["up_share"]
    hits = s["hit"] * s["n"]
    return (hits + SHRINK * chance) / (s["n"] + SHRINK)


# ---------------------------------------------------------------- rules
def build_rules(p: Prices) -> tuple[list[Rule], dict]:
    rules: list[Rule] = []
    live: dict = {}

    sma = sma_state(p)
    rules.append(Rule("trend200", "Follow the long trend",
                      "Trend followers (Carver, Simons' team, Bouchouev) buy when the price is above its 200-day average and sell when it is below.",
                      "Every 4 weeks since 1988: was Brent above its 200-day average? Then: did it keep going that way over the next 4 weeks?",
                      ["VB-0101", "SYT-0006", "MWSM-0004"], 20, "state", "2010-01-01",
                      thin(list(sma.items()), 20), combine=True))
    mom = momentum_state(p)
    rules.append(Rule("mom12", "Higher than a year ago",
                      "Time-series momentum: markets that rose over the last 12 months tend to keep rising for a while, and fallers keep falling.",
                      "Every 4 weeks: was Brent higher than a year earlier? Then: did it keep going that way for 4 weeks?",
                      ["SYT-0006", "VB-0133"], 20, "state", "2010-01-01", thin(list(mom.items()), 20), combine=True))

    f1, f4 = history.load("fut1"), history.load("fut4")
    cur = curve_state(p, f1, f4)
    rules.append(Rule("curve", "Oil today costs more than oil later",
                      "When oil for delivery now costs more than oil for later (backwardation), supply is tight and prices tend to hold up. "
                      "When later oil costs more (contango), there is too much oil today.",
                      "Every 4 weeks, 1988 to April 2024 (when the free EIA futures data stops): was month-1 oil dearer than month-4? "
                      "Then: what did Brent do over 4 weeks?",
                      ["OTM-0116", "VB-0120", "OTM-0089"], 20, "state", "2010-01-01", thin(list(cur.items()), 20), combine=True))

    stocks = history.load("stocks")
    level, change, st_latest = stocks_signals(p, stocks)
    live["stocks"] = st_latest
    rules.append(Rule("stocks_level", "US oil stocks low or high for the season",
                      "When storage tanks are emptier than normal for the time of year, prices tend to rise; fuller than normal, they tend to fall.",
                      "Each week since 1988: were US crude stocks more than 2% below (or above) their 5-year average for that week? "
                      "Then: what did Brent do over the next 4 weeks, from the day the report came out?",
                      ["VB-0002", "CP-0238", "OTM-0116"], 20, "state", "2010-01-01", thin(level, 20), combine=True))
    rules.append(Rule("stocks_week", "Weekly stock surprise",
                      "A bigger-than-normal weekly draw on US stocks is read as bullish; a bigger build as bearish.",
                      "Each Wednesday report since 1988: was the weekly change at least 2 million barrels away from the normal change for that week? "
                      "Buy (or sell) at the close that day, hold 1 week.",
                      ["CP-0238", "VB-0002"], 5, "state", "2010-01-01", thin(change, 5)))

    cot = history.load("cot")
    crowd, flow, cot_latest = cot_signals(p, cot)
    live["cot"] = cot_latest
    rules.append(Rule("cot_crowded", "Fade crowded hedge fund bets",
                      "When hedge funds are extremely one-sided, the trade is crowded: there is no one left to buy (or sell), and reversals follow.",
                      "Each Friday COT report since 2009: was the hedge funds' net bet in the top 15% (or bottom 15%) of the past 3 years? "
                      "Bet the other way for 4 weeks.",
                      ["VB-0134", "VB-0114"], 20, "state", "2016-01-01", thin(crowd, 20), combine=True))
    rules.append(Rule("cot_flow", "Follow the hedge fund flow",
                      "Speculators move in waves: when they have been adding bets on rising oil, prices tend to keep rising for a while.",
                      "Each Friday COT report since 2009: did hedge funds add to their net bet over the last 4 weeks? Follow them for 4 weeks.",
                      ["VB-0133", "VB-0131"], 20, "state", "2016-01-01", thin(flow, 20), combine=True))

    mv = move_state(p)
    rules.append(Rule("spike_fade", "Sell after a big spike",
                      "After a big run-up, the risk of a fall is highest: fear fades, supply answers and buyers cut back.",
                      "Each time Brent rose 15% or more in 4 weeks: bet on a fall over the next 3 months.",
                      ["CP-0244", "CP-0084"], 60, "state", "2010-01-01", thin([(i, -1) for i, r in mv.items() if r >= 0.15], 60)))
    rules.append(Rule("crash_rebound", "Buy after a crash",
                      "After a crash, low prices cut supply and lift demand, so prices tend to bounce.",
                      "Each time Brent fell 20% or more in 4 weeks: bet on a rise over the next 3 months.",
                      ["CP-0244", "CP-0083"], 60, "state", "2010-01-01", thin([(i, 1) for i, r in mv.items() if r <= -0.20], 60)))
    last = len(p.px) - 1
    live["move20"] = round(mv[last] * 100, 1) if last in mv else None

    events = json.loads((DATA / "lab" / "events.json").read_text(encoding="utf-8"))["events"]
    ev_rules = {
        "war": ("War spike fades", -1, 40,
                "A war or attack lifts prices on fear, but unless barrels are really lost for long, the fear premium fades within weeks.",
                "After each war or attack in the list (1990 to 2025): sell at the close of the first trading day and hold 2 months.",
                ["CP-0084", "CP-0079", "CV-0059"]),
        "opec_cut": ("Buy OPEC cuts", 1, 60,
                     "When OPEC cuts output, the market tightens and prices tend to rise in the months after (1999 is the classic case).",
                     "After each OPEC or OPEC+ cut in the list (1998 to 2023): buy at the close of the first trading day and hold 3 months.",
                     ["CP-0066", "CP-0199"]),
        "opec_more": ("Sell OPEC increases and price wars", -1, 60,
                      "When OPEC adds oil or fights for market share, prices tend to fall (1986, 1997, 2014, 2020).",
                      "After each OPEC increase or price war in the list (1997 to 2025): sell at the close of the first trading day and hold 3 months.",
                      ["CP-0083", "CP-0065", "CP-0162"]),
        "sanctions": ("Buy new oil sanctions", 1, 20,
                      "Sanctions on an exporter remove barrels from the market, which should lift prices.",
                      "After each new sanction on Iran, Venezuela or Russia in the list (1996 to 2025): buy and hold 4 weeks.",
                      ["OTM-0139", "HC-0035"]),
    }
    live["events"] = []
    for typ, (name, d, h, idea, how, books) in ev_rules.items():
        obs, labels = [], {}
        for e in events:
            if e.get("type") != typ:
                continue
            i = p.at_or_after(e["date"])
            if i is None:
                continue
            obs.append((i, d))
            labels[i] = e["name"]
            if last - i < h:
                live["events"].append({"rule": f"ev_{typ}", "name": e["name"], "date": e["date"], "dir": d})
        rules.append(Rule(f"ev_{typ}", name, idea, how, books, h, "event", "2010-01-01", sorted(obs), labels))


    # ---------------- round 2: declared up front, tested once (Dec 2026) ----------------
    gas, heat = dict(history.load("gasoline")), dict(history.load("heating"))
    crack = {}
    for i, d in enumerate(p.dates):
        if d in gas and d in heat:
            crack[i] = (2 * gas[d] + heat[d]) * 42 / 3 - p.px[i]   # 3-2-1 margin, $ per barrel of crude
    crack_dir = {i: (1 if crack[i] > crack[i - 20] else -1) for i in crack if i - 20 in crack}
    rules.append(Rule("crack", "Fuel margins rising",
                      "When refiners earn more from making petrol and diesel, they want more crude, which should pull crude up.",
                      "Every 4 weeks since 1987: did the refiner margin (2 parts petrol + 1 part heating oil, minus crude) rise over the last 4 weeks? "
                      "Then: what did Brent do over the next 4 weeks?",
                      ["OTM-0145", "VB-0025"], 20, "state", "2010-01-01", thin(list(crack_dir.items()), 20), combine=True, round=2))

    seas = []
    for i in range(1, len(p.dates)):
        if p.dates[i][5:7] != p.dates[i - 1][5:7]:
            m = int(p.dates[i][5:7])
            if m in (2, 3, 4):
                seas.append((i, 1))
            elif m in (9, 10, 11):
                seas.append((i, -1))
    rules.append(Rule("season", "Spring strength, autumn weakness",
                      "Demand for fuel rises into the summer driving season and refiners buy crude in spring; in autumn demand eases.",
                      "First trading day of February, March and April: buy for 4 weeks. Of September, October and November: sell for 4 weeks.",
                      ["OTM-0153", "OTM-0157"], 20, "state", "2010-01-01", seas, combine=True, round=2))

    brk = {}
    for i in range(20, len(p.px)):
        w = p.px[i - 20:i]
        if p.px[i] > max(w):
            brk[i] = 1
        elif p.px[i] < min(w):
            brk[i] = -1
    rules.append(Rule("breakout", "Follow a 4-week breakout",
                      "Trend traders buy when the price breaks above its highest level of the last 4 weeks, and sell when it breaks below the lowest.",
                      "Each new 20-day high (or low) since 1987: follow it for 2 weeks.",
                      ["MWSM-0004", "VB-0101"], 10, "state", "2010-01-01", thin(list(brk.items()), 10), round=2))

    rev = {}
    for i in range(3, len(p.px)):
        r3 = p.px[i] / p.px[i - 3] - 1
        if r3 <= -0.06:
            rev[i] = 1
        elif r3 >= 0.06:
            rev[i] = -1
    rules.append(Rule("bounce", "Fade a sharp 3-day move",
                      "Short sharp moves often overshoot on emotion and partly reverse within days.",
                      "Each time Brent moved 6% or more in 3 days since 1987: bet on a partial reversal over the next week.",
                      ["VB-0013", "OTM-0090"], 5, "state", "2010-01-01", thin(list(rev.items()), 5), round=2))

    prod, flow1 = [], []
    rows = [r for r in cot if r[1] and len(r) >= 6]
    for k in range(4, len(rows)):
        i = p.at_or_after(_add_days(rows[k][0], 3))
        if i is None:
            continue
        pn = lambda r: (r[4] - r[5]) / r[1]   # noqa: E731
        mn = lambda r: (r[2] - r[3]) / r[1]   # noqa: E731
        prod.append((i, -1 if pn(rows[k]) < pn(rows[k - 4]) else 1))
        flow1.append((i, 1 if mn(rows[k]) > mn(rows[k - 1]) else -1))
    live["cot"]["prod_dir"] = prod[-1][1] if prod else None
    rules.append(Rule("producers", "Watch producer hedging",
                      "When oil producers rush to sell future output (hedge), they think prices are high and their selling weighs on prices.",
                      "Each Friday COT report since 2006: did producers increase their net selling over the last 4 weeks? Then bet on a fall for 4 weeks (and a rise if they cut hedges).",
                      ["OTM-0118", "VB-0086"], 20, "state", "2016-01-01", thin(prod, 20), combine=True, round=2))
    rules.append(Rule("cot_flow_1w", "Hedge fund flow, one week",
                      "The same hedge fund wave idea, but for short trades: follow last week's change in their bets for one week.",
                      "Each Friday COT report since 2006: did hedge funds add bets on rising oil that week? Follow them for 1 week.",
                      ["VB-0133"], 5, "state", "2016-01-01", thin(flow1, 5), round=2))

    flow_d = dict(flow)
    both = [(i, d) for i, d in flow_d.items() if sma.get(i) == d]
    rules.append(Rule("flow_trend", "Hedge fund flow and trend agree",
                      "A signal is more reliable when two independent things agree: hedge funds are adding bets the same way the long trend points.",
                      "Each Friday since 2006 when the hedge fund flow and the 200-day trend pointed the same way: follow them for 4 weeks.",
                      ["VB-0133", "VB-0101"], 20, "state", "2016-01-01", thin(both, 20), round=2))

    shock = {}
    for i in range(1, len(p.px)):
        r1 = p.px[i] / p.px[i - 1] - 1
        if r1 >= 0.05:
            shock[i] = -1
        elif r1 <= -0.05:
            shock[i] = 1
    rules.append(Rule("shock_day", "Fade a 5% day",
                      "A single day's jump on an outage or headline often falls back when the fear eases or supply is restored.",
                      "Each day Brent moved 5% or more since 1987: bet against it for 2 weeks.",
                      ["OTM-0090", "CP-0244"], 10, "state", "2010-01-01", thin(list(shock.items()), 10), round=2))
    live["r2"] = {"crack": crack_dir.get(last), "breakout": brk.get(last), "bounce": rev.get(last), "shock_day": shock.get(last),
                  "producers": prod[-1][1] if prod else None, "cot_flow_1w": flow1[-1][1] if flow1 else None,
                  "flow_trend": (flow[-1][1] if flow and sma.get(last) == flow[-1][1] else None),
                  "season": (1 if int(p.dates[last][5:7]) in (2, 3, 4) else -1 if int(p.dates[last][5:7]) in (9, 10, 11) else None)}

    live["state"] = {
        "trend200": sma.get(last), "mom12": mom.get(last),
        "stocks_level": st_latest.get("level_dir") or None, "stocks_week": st_latest.get("change_dir") or None,
        "cot_crowded": cot_latest.get("crowd_dir") or None, "cot_flow": cot_latest.get("flow_dir"),
        "spike_fade": -1 if (mv.get(last) or 0) >= 0.15 else None,
        "crash_rebound": 1 if (mv.get(last) or 0) <= -0.20 else None,
        "curve": None,  # filled from the live futures curve in the portal
        **live["r2"],
    }
    return rules, live


# ---------------------------------------------------------------- combined odds
def combined_walk_forward(p: Prices, rules: list[Rule]) -> dict:
    """Every 4 weeks since 2010: compute the chance Brent is higher 4 weeks later, using
    only the rule scores known at that moment. Then check how often that was right."""
    comb = [r for r in rules if r.combine]
    state = {r.id: dict(sorted_state(r)) for r in comb}
    start = p.at_or_after("2010-01-01")
    calls = []
    for t in range(start, len(p.px) - 20, 20):
        prob = combined_prob(p, comb, {rid: latest_before(s, t) for rid, s in state.items()}, until=t)
        if prob is None:
            continue
        r = p.fwd(t, 20)
        calls.append((t, prob["p_up"], r))
    def bucket(lo, hi):
        sel = [(pu, r) for _, pu, r in calls if lo <= pu < hi]
        if not sel:
            return None
        return {"n": len(sel), "up_share": sum(1 for _, r in sel if r > 0) / len(sel),
                "avg": statistics.fmean(r for _, r in sel)}
    strong = [(pu, r) for _, pu, r in calls if pu >= 0.55 or pu <= 0.45]
    right = sum(1 for pu, r in strong if (pu >= 0.55) == (r > 0))
    base_up = sum(1 for _, _, r in calls if r > 0) / len(calls) if calls else 0
    chance_strong = statistics.fmean(base_up if pu >= 0.55 else 1 - base_up for pu, _ in strong) if strong else 0
    return {"months": len(calls), "calls": len(strong), "right": right,
            "hit": right / len(strong) if strong else None, "chance": chance_strong,
            "avg_move": statistics.fmean((1 if pu >= 0.55 else -1) * r for pu, r in strong) if strong else None,
            "buckets": {"down": bucket(0, 0.45), "middle": bucket(0.45, 0.55), "up": bucket(0.55, 1.01)},
            "from": p.dates[start] if start is not None else None}


def sorted_state(rule: Rule) -> list[tuple[int, int]]:
    return sorted(rule.obs)


def latest_before(obs: dict[int, int], t: int, max_age: int = 25) -> int | None:
    """The rule's reading as known at index t (only if fresh: within ~5 weeks)."""
    best = None
    for i, d in obs.items():
        if i <= t and t - i <= max_age and (best is None or i > best[0]):
            best = (i, d)
    return best[1] if best else None


def combined_prob(p: Prices, comb: list[Rule], readings: dict[str, int | None], until: int | None = None) -> dict | None:
    """Average of each active rule's chance of 'up', counting only rules that were not judged useless."""
    parts = []
    for r in comb:
        d = readings.get(r.id)
        if not d:
            continue
        s = score(p, r, until=until)
        if not s or s["n"] < 10 or s["t"] < 1.0:
            continue      # only rules that showed some edge so far
        o = odds(s, d)
        parts.append({"rule": r.id, "name": r.name, "dir": d, "p_up": o if d > 0 else 1 - o, "odds": o, "base": s["up_share"]})
    if not parts:
        return None
    # add up each rule's evidence (in log-odds) on top of the normal share of up-months
    lo = lambda q: math.log(q / (1 - q))   # noqa: E731
    base = statistics.fmean(x["base"] for x in parts)
    z = lo(base) + sum(lo(x["p_up"]) - lo(x["base"]) for x in parts)
    p_up = min(0.8, max(0.2, 1 / (1 + math.exp(-z))))
    return {"p_up": p_up, "parts": parts}


# ---------------------------------------------------------------- run
def run(curve_now: int | None = None) -> dict:
    """Run every test. Returns the full report the portal shows."""
    b = history.load("brent")
    p = Prices([d for d, _ in b], [v for _, v in b])
    rules, live = build_rules(p)
    if curve_now:
        live["state"]["curve"] = curve_now
    out = []
    for r in rules:
        s = score(p, r)
        key, words = verdict(s)
        reading = live["state"].get(r.id)
        ev = [e for e in live["events"] if e["rule"] == r.id]
        if ev:
            reading = ev[-1]["dir"]
        item = {"id": r.id, "name": r.name, "idea": r.idea, "how": r.how, "books": r.books,
                "horizon_days": r.horizon, "weeks": round(r.horizon / 5), "kind": r.kind,
                "score": s, "verdict": key, "verdict_text": words, "combine": r.combine,
                "today": reading, "today_event": ev[-1] if ev else None, "round": r.round}
        if s and reading:
            o = odds(s, reading)
            item["today_odds"] = o
        if r.kind == "event":
            item["cases"] = [{"date": p.dates[i], "name": r.labels.get(i, ""),
                              "move": p.fwd(i, r.horizon), "dir": d} for i, d in r.obs]
        out.append(item)
    order = {"works": 0, "promising": 1, "faded": 2, "no": 3, "reverse": 4, "nodata": 5}
    out.sort(key=lambda x: (order[x["verdict"]], -(x["score"] or {}).get("t", 0)))

    comb = [r for r in rules if r.combine]
    now = combined_prob(p, comb, live["state"])
    wf = combined_walk_forward(p, rules)
    return {"rules": out, "combined_now": now, "walk_forward": wf,
            "as_of": {"brent": p.dates[-1], "stocks": live["stocks"].get("week"), "cot": live["cot"].get("week"),
                      "curve_history_ends": history.as_of("fut1")},
            "live": {"stocks": live["stocks"], "cot": live["cot"], "move20": live["move20"], "events": live["events"]}}
