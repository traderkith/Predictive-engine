"""Direction odds and momentum tracker (round 6).

Two walk-forward models per market (Brent and WTI), refit every January on all data before it, so every
prediction in the test years 2016-today is one the model could have made live:

  1. Direction: probability that price is higher 20 trading days (4 weeks) from now.
  2. Momentum: given the current trend (sign of the 3-month move), probability that the next 10 trading
     days move further in the trend's direction (continue) rather than against it (fade / turn).

Inputs come from every pillar the team tracks, each lagged to when it was really known: trend and price,
volatility, hedge fund and producer positions (CFTC), US crude stocks vs normal, refiner margins, the
Geopolitical Risk index, OPEC/sanctions/war events, the dollar, stocks, yields, VIX and the oil fear index.
The model is plain L2-regularised logistic regression on standardised inputs: few knobs, hard to overfit.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import math
import statistics

from ..core import DATA
from . import engine, history, research

TEST_FROM = "2016-01-01"
CALIB_FROM = "2006-01-01"   # raw predictions from here; each test year is recalibrated on earlier years only
H_DIR, H_MOM = 20, 10


# ---------------------------------------------------------------- features
def _gap_series(p: engine.Prices, rows: list[tuple]) -> list[float | None]:
    """US crude stocks: % gap to the 5-year normal for that week, as published by each day."""
    gaps = {}
    for k in range(270, len(rows)):
        norm = engine.seasonal_norm(rows, k)
        if norm:
            gaps[k] = rows[k][1] / norm[0] - 1
    idx = research.weekly_asof(p, rows)
    return [gaps.get(k) if k is not None else None for k in idx]


def features(p: engine.Prices) -> tuple[list[str], list[list[float | None]]]:
    px, n = p.px, len(p.px)
    lr = [0.0] + [math.log(px[i] / px[i - 1]) for i in range(1, n)]
    names, cols = [], []

    def add(name, col):
        names.append(name)
        cols.append(col)

    def ret(k):
        return [math.log(px[i] / px[i - k]) if i >= k else None for i in range(n)]
    vol20 = [statistics.pstdev(lr[i - 19:i + 1]) if i >= 20 else None for i in range(n)]
    vol250 = [statistics.pstdev(lr[i - 249:i + 1]) if i >= 250 else None for i in range(n)]
    for k, nm in ((5, "ret_1w"), (21, "ret_1m"), (63, "ret_3m"), (252, "ret_12m")):
        r = ret(k)
        add(nm, [r[i] / (vol20[i] * math.sqrt(k)) if r[i] is not None and vol20[i] else None for i in range(n)])
    s200, s50 = research.sma(px, 200), research.sma(px, 50)
    add("vs_200d", [math.log(px[i] / s200[i]) if s200[i] else None for i in range(n)])
    add("ma50_vs_200", [math.log(s50[i] / s200[i]) if s50[i] and s200[i] else None for i in range(n)])
    rng = []
    for i in range(n):
        if i < 55:
            rng.append(None)
            continue
        hi, lo = max(px[i - 55:i + 1]), min(px[i - 55:i + 1])
        rng.append((2 * (px[i] - lo) / (hi - lo) - 1) if hi > lo else 0.0)
    add("range_55d", rng)
    add("vol_ratio", [math.log(vol20[i] / vol250[i]) if vol20[i] and vol250[i] else None for i in range(n)])
    doy = [dt.date.fromisoformat(d).timetuple().tm_yday for d in p.dates]
    add("season_sin", [math.sin(2 * math.pi * x / 365.25) for x in doy])
    add("season_cos", [math.cos(2 * math.pi * x / 365.25) for x in doy])

    # positioning (CFTC, released Friday for Tuesday: use 3 days later)
    cot = [r for r in history.load("cot") if r[1]]
    pubs = [(dt.date.fromisoformat(r[0]) + dt.timedelta(days=3)).isoformat() for r in cot]
    mm = [(r[2] - r[3]) / r[1] for r in cot]
    pr = [((r[4] - r[5]) / r[1]) if len(r) > 5 else 0.0 for r in cot]
    a, b, c = [], [], []
    for d in p.dates:
        k = bisect.bisect_right(pubs, d) - 1
        if k < 156:
            a.append(None), b.append(None), c.append(None)
            continue
        w = mm[k - 155:k + 1]
        a.append(sum(1 for x in w if x <= mm[k]) / len(w) - 0.5)
        b.append(mm[k] - mm[k - 4])
        c.append(pr[k] - pr[k - 4])
    add("funds_percentile", a)
    add("funds_4w_change", b)
    add("producers_4w_change", c)

    # fundamentals
    gap = _gap_series(p, history.load("stocks"))
    add("stocks_vs_normal", gap)
    add("stocks_gap_change", [gap[i] - gap[i - 20] if i >= 20 and gap[i] is not None and gap[i - 20] is not None else None
                              for i in range(n)])
    gas, heat = research.daily_asof(p, history.load("gasoline")), research.daily_asof(p, history.load("heating"))
    crack = [((2 * g + h) * 42 / 3 - px[i]) / px[i] if g and h else None for i, (g, h) in enumerate(zip(gas, heat))]
    add("margin_1m_change", [crack[i] - crack[i - 20] if i >= 20 and crack[i] is not None and crack[i - 20] is not None else None
                             for i in range(n)])

    # geopolitics (daily GPR index, 30-day average vs its 1-year normal)
    for col, nm in ((3, "war_threats"), (2, "war_acts")):
        g = research.daily_asof(p, history.load("gpr"), 1, col)
        out = []
        for i in range(n):
            w = [v for v in g[max(0, i - 29):i + 1] if v is not None]
            h = [v for v in g[max(0, i - 279):max(0, i - 29)] if v is not None]
            out.append((statistics.fmean(w) - statistics.fmean(h)) / (statistics.pstdev(h) or 1) if len(w) > 20 and len(h) > 200 else None)
        add(nm, out)
    events = json.loads((DATA / "lab" / "events.json").read_text(encoding="utf-8"))["events"]
    for typ, win, nm in (("opec_cut", 60, "opec_cut_recent"), ("opec_more", 60, "opec_more_recent"),
                         ("sanctions", 20, "sanctions_recent"), ("war", 40, "war_recent")):
        idx = [p.at_or_after(e["date"]) for e in events if e["type"] == typ]
        flag = [0.0] * n
        for i0 in idx:
            if i0 is not None:
                for j in range(i0, min(n, i0 + win)):
                    flag[j] = 1.0
        add(nm, flag)

    # macro and fear
    for nm, key, k in (("dollar_3m", "dxy", 63), ("stocks_3m", "spx", 63)):
        s = research.daily_asof(p, history.load(key))
        add(nm, [math.log(s[i] / s[i - k]) if i >= k and s[i] and s[i - k] else None for i in range(n)])
    t = research.daily_asof(p, history.load("tnx"))
    add("yield_3m", [t[i] - t[i - 63] if i >= 63 and t[i] is not None and t[i - 63] is not None else None for i in range(n)])
    v = research.daily_asof(p, history.load("vix"))
    add("vix", [math.log(x) if x else None for x in v])
    o = research.daily_asof(p, history.load("ovx"))
    add("oil_fear", [math.log(x) if x else None for x in o])
    return names, [list(r) for r in zip(*cols)]


# ---------------------------------------------------------------- model
def _standardise(X, rows):
    k = len(X[0])
    mu, sd = [], []
    for j in range(k):
        v = [X[i][j] for i in rows if X[i][j] is not None]
        m = statistics.fmean(v) if v else 0.0
        s = statistics.pstdev(v) if len(v) > 1 else 1.0
        mu.append(m)
        sd.append(s or 1.0)
    return mu, sd


def _z(x, mu, sd):
    return [max(-4.0, min(4.0, (v - m) / s)) if v is not None else 0.0 for v, m, s in zip(x, mu, sd)]


def fit(Z, y, l2=5.0, iters=300, lr=0.5):
    """L2-regularised logistic regression by gradient descent (numpy)."""
    import numpy as np
    A = np.asarray(Z, dtype=float)
    A = np.hstack([np.ones((len(A), 1)), A])
    t = np.asarray(y, dtype=float)
    w = np.zeros(A.shape[1])
    reg = np.full(A.shape[1], l2 / len(A))
    reg[0] = 0.0
    for _ in range(iters):
        q = 1 / (1 + np.exp(-np.clip(A @ w, -30, 30)))
        w -= lr * (A.T @ (q - t) / len(A) + reg * w)
    return [float(v) for v in w]


def prob(w, z):
    s = w[0] + sum(a * b for a, b in zip(w[1:], z))
    return 1 / (1 + math.exp(-max(-30, min(30, s))))


def walk_forward(p: engine.Prices, X, target: list[int | None], horizon: int, start: str = "1990-01-01"):
    """Refit every January on all earlier days whose outcome was already known; predict that year's days."""
    n = len(p.px)
    first = p.at_or_after(start) or 0
    preds, year, w, mu, sd = {}, None, None, None, None
    t0 = p.at_or_after(CALIB_FROM)
    for i in range(t0, n):
        if p.dates[i][:4] != year:
            year = p.dates[i][:4]
            train = [j for j in range(first, i - horizon, 3) if target[j] is not None]
            mu, sd = _standardise(X, train)
            w = fit([_z(X[j], mu, sd) for j in train], [target[j] for j in train])
        preds[i] = prob(w, _z(X[i], mu, sd))
    # the live model: everything known up to today
    train = [j for j in range(first, n - horizon, 3) if target[j] is not None]
    mu, sd = _standardise(X, train)
    w = fit([_z(X[j], mu, sd) for j in train], [target[j] for j in train])
    return preds, (w, mu, sd)


