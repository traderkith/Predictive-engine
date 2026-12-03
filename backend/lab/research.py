"""Research desk: every department's hypotheses, tested as real trades.

How a hypothesis becomes a setup (rules fixed BEFORE testing, never tuned):
  1. Each department writes down its rule with fixed numbers taken from the
     books or standard practice (no searching for the best numbers).
  2. Every trade is simulated on Brent closing prices: enter at the close
     on the day the rule fires, exit after the holding period, or earlier
     if the stop-loss is hit at a close. Trading costs (0.15% per round
     trip) are subtracted from every trade.
  3. Design period 1988-2012, confirmation period 2013-today. The rule must
     work in BOTH, judged against oil's normal drift.
  4. Lucky-hit check: with ~30 hypotheses, a few will look good by chance.
     The Benjamini-Hochberg method (false discovery rate 10%) is applied
     across all of them.
Only rules that pass all four become "Solid" setups the portal tracks live.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import math
import statistics
from dataclasses import dataclass, field

from ..core import DATA
from . import engine, history

COST = 0.0015            # round trip: spread + slippage on a Brent CFD/future, conservative
SPLIT = "2013-01-01"     # design period before, confirmation period after
START = "1988-01-01"


# ---------------------------------------------------------------- data helpers
@dataclass
class Market:
    p: engine.Prices
    atr: list[float]

    kind: str = "brent"
    curve: dict | None = None    # for the futures market: day index -> (c1, c2, c4) prices

    @classmethod
    def load_futures(cls) -> "Market":
        """A tradable futures index: hold the 2nd-month WTI contract and roll it every month, as a futures
        or CFD trader really would. Includes the roll gain in backwardation and the roll cost in contango.
        EIA's daily futures prices run from 1985 to April 2024; your TradingView exports continue it to today."""
        c = {k: dict(history.load(k)) for k in ("fut1", "fut2", "fut3", "fut4")}
        dates = sorted(set(c["fut1"]) & set(c["fut2"]) & set(c["fut3"]) & set(c["fut4"]))
        idx, px, curve = [], [], {}
        level = 100.0
        last_roll_month = None
        for k, d in enumerate(dates):
            if k:
                y = dates[k - 1]
                c1, c2, c3 = c["fut1"][d], c["fut2"][d], c["fut3"][d]
                p1, p2, p3 = c["fut1"][y], c["fut2"][y], c["fut3"][y]
                rolled = (abs(c1 - p2) < abs(c1 - p1) and abs(c2 - p3) < abs(c2 - p2)
                          and 14 <= int(d[8:10]) <= 28 and d[:7] != last_roll_month)
                if rolled:
                    last_roll_month = d[:7]
                level *= c2 / (p3 if rolled else p2)
            idx.append(d)
            px.append(level)
            curve[k] = (c["fut1"][d], c["fut2"][d], c["fut4"][d])
        # EIA stopped publishing futures prices in April 2024. Continue with your TradingView exports of the
        # 1st and 2nd month (data/lab/history/tv_cl1.csv, tv_cl2.csv): hold the 1st month and roll it monthly.
        # The curve check uses month 2 in place of month 4 there (same sign almost always).
        t1, t2 = dict(history.load("tv_cl1")), dict(history.load("tv_cl2"))
        last = dates[-1] if dates else None
        if last and last in t1:
            more = sorted(d for d in set(t1) & set(t2) if d > last and t1[d] > 0 and t2[d] > 0)
            prev, last_roll_month = last, None
            for d in more:
                rolled = (abs(t1[d] - t2[prev]) < abs(t1[d] - t1[prev]) and 15 <= int(d[8:10]) <= 28
                          and d[:7] != last_roll_month)
                if rolled:
                    last_roll_month = d[:7]
                level *= t1[d] / (t2[prev] if rolled else t1[prev])
                idx.append(d)
                px.append(level)
                curve[len(idx) - 1] = (t1[d], t2[d], t2[d])
                prev = d
        p = engine.Prices(idx, px)
        m = cls._with_atr(p)
        m.kind, m.curve = "futures", curve
        return m

    @classmethod
    def _with_atr(cls, p: engine.Prices) -> "Market":
        atr = [0.0] * len(p.px)
        for i in range(1, len(p.px)):
            tr = abs(p.px[i] - p.px[i - 1])
            atr[i] = tr if i < 20 else atr[i - 1] + (tr - atr[i - 1]) / 20
        return cls(p, atr)

    @classmethod
    def load(cls) -> "Market":
        b = history.load("brent")
        p = engine.Prices([d for d, _ in b], [v for _, v in b])
        atr = [0.0] * len(p.px)
        for i in range(1, len(p.px)):
            tr = abs(p.px[i] - p.px[i - 1])
            atr[i] = tr if i < 20 else atr[i - 1] + (tr - atr[i - 1]) / 20
        return cls(p, atr)