def calibrate(p: engine.Prices, raw: dict[int, float], target: list[int | None], horizon: int) -> tuple[dict[int, float], tuple]:
    """Platt scaling, walk-forward: each January, fit outcome ~ logit(raw odds) on all earlier predictions whose
    outcome was known, and apply it to that year. Fixes over-confidence without peeking ahead."""
    def lg(q):
        q = min(max(q, 1e-4), 1 - 1e-4)
        return math.log(q / (1 - q))
    out, year, w = {}, None, None
    keys = sorted(raw)
    t0 = p.at_or_after(TEST_FROM)
    for i in keys:
        if i < t0:
            continue
        if p.dates[i][:4] != year:
            year = p.dates[i][:4]
            past = [j for j in keys if j < i - horizon and target[j] is not None]
            w = fit([[lg(raw[j])] for j in past], [target[j] for j in past], l2=1.0, iters=500)
        out[i] = prob(w, [lg(raw[i])])
    past = [j for j in keys if j < len(p.px) - horizon and target[j] is not None]
    return out, fit([[lg(raw[j])] for j in past], [target[j] for j in past], l2=1.0, iters=500)


# ---------------------------------------------------------------- scoring
def score(preds: dict[int, float], target: list[int | None]) -> dict:
    pairs = [(preds[i], target[i]) for i in sorted(preds) if target[i] is not None]
    base = statistics.fmean(y for _, y in pairs)
    brier = statistics.fmean((q - y) ** 2 for q, y in pairs)
    brier0 = statistics.fmean((base - y) ** 2 for _, y in pairs)
    acc = statistics.fmean(1 if (q > 0.5) == (y == 1) else 0 for q, y in pairs)
    bins = []
    for lo, hi in ((0, 0.4), (0.4, 0.45), (0.45, 0.5), (0.5, 0.55), (0.55, 0.6), (0.6, 1.01)):
        sel = [(q, y) for q, y in pairs if lo <= q < hi]
        if sel:
            bins.append({"from": lo, "to": min(hi, 1), "n": len(sel), "said": statistics.fmean(q for q, _ in sel),
                         "happened": statistics.fmean(y for _, y in sel)})
    # rank quality: AUC
    pos = sorted(q for q, y in pairs if y == 1)
    neg = [q for q, y in pairs if y == 0]
    auc = statistics.fmean(bisect.bisect_left(pos, q) / len(pos) for q in neg) if pos and neg else 0.5
    return {"n": len(pairs), "base_rate": base, "accuracy": acc, "brier_skill": 1 - brier / brier0 if brier0 else 0,
            "auc": 1 - auc, "bins": bins}


def trade(p: engine.Prices, preds: dict[int, float], horizon: int, hi=0.55, lo=0.45, direction: list[int] | None = None):
    """Non-overlapping trades: buy when p >= hi, sell when p <= lo (or, for momentum, follow / fade the trend)."""
    px, out, free = p.px, [], -1
    for i in sorted(preds):
        if i <= free or i + horizon >= len(px):
            continue
        q = preds[i]
        if q >= hi:
            d = 1
        elif q <= lo:
            d = -1
        else:
            continue
        if direction is not None:
            d = d * direction[i]
        r = d * (px[i + horizon] / px[i] - 1) - research.COST
        out.append({"date": p.dates[i], "dir": d, "ret": r, "p": q})
        free = i + horizon
    return out


def trade_stats(tr: list[dict]) -> dict | None:
    if len(tr) < 5:
        return None
    rs = [t["ret"] for t in tr]
    sd = statistics.stdev(rs)
    return {"n": len(rs), "win_rate": sum(r > 0 for r in rs) / len(rs), "avg": statistics.fmean(rs),
            "t": statistics.fmean(rs) / (sd / math.sqrt(len(rs))) if sd else 0,
            "longs": sum(t["dir"] > 0 for t in tr), "shorts": sum(t["dir"] < 0 for t in tr),
            "long_avg": statistics.fmean([t["ret"] for t in tr if t["dir"] > 0] or [0]),
            "short_avg": statistics.fmean([t["ret"] for t in tr if t["dir"] < 0] or [0])}