def daily_asof(p: engine.Prices, rows: list[tuple], lag_days: int = 1, col: int = 1) -> list[float | None]:
    """Value of an outside daily series known at each Brent date (shifted by `lag_days` calendar days)."""
    dates = [r[0] for r in rows]
    out = []
    for d in p.dates:
        cut = (dt.date.fromisoformat(d) - dt.timedelta(days=lag_days)).isoformat()
        j = bisect.bisect_right(dates, cut) - 1
        out.append(rows[j][col] if j >= 0 else None)
    return out


def weekly_asof(p: engine.Prices, rows: list[tuple], release_lag: int = 5) -> list[int | None]:
    """Index into weekly rows that was PUBLISHED by each Brent date (EIA: week ends Fri, out Wed)."""
    pub = [(dt.date.fromisoformat(r[0]) + dt.timedelta(days=release_lag)).isoformat() for r in rows]
    return [(bisect.bisect_right(pub, d) - 1) if bisect.bisect_right(pub, d) > 0 else None for d in p.dates]


def sma(xs: list[float], n: int) -> list[float | None]:
    out, run = [None] * len(xs), 0.0
    for i, v in enumerate(xs):
        run += v
        if i >= n:
            run -= xs[i - n]
        if i >= n - 1:
            out[i] = run / n
    return out


def rsi2(px: list[float]) -> list[float | None]:
    out, up, dn = [None] * len(px), 0.0, 0.0
    a = 1 / 2
    for i in range(1, len(px)):
        ch = px[i] - px[i - 1]
        up = (1 - a) * up + a * max(ch, 0)
        dn = (1 - a) * dn + a * max(-ch, 0)
        if i > 10:
            out[i] = 100.0 if dn == 0 else 100 - 100 / (1 + up / dn)
    return out


def crossings(state: dict[int, int]) -> dict[int, int]:
    """Only the first day a condition switches on."""
    out, prev = {}, 0
    for i in sorted(state):
        if state[i] and state[i] != prev:
            out[i] = state[i]
        prev = state[i]
    return out


def zspike(vals: list[float | None], window: int, z: float, smooth: int = 7) -> dict[int, int]:
    """+1 on days the smoothed value rises above its trailing mean + z standard deviations (first day only)."""
    sm = [None] * len(vals)
    for i in range(smooth - 1, len(vals)):
        w = vals[i - smooth + 1:i + 1]
        if all(v is not None for v in w):
            sm[i] = sum(w) / smooth
    state = {}
    for i in range(window, len(vals)):
        hist = [v for v in sm[i - window:i] if v is not None]
        if sm[i] is None or len(hist) < window // 2:
            continue
        mu, sd = statistics.fmean(hist), statistics.pstdev(hist)
        state[i] = 1 if sd and sm[i] > mu + z * sd else 0
    return crossings(state)


# ---------------------------------------------------------------- hypotheses
@dataclass
class Hypothesis:
    id: str
    dept: str
    name: str
    rule: str            # plain-language trading rule
    why: str             # the book reasoning
    books: list[str]
    hold: int            # trading days
    stop_atr: float | None
    signals: dict[int, int] = field(default_factory=dict)   # day index -> +1 buy / -1 sell
    entry_delay: int = 0