# ---------------------------------------------------------------- run
def market(name: str) -> engine.Prices:
    rows = history.load(name)
    # WTI closed below zero on 20 April 2020; floor at $1 so log returns stay defined
    return engine.Prices([d for d, _ in rows], [max(v, 1.0) for _, v in rows])


def run_market(p: engine.Prices) -> dict:
    names, X = features(p)
    n, px = len(p.px), p.px
    up = [1 if i + H_DIR < n and px[i + H_DIR] > px[i] else None if i + H_DIR >= n else 0 for i in range(n)]
    trend = [1 if i >= 63 and px[i] > px[i - 63] else -1 for i in range(n)]
    cont = [None if i + H_MOM >= n else (1 if trend[i] * (px[i + H_MOM] - px[i]) > 0 else 0) for i in range(n)]
    # momentum model gets the inputs turned to the trend's side, plus how old the trend is
    age, a = [], 0
    for i in range(n):
        a = a + 1 if i and trend[i] == trend[i - 1] else 0
        age.append(math.log1p(a))
    Xm = [[(v * trend[i] if v is not None and nm not in ("vol_ratio", "vix", "oil_fear", "season_sin", "season_cos") else v)
           for v, nm in zip(row, names)] + [age[i]] for i, row in enumerate(X)]
    raw_d, live_d = walk_forward(p, X, up, H_DIR)
    raw_m, live_m = walk_forward(p, Xm, cont, H_MOM)
    pd_, cal_d = calibrate(p, raw_d, up, H_DIR)
    pm_, cal_m = calibrate(p, raw_m, cont, H_MOM)
    live_d, live_m = (*live_d, cal_d), (*live_m, cal_m)
    td = trade(p, pd_, H_DIR)
    tm = trade(p, pm_, H_MOM, direction=trend)
    recent = lambda tr: trade_stats([t for t in tr if t["date"] >= "2025-01-01"])
    return {"features": names, "direction": score(pd_, up), "momentum": score(pm_, cont),
            "direction_trades": trade_stats(td), "direction_trades_2025": recent(td),
            "momentum_trades": trade_stats(tm), "momentum_trades_2025": recent(tm),
            "_live": (live_d, live_m, X[-1], Xm[-1], trend[-1]), "_preds": (pd_, pm_)}