def build(m: Market) -> list[Hypothesis]:
    p, px, n = m.p, m.p.px, len(m.p.px)
    H: list[Hypothesis] = []
    s200, s50, s20 = sma(px, 200), sma(px, 50), sma(px, 20)

    # ---------------- Technical desk
    sig = {}
    for i in range(252, n):
        tot = (px[i] / px[i - 21] - 1) + (px[i] / px[i - 63] - 1) + (px[i] / px[i - 252] - 1)
        sig[i] = 1 if tot > 0 else -1
    H.append(Hypothesis("tsmom", "Technical", "Trend blend (1, 3 and 12 months)",
                        "Add up Brent's change over the last 1, 3 and 12 months. Positive: buy. Negative: sell. Hold 4 weeks.",
                        "Trend followers (Carver, Bouchouev) blend several lookbacks so no single one has to be right.",
                        ["SYT-0006", "VB-0101"], 20, None, sig))
    for look, hold, nm, books in ((55, 20, "55-day breakout (Turtle rule)", ["MWSM-0004", "VB-0101"]),
                                  (20, 10, "20-day breakout", ["MWSM-0004"])):
        st = {}
        for i in range(look, n):
            w = px[i - look:i]
            st[i] = 1 if px[i] > max(w) else -1 if px[i] < min(w) else 0
        H.append(Hypothesis(f"donchian{look}", "Technical", nm,
                            f"Buy when Brent closes above its highest close of the last {look} days; sell below the lowest. "
                            f"Stop-loss 2x the average daily move. Hold {hold // 5} weeks.",
                            "Breakout systems ride the start of new trends and cut losers fast with a stop.",
                            books, hold, 2.0, {i: d for i, d in st.items() if d}))
    H.append(Hypothesis("ma50_200", "Technical", "50/200-day averages",
                        "50-day average above the 200-day: buy. Below: sell. Hold 4 weeks.",
                        "The classic 'golden cross' trend filter.", ["VB-0104", "VB-0101"], 20, None,
                        {i: (1 if s50[i] > s200[i] else -1) for i in range(n) if s50[i] and s200[i]}))
    r2 = rsi2(px)
    H.append(Hypothesis("rsi2", "Technical", "Buy the dip in an uptrend",
                        "In an uptrend (above the 200-day average), buy when the 2-day RSI drops below 10; in a downtrend, "
                        "sell when it rises above 90. Hold 1 week.",
                        "Short pullbacks inside a bigger trend tend to snap back (Connors-style mean reversion).",
                        ["VB-0013"], 5, None,
                        {i: (1 if px[i] > s200[i] and r2[i] < 10 else -1)
                         for i in range(n) if s200[i] and r2[i] is not None and
                         ((px[i] > s200[i] and r2[i] < 10) or (px[i] < s200[i] and r2[i] > 90))}))
    vol = [None] * n
    for i in range(21, n):
        rets = [math.log(px[j] / px[j - 1]) for j in range(i - 19, i + 1)]
        vol[i] = statistics.pstdev(rets)
    sq = {}
    for i in range(273, n):
        past = [v for v in vol[i - 252:i] if v is not None]
        low = sorted(past)[len(past) // 5]
        if vol[i - 1] is not None and vol[i - 1] <= low:
            w = px[i - 20:i]
            d = 1 if px[i] > max(w) else -1 if px[i] < min(w) else 0
            if d:
                sq[i] = d
    H.append(Hypothesis("squeeze", "Technical", "Quiet market breakout",
                        "When Brent has been unusually calm (volatility in its lowest 20% of the year) and then breaks a 20-day "
                        "high or low, follow the break. Stop 2x the average daily move. Hold 4 weeks.",
                        "Calm periods store energy; the first big break after one often starts a trend.",
                        ["VB-0028", "MWSM-0004"], 20, 2.0, sq))

    # ---------------- Term structure (carry): only where we have the futures curve
    if m.curve:
        carry = {i: (1 if c1 > c4 else -1) for i, (c1, _, c4) in m.curve.items()}
        H.append(Hypothesis("carry", "Fundamental", "Carry: ride backwardation",
                            "If the nearest WTI contract costs more than the 4th month (backwardation), be long; if less "
                            "(contango), be short. Hold 4 weeks, rolling the contract as futures traders do.",
                            "In backwardation a futures buyer earns the roll as the contract climbs to the spot price; in contango "
                            "the roll costs money every month (Bouchouev, Oil Trading Manual).",
                            ["VB-0120", "OTM-0116", "OTM-0089"], 20, None, carry))
        H.append(Hypothesis("carry_trend", "Technical", "Carry and trend agree",
                            "Trade only when the curve (backwardation = buy, contango = sell) and the 1-3-12 month trend point the "
                            "same way. Hold 4 weeks.",
                            "Commodity funds combine trend and carry because each filters the other's false signals.",
                            ["VB-0120", "SYT-0006"], 20, None,
                            {i: d for i, d in carry.items() if H[0].signals.get(i) == d}))

    # ---------------- Fundamental desk
    seas = {}
    for i in range(1, n):
        if p.dates[i][5:7] != p.dates[i - 1][5:7]:
            mth = int(p.dates[i][5:7])
            seas[i] = 1 if mth in (2, 3, 4) else -1 if mth in (9, 10, 11) else 0
    H.append(Hypothesis("season", "Fundamental", "Spring strength, autumn weakness",
                        "Buy on the first trading day of February, March and April; sell on the first trading day of "
                        "September, October and November. Hold 4 weeks.",
                        "Refiners buy crude in spring ahead of summer driving; demand eases in autumn.",
                        ["OTM-0153", "OTM-0157"], 20, None, {i: d for i, d in seas.items() if d}))

    gas, heat = dict(history.load("gasoline")), dict(history.load("heating"))
    crack = {i: (2 * gas[d] + heat[d]) * 42 / 3 - px[i] for i, d in enumerate(p.dates) if d in gas and d in heat}
    H.append(Hypothesis("crack", "Fundamental", "Refiner margins rising",
                        "If the refiner margin (2 parts petrol + 1 part heating oil, minus crude) rose over the last 4 weeks, "
                        "buy; if it fell, sell. Hold 4 weeks.",
                        "Fat margins make refiners run harder and buy more crude.", ["OTM-0145", "VB-0025"], 20, None,
                        {i: (1 if crack[i] > crack[i - 20] else -1) for i in crack if i - 20 in crack}))

    def seasonal_gap(rows):
        """For each weekly row: % gap to the average of the same week over the prior 5 years."""
        gaps = {}
        for k in range(270, len(rows)):
            norm = engine.seasonal_norm(rows, k)
            if norm:
                gaps[k] = rows[k][1] / norm[0] - 1
        return gaps
    gs, ds = history.load("gas_stocks"), history.load("dist_stocks")
    ggap, dgap = seasonal_gap(gs), seasonal_gap(ds)
    gi, di = weekly_asof(p, gs), weekly_asof(p, ds)
    prod = {}
    for i in range(n):
        a, b = gi[i], di[i]
        if a in ggap and b in dgap:
            g = (ggap[a] + dgap[b]) / 2
            prod[i] = 1 if g < -0.03 else -1 if g > 0.03 else 0
    H.append(Hypothesis("products", "Fundamental", "Fuel stocks tight or loose",
                        "If US petrol and diesel stocks together are more than 3% below their 5-year normal for the week, buy; "
                        "more than 3% above, sell. Hold 4 weeks.",
                        "Tight fuel stocks pull refiners to buy more crude; gluts do the opposite.",
                        ["OTM-0157", "CP-0238"], 20, None, {i: d for i, d in prod.items() if d}))

    ru = history.load("refinery_util")
    ri = weekly_asof(p, ru)
    ramp = {}
    for i in range(n):
        k = ri[i]
        if k is not None and k >= 4:
            ch = ru[k][1] - ru[k - 4][1]
            ramp[i] = 1 if ch > 2 else -1 if ch < -2 else 0
    H.append(Hypothesis("refinery", "Fundamental", "Refineries ramping up or down",
                        "If US refinery use rose more than 2 points over 4 weeks, buy; fell more than 2 points, sell. Hold 4 weeks.",
                        "Refineries are crude's buyers: running harder means more crude demand.",
                        ["OTM-0157"], 20, None, {i: d for i, d in ramp.items() if d}))

    cu = history.load("cushing")
    ci = weekly_asof(p, cu)
    cush = {}
    for i in range(n):
        k = ci[i]
        if k is not None and k >= 52:
            avg = statistics.fmean(r[1] for r in cu[k - 52:k])
            g = cu[k][1] / avg - 1
            cush[i] = 1 if g < -0.15 else -1 if g > 0.15 else 0
    H.append(Hypothesis("cushing", "Fundamental", "Cushing tank levels",
                        "If stocks at Cushing (where US crude futures are delivered) are 15% below their 1-year average, buy; "
                        "15% above, sell. Hold 4 weeks.",
                        "Cushing is the delivery point: low tanks squeeze nearby prices up.",
                        ["OTM-0116", "OTM-0141"], 20, None, {i: d for i, d in cush.items() if d}))

    uo = history.load("us_output")
    ui = weekly_asof(p, uo)
    out_sig = {}
    for i in range(n):
        k = ui[i]
        if k is not None and k >= 13:
            g = uo[k][1] / uo[k - 13][1] - 1
            out_sig[i] = -1 if g > 0.03 else 1 if g < -0.03 else 0
    H.append(Hypothesis("us_output", "Fundamental", "US shale output surging or falling",
                        "If US crude output grew more than 3% in 13 weeks, sell; fell more than 3%, buy. Hold 4 weeks.",
                        "Fast non-OPEC supply growth (shale) caps prices; supply losses lift them.",
                        ["CP-0160", "CV-0105"], 20, None, {i: d for i, d in out_sig.items() if d}))

    # ---------------- Positioning desk (hedge funds, producers)
    cot = [r for r in history.load("cot") if r[1]]
    pubs = [(dt.date.fromisoformat(r[0]) + dt.timedelta(days=3)).isoformat() for r in cot]
    nets = [(r[2] - r[3]) / r[1] for r in cot]
    flow, cover = {}, {}
    for i in range(n):
        k = bisect.bisect_right(pubs, p.dates[i]) - 1
        if k < 156:
            continue
        flow[i] = 1 if nets[k] > nets[k - 4] else -1
        w = nets[k - 155:k + 1]
        pct = 100 * sum(1 for x in w if x <= nets[k]) / len(w)
        if s20[i]:
            if pct <= 20 and px[i] > s20[i]:
                cover[i] = 1
            elif pct >= 80 and px[i] < s20[i]:
                cover[i] = -1
    H.append(Hypothesis("cot_flow", "Positioning", "Follow the hedge fund flow",
                        "If hedge funds added to their net bet on rising oil over the last 4 weekly reports, buy; if they cut it, "
                        "sell. Hold 4 weeks.",
                        "Speculators move in waves that take weeks to play out.", ["VB-0133", "VB-0131"], 20, None, flow))
    H.append(Hypothesis("squeeze_cot", "Positioning", "Crowded bet starts to crack",
                        "If hedge funds are among their most bearish 20% of the last 3 years AND Brent closes above its 20-day "
                        "average, buy (short covering). Mirror for sells. Stop 2x the average daily move. Hold 4 weeks.",
                        "A crowded trade reverses when price starts moving against the crowd.", ["VB-0134", "VB-0114"],
                        20, 2.0, cover))

    # ---------------- Geopolitics & warfare desk
    gpr = history.load("gpr")
    threats = daily_asof(p, gpr, 1, 3)
    acts = daily_asof(p, gpr, 1, 2)
    H.append(Hypothesis("gpr_threat", "Geopolitics", "War threats surge",
                        "When newspaper talk of war THREATS (Fed's Geopolitical Risk index) jumps 2 standard deviations above its "
                        "1-year normal, buy. Hold 2 weeks.",
                        "Fear moves price before barrels do: 'fear beats barrels' (McNally, Noreng).",
                        ["CV-0059", "CP-0084"], 10, 2.0, zspike(threats, 250, 2.0)))
    H.append(Hypothesis("gpr_act", "Warfare", "Shooting starts: sell the news",
                        "When reports of actual ATTACKS and war acts jump 2 standard deviations above normal, wait 5 days, then sell. "
                        "Hold 2 months.",
                        "Once war starts and supply holds up, the fear premium fades (1991, 2003, 2022 pattern).",
                        ["CP-0084", "CP-0079"], 40, None, {i: -1 for i in zspike(acts, 250, 2.0)}, entry_delay=5))
    gc = history.load("gpr_country")
    hdr = ["month", "gpr", "sau", "isr", "rus", "ukr", "ven", "egy", "tur", "usa", "chn"]
    col = {h: j for j, h in enumerate(hdr)}

    def monthly_spike(names, z=1.5):
        series = [(r[0], sum(r[col[c]] for c in names)) for r in gc]
        out = {}
        for k in range(36, len(series)):
            hist = [v for _, v in series[k - 36:k]]
            mu, sd = statistics.fmean(hist), statistics.pstdev(hist)
            if sd and series[k][1] > mu + z * sd:
                # published early the next month: act on the 8th of the following month
                m0 = dt.date.fromisoformat(series[k][0])
                nxt = (m0.replace(day=28) + dt.timedelta(days=4)).replace(day=8).isoformat()
                i = p.at_or_after(nxt)
                if i is not None:
                    out[i] = 1
        return out
    H.append(Hypothesis("mideast_risk", "Geopolitics", "Gulf and Middle East tension month",
                        "When the monthly risk index for Saudi Arabia, Israel and Egypt jumps 1.5 standard deviations above its "
                        "3-year normal, buy early the next month. Hold 4 weeks.",
                        "Most spare capacity and the main chokepoints sit in the Gulf; tension there threatens real barrels.",
                        ["CP-0199", "HC-0035"], 20, 2.0, monthly_spike(["sau", "isr", "egy"])))
    H.append(Hypothesis("russia_risk", "Geopolitics", "Russia and Ukraine tension month",
                        "When the monthly risk index for Russia and Ukraine jumps 1.5 standard deviations above its 3-year normal, "
                        "buy early the next month. Hold 4 weeks.",
                        "Russia exports about 7 million barrels a day of oil and fuel; sanctions and strikes threaten it.",
                        ["CP-0148", "OTM-0139"], 20, 2.0, monthly_spike(["rus", "ukr"])))

    events = json.loads((DATA / "lab" / "events.json").read_text(encoding="utf-8"))["events"]
    for typ, d, hold, nm, rule, why, books, dept in (
            ("war", -1, 40, "Sell the war spike", "After a war or attack in the events list: sell at the close of the first trading day. Hold 2 months.",
             "Unless barrels are lost for long, war premiums fade.", ["CP-0084", "CP-0079"], "Warfare"),
            ("opec_cut", 1, 60, "Buy OPEC cuts", "After an OPEC or OPEC+ cut: buy at the close of the first trading day. Hold 3 months.",
             "Cuts tighten the market over months.", ["CP-0066", "CP-0199"], "News & meetings"),
            ("opec_more", -1, 60, "Sell OPEC increases", "After an OPEC increase or price war: sell. Hold 3 months.",
             "Market-share fights crash prices.", ["CP-0083", "CP-0065"], "News & meetings"),
            ("sanctions", 1, 20, "Buy new sanctions", "After new sanctions on an exporter: buy. Hold 4 weeks.",
             "Sanctions remove barrels.", ["OTM-0139"], "Sanctions")):
        sig = {}
        for e in events:
            if e["type"] == typ and (i := p.at_or_after(e["date"])) is not None:
                sig[i] = d
        H.append(Hypothesis(f"ev_{typ}", dept, nm, rule, why, books, hold, None, sig))

    # ---------------- Macro desk
    dxy = daily_asof(p, history.load("dxy"))
    spx = daily_asof(p, history.load("spx"))
    vix = daily_asof(p, history.load("vix"))
    tnx = daily_asof(p, history.load("tnx"))
    sig = {}
    for i in range(63, n):
        if dxy[i] and dxy[i - 63]:
            ch = dxy[i] / dxy[i - 63] - 1
            if abs(ch) > 0.02:
                sig[i] = -1 if ch > 0 else 1
    H.append(Hypothesis("dollar", "Macro", "Weak dollar, strong oil",
                        "If the US dollar index fell more than 2% over 3 months, buy; rose more than 2%, sell. Hold 4 weeks.",
                        "Oil is priced in dollars: a weaker dollar makes it cheaper for the rest of the world.",
                        ["VB-0136", "VB-0019"], 20, None, sig))
    spx200 = sma([v or 0 for v in spx], 200)
    sig = {}
    for i in range(200, n):
        if spx[i] and vix[i]:
            if spx[i] < spx200[i] and vix[i] > 25:
                sig[i] = -1
            elif spx[i] > spx200[i] and vix[i] < 18:
                sig[i] = 1
    H.append(Hypothesis("risk_mood", "Macro", "Stock market mood",
                        "If US stocks are below their 200-day average AND the fear index (VIX) is above 25, sell oil; if stocks are "
                        "above it and VIX is below 18, buy. Hold 4 weeks.",
                        "Recessions and market panics cut oil demand (2008, 2020).", ["BDC-0076", "CP-0244"], 20, None, sig))
    sig = {}
    for i in range(63, n):
        if tnx[i] is not None and tnx[i - 63] is not None:
            ch = tnx[i] - tnx[i - 63]
            if abs(ch) > 0.5:
                sig[i] = 1 if ch > 0 else -1
    H.append(Hypothesis("yields", "Macro", "Rising yields, growing economy",
                        "If the US 10-year yield rose more than 0.5 points over 3 months, buy; fell more than 0.5, sell. Hold 4 weeks.",
                        "Rising yields usually mean faster growth and inflation, both good for oil demand.",
                        ["AOF-0046"], 20, None, sig))

    # ---------------- Volatility desk (round 4): the oil "fear index" OVX, daily since 2007
    ovx_rows = history.load("ovx")
    if ovx_rows:
        ovx = daily_asof(p, ovx_rows, 1)
        fear = {}
        for i in range(500, n):
            w = [v for v in ovx[i - 500:i] if v is not None]
            if ovx[i] is None or len(w) < 400:
                continue
            top = sorted(w)[int(len(w) * 0.9)]
            peak = max(v for v in ovx[i - 10:i + 1] if v is not None)
            fear[i] = 1 if peak >= top and ovx[i] <= 0.9 * peak else 0
        H.append(Hypothesis("ovx_fear_fade", "Volatility", "Buy when oil panic starts to fade",
                            "When the oil fear index (OVX) has been in its highest 10% of the last 2 years and then drops 10% "
                            "below its 10-day peak, buy. Stop 2x the average daily move. Hold 4 weeks.",
                            "Panic sellers pay too much for protection; once fear peaks, prices tend to recover (volatility "
                            "risk premium, Pedersen; Crude Volatility).", ["CV-0059", "EI"], 20, 2.0, crossings(fear)))
        calm = {}
        for i in range(252, n):
            w = [v for v in ovx[i - 252:i] if v is not None]
            if ovx[i] is not None and len(w) > 200 and ovx[i] < sorted(w)[len(w) // 2]:
                look = px[i - 55:i]
                d = 1 if px[i] > max(look) else -1 if px[i] < min(look) else 0
                if d:
                    calm[i] = d
        H.append(Hypothesis("donchian55_calm", "Volatility", "55-day breakout in a calm market",
                            "Same 55-day breakout, but only when the oil fear index is below its 1-year median. Stop 2x the "
                            "average daily move. Hold 4 weeks.",
                            "Breakouts from calm markets start trends; breakouts in panics often reverse (Clenow, Carver).",
                            ["MWSM-0004", "VB-0028"], 20, 2.0, calm))

    # ---------------- Supply desk (round 4): US drilling rigs (Baker Hughes count via EIA, monthly)
    rigs = history.load("rigs")
    if rigs:
        rsig = {}
        for k in range(6, len(rigs)):
            ch = rigs[k][1] / rigs[k - 6][1] - 1
            if abs(ch) > 0.15:
                m0 = dt.date.fromisoformat(rigs[k][0])
                nxt = (m0.replace(day=28) + dt.timedelta(days=4)).replace(day=8).isoformat()
                i = p.at_or_after(nxt)
                if i is not None:
                    rsig[i] = 1 if ch < 0 else -1
        H.append(Hypothesis("rigs", "Supply", "Drilling collapse or boom",
                            "If the number of US oil rigs fell more than 15% over 6 months, buy early the next month; if it rose "
                            "more than 15%, sell. Hold 3 months.",
                            "Fewer rigs today means less shale oil 6 to 12 months later; a drilling boom means a supply wave "
                            "(Oil Trading Manual, Crude Volatility).", ["OTM-0141", "CV-0105"], 60, None, rsig))
    return H


# ---------------------------------------------------------------- trading simulation
def simulate(m: Market, h: Hypothesis) -> list[dict]:
    p, px = m.p, m.p.px
    start = p.at_or_after(START) or 0
    trades, free_at = [], -1
    for i in sorted(h.signals):
        e = i + h.entry_delay
        if i < start or e <= free_at or e >= len(px) - 1:
            continue
        d = h.signals[i]
        stop = h.stop_atr * m.atr[e] if h.stop_atr and m.atr[e] else None
        x, how = min(e + h.hold, len(px) - 1), "time"
        for j in range(e + 1, min(e + h.hold, len(px) - 1) + 1):
            if stop and d * (px[j] - px[e]) <= -stop:
                x, how = j, "stop"
                break
        if e + h.hold > len(px) - 1 and how == "time":
            break   # trade not finished yet
        r = d * (px[x] / px[e] - 1) - COST
        trades.append({"i": e, "date": p.dates[e], "dir": d, "exit_date": p.dates[x], "ret": r, "exit": how,
                       "days": x - e, "drift": d * m_drift(m, e, x)})
        free_at = x
    return trades


_drift_cache: dict = {}


def m_drift(m: Market, e: int, x: int) -> float:
    """Oil's normal move over the same number of days in that era (average daily log return over the
    surrounding 10 years), so a rule isn't credited for simply being long in a bull market."""
    key = (e // 250, x - e)
    if key not in _drift_cache:
        lo, hi = max(1, e - 1250), min(len(m.p.px) - 1, e + 1250)
        mu = (math.log(m.p.px[hi] / m.p.px[lo])) / (hi - lo)
        _drift_cache[key] = math.expm1(mu * (x - e))
    return _drift_cache[key]


def stats(trades: list[dict]) -> dict | None:
    if len(trades) < 5:
        return None
    rs = [t["ret"] for t in trades]
    ex = [t["ret"] - t["drift"] for t in trades]
    wins, losses = [r for r in rs if r > 0], [r for r in rs if r <= 0]
    sd = statistics.stdev(ex)
    t = statistics.fmean(ex) / (sd / math.sqrt(len(ex))) if sd else 0.0
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in rs:
        eq *= 1 + r
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    years = max((dt.date.fromisoformat(trades[-1]["date"]) - dt.date.fromisoformat(trades[0]["date"])).days / 365.25, 1)
    return {"n": len(rs), "win_rate": len(wins) / len(rs), "avg": statistics.fmean(rs),
            "avg_win": statistics.fmean(wins) if wins else 0, "avg_loss": statistics.fmean(losses) if losses else 0,
            "profit_factor": (sum(wins) / -sum(losses)) if losses and sum(losses) < 0 else None,
            "t": t, "p": 0.5 * math.erfc(t / math.sqrt(2)), "max_drawdown": mdd, "total": eq - 1,
            "per_year": len(rs) / years, "stops": sum(1 for t_ in trades if t_["exit"] == "stop") / len(rs),
            "longs": sum(1 for t_ in trades if t_["dir"] > 0), "shorts": sum(1 for t_ in trades if t_["dir"] < 0)}


def benjamini_hochberg(ps: dict[str, float], q: float = 0.10) -> set[str]:
    items = sorted(ps.items(), key=lambda kv: kv[1])
    m, keep = len(items), 0
    for k, (_, pv) in enumerate(items, 1):
        if pv <= q * k / m:
            keep = k
    return {name for name, _ in items[:keep]}


def judge(full, design, confirm, discovered: bool) -> tuple[str, list[str]]:
    reasons = []
    ok_design = design and design["n"] >= 25 and design["t"] >= 2.0 and (design["profit_factor"] or 0) > 1.1
    ok_confirm = confirm and confirm["n"] >= 15 and confirm["avg"] > 0 and confirm["t"] >= 1.0
    if not ok_design:
        reasons.append("did not beat oil's normal moves clearly in 1988-2012")
    if not ok_confirm:
        reasons.append("did not hold up after 2013")
    if not discovered:
        reasons.append("could be a lucky hit among many tests")
    if ok_design and ok_confirm and discovered:
        return "solid", []
    if (design and design["t"] >= 1.5 and confirm and confirm["avg"] > 0 and confirm["t"] >= 0.5) or \
       (confirm and confirm["n"] >= 15 and confirm["t"] >= 2.0 and full and full["t"] >= 2.0):
        return "watch", reasons
    return "rejected", reasons


# ---------------------------------------------------------------- combined engine
def combined_engine(m: Market, hyps: list[Hypothesis], use: list[str]) -> dict:
    """Walk-forward logistic model on the daily state of the given hypotheses.
    Refit every January on all data before it; predict whether Brent is higher 20 days later."""
    p, px, n = m.p, m.p.px, len(m.p.px)
    feats = {h.id: _state_series(h, n) for h in hyps if h.id in use}
    ids = sorted(feats)
    if not ids:
        return {}
    X = [[feats[k][i] for k in ids] for i in range(n)]
    y = [1 if i + 20 < n and px[i + 20] > px[i] else 0 for i in range(n)]
    start = p.at_or_after("2000-01-01")
    preds = {}
    year, w = None, None
    for i in range(start, n):
        if p.dates[i][:4] != year:
            year = p.dates[i][:4]
            train = [j for j in range(p.at_or_after(START), i - 20, 5)]
            w = _fit([X[j] for j in train], [y[j] for j in train])
        preds[i] = _prob(w, X[i])
    calls, free_at = [], -1
    for i in sorted(preds):
        if i <= free_at or i + 20 >= n:
            continue
        pu = preds[i]
        if pu >= 0.56 or pu <= 0.44:
            d = 1 if pu >= 0.56 else -1
            r = d * (px[i + 20] / px[i] - 1) - COST
            calls.append({"date": p.dates[i], "dir": d, "p": pu, "ret": r, "drift": d * m_drift(m, i, i + 20), "exit": "time"})
            free_at = i + 20
    confirm = [c for c in calls if c["date"] >= SPLIT]
    last = n - 1
    w_now = _fit([X[j] for j in range(p.at_or_after(START), n - 20, 5)], [y[j] for j in range(p.at_or_after(START), n - 20, 5)])
    return {"features": ids, "weights": dict(zip(ids, [round(v, 3) for v in w_now[1:]])),
            "all": stats(calls), "confirm": stats(confirm), "p_up_now": _prob(w_now, X[last]),
            "calls": [{k: c[k] for k in ("date", "dir", "p", "ret")} for c in calls[-12:]]}


def _state_series(h: Hypothesis, n: int) -> list[float]:
    """Turn a hypothesis into a daily feature: its last signal, if it fired within its holding period."""
    out, last_i, last_d = [0.0] * n, -10**9, 0
    for i in range(n):
        if i in h.signals:
            last_i, last_d = i, h.signals[i]
        out[i] = float(last_d) if i - last_i <= h.hold else 0.0
    return out


def _fit(X, y, l2=1.0, iters=300, lr=0.5):
    k = len(X[0]) + 1
    w = [0.0] * k
    for _ in range(iters):
        g = [0.0] * k
        for xi, yi in zip(X, y):
            e = _prob(w, xi) - yi
            g[0] += e
            for j, v in enumerate(xi, 1):
                g[j] += e * v
        for j in range(k):
            w[j] -= lr * (g[j] / len(X) + (l2 * w[j] / len(X) if j else 0))
    return w


def _prob(w, x):
    z = w[0] + sum(a * b for a, b in zip(w[1:], x))
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


# ---------------------------------------------------------------- run everything
def evaluate(m: Market) -> tuple[list[Hypothesis], dict]:
    hyps = build(m)
    res = {}
    for h in hyps:
        tr = simulate(m, h)
        res[h.id] = {"h": h, "trades": tr, "full": stats(tr),
                     "design": stats([t for t in tr if t["date"] < SPLIT]),
                     "confirm": stats([t for t in tr if t["date"] >= SPLIT])}
    return hyps, res


def run() -> dict:
    """Main test: the tradable futures index (1985 to April 2024, includes roll gains and costs).
    Second check: Brent spot up to today, so a rule must still work in the latest years."""
    _drift_cache.clear()
    fut = Market.load_futures()
    brent = Market.load()
    f_hyps, F = evaluate(fut)
    _drift_cache.clear()
    b_hyps, B = evaluate(brent)
    ps = {k: (v["full"]["p"] if v["full"] else 1.0) for k, v in F.items()}
    discovered = benjamini_hochberg(ps)
    out = []
    for k, r in F.items():
        h = r["h"]
        verdict, reasons = judge(r["full"], r["design"], r["confirm"], k in discovered)
        b = B.get(k) or {}
        latest = stats([t for t in b.get("trades", []) if t["date"] >= SPLIT]) if b else None
        if verdict == "solid" and latest and latest["avg"] <= 0:
            verdict, reasons = "watch", ["lost money on Brent after 2013"]
        out.append({"id": k, "dept": h.dept, "name": h.name, "rule": h.rule, "why": h.why, "books": h.books,
                    "hold_days": h.hold, "stop_atr": h.stop_atr, "entry_delay": h.entry_delay,
                    "verdict": verdict, "reasons": reasons,
                    "full": r["full"], "design": r["design"], "confirm": r["confirm"],
                    "brent_full": b.get("full"), "brent_since_2013": latest,
                    "recent_trades": [{x: t[x] for x in ("date", "dir", "exit_date", "ret", "exit")} for t in (b.get("trades") or r["trades"])[-8:]]})
    order = {"solid": 0, "watch": 1, "rejected": 2}
    out.sort(key=lambda x: (order[x["verdict"]], -((x["full"] or {}).get("t") or 0)))
    return {"hypotheses": out, "as_of": brent.p.dates[-1], "futures_until": fut.p.dates[-1],
            "split": SPLIT, "cost": COST, "tested": len(out),
            "solid": [x["id"] for x in out if x["verdict"] == "solid"],
            "_fut": fut, "_brent": brent}
