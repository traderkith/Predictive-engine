"""The Scoreboard: every forecaster on the desk makes odds that oil will be higher after a set time, and is
scored like a superforecaster (Tetlock and Gardner, Superforecasting).

How it works, in the order the books teach it:

1. Start from the base rate (Superforecasting). The benchmark forecaster always says "oil rises as often as it
   has risen before over this horizon". A desk only earns a place when it beats that benchmark.
2. Each desk reads one kind of evidence and turns it into a small number of states (for example "dollar
   falling / flat / rising"). Its odds for each state are the share of past cases in that state that went up,
   pulled towards the base rate when there are few cases (updating, not over-reacting).
   Desks: trend and breakouts (Murphy, Carver), seasons, the futures curve, intermarket links: dollar, bond
   yields, stocks, fear indexes (Murphy, Intermarket Analysis), geopolitical news counts (Caldara-Iacoviello
   index) and oil news volume and tone (Handbook of News Analytics), hedge fund positioning (COT), US crude
   stocks, and the Playbook's own vote.
3. Only the past is used: each forecast uses data that was known on that day, and the odds for a state are
   learnt only from cases whose outcome was already known (walk-forward, Data Analytics in Finance).
4. Scored with the Brier score against the benchmark (skill above 0 = better than the base rate), in the
   design years, the confirmation years (2013 on), and the last 3 years, with a block bootstrap luck check
   (Aronson, Evidence-Based Technical Analysis).
5. The desk forecast combines the forecasters, weighting each by its past skill only, and sharpens the
   combined odds by the amount that worked in the past (extremizing, Good Judgment Project).

A forecaster has an EDGE only when it beats the benchmark in all three periods and the luck check (p < 0.05),
and is big enough to trade: skill of 0.5% or more since 2013, with at least 30 strong calls of which 55% were right.
Only forecasters with an edge are ever sent to the phone.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..core import DATA, log
from . import history, research

DAILY_H = {"1 day": 1, "1 week": 5, "1 month": 20, "3 months": 60}
INTRA_H = {"1 hour": 1, "4 hours": 4}
PRIOR = 30            # cases of shrinkage towards the base rate
WARMUP = 500          # trading days before the first scored forecast
MIN_STATE = 40        # a state needs this many past cases before it moves away from the base rate
EDGE_P = 0.05
MIN_SKILL = 0.005     # tradable: at least 0.5% better than the base rate since 2013 ...
MIN_STRONG = 30       # ... with at least 30 strong calls since 2013 ...
MIN_HIT = 0.55        # ... of which at least 55% were right
STRONG = 0.10         # a call counts as "strong" when its odds are 10 points or more away from the base rate
HOURLY = DATA / "lab" / "history" / "cl1_60m.csv"
NEWS = "news_oil"     # data/lab/history/news_oil.csv: GDELT daily oil article counts and tone (2017 on)


# ---------------------------------------------------------------- states (the evidence each desk reads)
def _ret(px: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(px), np.nan)
    out[n:] = px[n:] / px[:-n] - 1
    return out


def _sign(x: np.ndarray, band: float = 0.0) -> np.ndarray:
    s = np.where(x > band, 1, np.where(x < -band, -1, 0)).astype(float)
    s[np.isnan(x)] = np.nan
    return s


def _z(x: np.ndarray, n: int) -> np.ndarray:
    """How unusual today's value is against its own past `n` days (only past data)."""
    out = np.full(len(x), np.nan)
    for i in range(n, len(x)):
        w = x[i - n:i]
        w = w[~np.isnan(w)]
        if len(w) > n // 2 and np.std(w) > 0 and not np.isnan(x[i]):
            out[i] = (x[i] - w.mean()) / w.std()
    return out


def _asof(m: research.Market, name: str, col: int = 1, lag: int = 1) -> np.ndarray:
    rows = history.load(name)
    if not rows:
        return np.full(len(m.p.px), np.nan)
    return np.array([np.nan if v is None else v for v in research.daily_asof(m.p, rows, lag_days=lag, col=col)], float)


def daily_states(m: research.Market) -> dict[str, tuple[str, str, np.ndarray]]:
    """name -> (desk, what it reads, state per day). States are small integers; NaN = no reading."""
    px = np.array(m.p.px, float)
    n = len(px)
    out: dict[str, tuple[str, str, np.ndarray]] = {}
    for k, lab in ((20, "1 month"), (60, "3 months"), (250, "12 months")):
        out[f"trend_{k}"] = ("Technical", f"Brent up or down over {lab}", _sign(_ret(px, k)))
    brk = np.full(n, np.nan)
    for i in range(56, n):
        w = px[i - 55:i]
        brk[i] = 1 if px[i] > w.max() else -1 if px[i] < w.min() else 0
    out["breakout_55"] = ("Technical", "Close above the 55-day high / below the 55-day low", brk)
    month = np.array([int(d[5:7]) for d in m.p.dates], float)
    out["season"] = ("Fundamental", "Calendar month", month)
    # futures curve: month 1 above month 2 = backwardation (tight market)
    f1 = {d: v for d, v in history.load("fut1")} | {d: v for d, v in history.load("tv_cl1")}
    f2 = {d: v for d, v in history.load("fut2")} | {d: v for d, v in history.load("tv_cl2")}
    dates = sorted(set(f1) & set(f2))
    rows = [(d, f1[d] / f2[d] - 1) for d in dates if f2[d] > 0]
    out["curve"] = ("Fundamental", "Futures curve: backwardation or contango", _sign(_asof_rows(m, rows), 0.002))
    for name, label, k in (("dxy", "US dollar 1-month change", 20), ("tnx", "US 10-year yield 1-month change", 20),
                           ("spx", "S&P 500 1-month change", 20)):
        v = _asof(m, name)
        out[f"inter_{name}"] = ("Intermarket", label, _sign(_ret(v, k)))
    for name, label in (("vix", "Stock fear index (VIX) unusually high or low"), ("ovx", "Oil fear index (OVX) unusually high or low")):
        out[f"fear_{name}"] = ("Intermarket", label, _sign(_z(_asof(m, name), 250), 1.0))
    g = _asof(m, "gpr", col=1)
    g7 = np.array([np.nanmean(g[max(0, i - 6):i + 1]) if not np.all(np.isnan(g[max(0, i - 6):i + 1])) else np.nan
                   for i in range(n)])
    out["news_gpr"] = ("Geopolitics", "Geopolitical risk news count (7-day) unusually high or low", _sign(_z(g7, 250), 1.0))
    ga, gt = _asof(m, "gpr", col=2), _asof(m, "gpr", col=3)
    out["news_gpr_acts"] = ("Geopolitics", "Actual events vs threats in geopolitical news", _sign(_z(ga - gt, 250), 1.0))
    # oil_news (GDELT daily files, 2013 on, no rate limit) when present, else the DOC API archive (2017 on)
    news = "oil_news" if history.load("oil_news") else NEWS
    if history.load(news):
        cnt, tone = _asof(m, news, col=1), _asof(m, news, col=3)
        allc = _asof(m, news, col=2)
        share = np.where(allc > 0, cnt / allc, np.nan)
        out["news_oil_volume"] = ("News", "Oil news volume (GDELT) unusually high or low", _sign(_z(share, 250), 1.0))
        out["news_oil_tone"] = ("News", "Oil news tone (GDELT) better or worse than normal", _sign(_z(tone, 250), 1.0))
    cot = history.load("cot")
    if cot:
        net = [(r[0], (r[2] - r[3]) / r[1]) for r in cot if r[1]]
        w = _weekly(m, net)
        out["cot_funds"] = ("Positioning", "Hedge fund net position change over 4 weeks", _sign(w - np.roll(w, 20), 0.005))
    st = history.load("stocks")
    if st:
        s = _weekly(m, [(r[0], r[1]) for r in st])
        out["us_stocks"] = ("Fundamental", "US crude stocks 1-year change unusually high or low", _sign(_z(_ret(s, 250), 750), 1.0))
    return out


def _asof_rows(m: research.Market, rows: list[tuple]) -> np.ndarray:
    return np.array([np.nan if v is None else v for v in research.daily_asof(m.p, rows, lag_days=1)], float)


def _weekly(m: research.Market, rows: list[tuple]) -> np.ndarray:
    idx = research.weekly_asof(m.p, rows)
    return np.array([np.nan if j is None else rows[j][1] for j in idx], float)


def playbook_state(m: research.Market) -> np.ndarray:
    """The Playbook's vote: how many of its 3 setups are long minus short (-3..3)."""
    from . import playbook
    hyps = {h.id: h for h in research.build(m)}
    tot = np.zeros(len(m.p.px))
    for sid in ("donchian55", "season"):
        tot += np.sign(np.array(playbook._daily_positions(m, hyps[sid]), float))
    tsm = hyps["tsmom"].signals
    tot += np.array([np.sign(tsm.get(i, 0)) for i in range(len(m.p.px))], float)
    return tot


# ---------------------------------------------------------------- walk-forward odds and scoring
@dataclass
class Track:
    name: str
    desk: str
    reads: str
    horizon: str
    h: int
    prob: np.ndarray                     # odds of "higher after h" known at each day (NaN = no forecast)
    up: np.ndarray                       # outcome (1 up, 0 down, NaN unknown)
    base: np.ndarray
    score: dict = field(default_factory=dict)


def outcomes(px: np.ndarray, h: int) -> np.ndarray:
    up = np.full(len(px), np.nan)
    up[:-h] = (px[h:] > px[:-h]).astype(float)
    return up


def base_rate(up: np.ndarray, h: int) -> np.ndarray:
    """Expanding share of up-moves, using only outcomes known on the day."""
    out = np.full(len(up), np.nan)
    ups = cnt = 0.0
    for t in range(len(up)):
        s = t - h
        if s >= 0 and not np.isnan(up[s]):
            ups += up[s]
            cnt += 1
        if cnt >= 50:
            out[t] = ups / cnt
    return out


def walk_forward(state: np.ndarray, up: np.ndarray, h: int, base: np.ndarray) -> np.ndarray:
    """Odds for today's state from past cases in the same state whose outcome is known, shrunk to the base rate."""
    out = np.full(len(up), np.nan)
    ups: dict[float, float] = {}
    cnt: dict[float, float] = {}
    for t in range(len(up)):
        s = t - h
        if s >= 0 and not np.isnan(up[s]) and not np.isnan(state[s]):
            k = state[s]
            ups[k] = ups.get(k, 0) + up[s]
            cnt[k] = cnt.get(k, 0) + 1
        k = state[t]
        if np.isnan(k) or np.isnan(base[t]):
            continue
        c = cnt.get(k, 0)
        out[t] = (ups.get(k, 0) + PRIOR * base[t]) / (c + PRIOR) if c >= MIN_STATE else base[t]
    return out


def _brier(p: np.ndarray, y: np.ndarray) -> np.ndarray:
    return (p - y) ** 2


def _boot_p(d: np.ndarray, block: int, reps: int = 500, seed: int = 7) -> float:
    """Share of block-bootstrap resamples where the forecaster did NOT beat the benchmark (one-sided p)."""
    n = len(d)
    if n < 3 * block:
        return 1.0
    rng = np.random.default_rng(seed)
    nb = n // block
    starts = rng.integers(0, n - block, size=(reps, nb))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]).reshape(reps, -1)
    means = d[idx].mean(axis=1)
    centred = means - d.mean()
    return float((centred >= d.mean()).mean())


def score(tr: Track, dates: list[str], split: str, recent_from: str) -> dict:
    ok = ~np.isnan(tr.prob) & ~np.isnan(tr.up) & ~np.isnan(tr.base)
    d_all = np.array(dates)
    res: dict = {}
    for per, sel in (("design", d_all < split), ("confirm", d_all >= split), ("recent", d_all >= recent_from)):
        k = ok & sel
        if k.sum() < 60:
            res[per] = None
            continue
        bf, bb = _brier(tr.prob[k], tr.up[k]).mean(), _brier(tr.base[k], tr.up[k]).mean()
        strong = k & (np.abs(tr.prob - tr.base) >= STRONG)
        hits = ((tr.prob[strong] > 0.5) == (tr.up[strong] == 1)).mean() if strong.sum() else None
        res[per] = {"n": int(k.sum()), "skill": round(float(1 - bf / bb), 4) if bb else 0.0,
                    "strong_calls": int(strong.sum()), "strong_hit": round(float(hits), 3) if hits is not None else None}
    k = ok
    d = _brier(tr.base[k], tr.up[k]) - _brier(tr.prob[k], tr.up[k])
    res["p"] = round(_boot_p(d, max(tr.h, 20)), 3) if k.sum() else 1.0
    periods = [res.get(x) for x in ("design", "confirm", "recent")]
    c = res.get("confirm") or {}
    res["edge"] = bool(all(p and p["skill"] > 0 for p in periods) and res["p"] < EDGE_P
                       and c.get("skill", 0) >= MIN_SKILL and c.get("strong_calls", 0) >= MIN_STRONG
                       and (c.get("strong_hit") or 0) >= MIN_HIT)
    return res


def combine(tracks: list[Track], dates: list[str]) -> np.ndarray:
    """The desk forecast: past-skill-weighted average of each forecaster's lean from the base rate, sharpened
    by the factor that scored best in earlier years. Weights and factor are re-learnt each January."""
    if not tracks:
        return np.array([])
    base = tracks[0].base
    up = tracks[0].up
    h = tracks[0].h
    lo = lambda p: np.log(np.clip(p, 0.02, 0.98) / (1 - np.clip(p, 0.02, 0.98)))  # noqa: E731
    leans = np.array([lo(t.prob) - lo(base) for t in tracks])            # forecasters x days
    errs_f = np.array([_brier(t.prob, up) for t in tracks])
    err_b = _brier(base, up)
    years = np.array([int(d[:4]) for d in dates])
    out = np.full(len(dates), np.nan)
    for y in sorted(set(years)):
        today = years == y
        first = np.argmax(today)
        known = np.arange(len(dates)) < first - h                          # outcomes known before the year starts
        if known.sum() < 750:
            continue
        w = []
        for i in range(len(tracks)):
            k = known & ~np.isnan(errs_f[i]) & ~np.isnan(err_b)
            sk = 1 - errs_f[i][k].mean() / err_b[k].mean() if k.sum() > 250 else 0
            w.append(max(sk, 0.0))
        w = np.array(w)
        if w.sum() <= 0:
            out[today] = base[today]
            continue
        lean = np.nansum(leans * w[:, None], axis=0) / w.sum()
        best, best_a = None, 1.0
        for a in (0.5, 1.0, 1.5, 2.0, 3.0):
            p = 1 / (1 + np.exp(-(lo(base) + a * lean)))
            k = known & ~np.isnan(p) & ~np.isnan(up)
            e = _brier(p[k], up[k]).mean() if k.sum() else np.inf
            if best is None or e < best:
                best, best_a = e, a
        p = 1 / (1 + np.exp(-(lo(base) + best_a * lean)))
        out[today] = p[today]
    return out


SEARCH_P = 0.01      # stricter luck check for combinations, because many are tried


def search_pairs(states: dict, px: np.ndarray, dates: list[str], recent_from: str) -> list[dict]:
    """The desk keeps looking: every pair of evidence read together (for example "dollar falling AND curve in
    backwardation") is tested on every horizon. Many are tried, so a pair needs p < 0.01 as well as skill in
    all three periods."""
    names = [n for n in states if n != "season"]
    found = []
    for hname, h in DAILY_H.items():
        up = outcomes(px, h)
        base = base_rate(up, h)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                sa, sb = states[a][2], states[b][2]
                joint = sa * 10 + sb
                prob = walk_forward(joint, up, h, base)
                prob[:WARMUP] = np.nan
                t = Track(f"{a}+{b}", "Combination", f"{states[a][1]} AND {states[b][1]}", hname, h, prob, up, base)
                t.score = score(t, dates, research.SPLIT, recent_from)
                if t.score["edge"] and t.score["p"] < SEARCH_P:
                    found.append({"horizon": hname, **_row(t)})
    return found


def run_daily(m: research.Market | None = None, search: bool = False) -> dict:
    m = m or research.Market.load()
    dates = list(m.p.dates)
    px = np.array(m.p.px, float)
    states = daily_states(m)
    try:
        states["playbook_vote"] = ("Playbook", "How many Playbook setups lean long minus short", playbook_state(m))
    except Exception as exc:  # noqa: BLE001
        log.warning("playbook vote for the scoreboard failed: %s", exc)
    recent_from = (dt.date.fromisoformat(dates[-1]) - dt.timedelta(days=3 * 365)).isoformat()
    result: dict = {"market": "Brent", "as_of": dates[-1], "split": research.SPLIT, "recent_from": recent_from,
                    "horizons": {}}
    for hname, h in DAILY_H.items():
        up = outcomes(px, h)
        base = base_rate(up, h)
        tracks = []
        for name, (desk, reads, st) in states.items():
            prob = walk_forward(st, up, h, base)
            prob[:WARMUP] = np.nan
            tracks.append(Track(name, desk, reads, hname, h, prob, up, base))
        for t in tracks:
            t.score = score(t, dates, research.SPLIT, recent_from)
        desk_p = combine(tracks, dates)
        desk = Track("desk", "All desks", "Skill-weighted mix of every forecaster, sharpened", hname, h, desk_p, up, base)
        desk.score = score(desk, dates, research.SPLIT, recent_from)
        result["horizons"][hname] = {
            "h": h, "base_now": _r(base[-1]),
            "forecasters": [_row(t) for t in tracks + [desk]],
        }
    if search:
        k = len([n for n in states if n != "season"])
        result["pairs_tested"] = k * (k - 1) // 2 * len(DAILY_H)
        result["pairs_with_edge"] = search_pairs(states, px, dates, recent_from)
    return result


def _r(x) -> float | None:
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), 3)


def _row(t: Track) -> dict:
    return {"name": t.name, "desk": t.desk, "reads": t.reads, "now": _r(t.prob[-1]), "base": _r(t.base[-1]), **t.score}


# ---------------------------------------------------------------- intraday (hourly WTI futures, 2023 on)
def load_hourly() -> tuple[list[str], np.ndarray]:
    if not HOURLY.exists():
        return [], np.array([])
    with open(HOURLY, encoding="utf-8") as fh:
        rows = list(csv.reader(fh))[1:]
    return [r[0] for r in rows], np.array([float(r[1]) for r in rows])


def hourly_states(times: list[str], px: np.ndarray) -> dict[str, tuple[str, str, np.ndarray]]:
    hours = np.array([int(t[11:13]) for t in times], float)
    wd = np.array([dt.datetime.fromisoformat(t).weekday() for t in times], float)
    return {
        "intra_last_1h": ("Day trading", "Last hour up or down", _sign(_ret(px, 1))),
        "intra_last_4h": ("Day trading", "Last 4 hours up or down", _sign(_ret(px, 4))),
        "intra_last_24h": ("Day trading", "Last 24 trading hours up or down", _sign(_ret(px, 23))),
        "intra_hour": ("Day trading", "Hour of the day", hours),
        "intra_weekday": ("Day trading", "Day of the week", wd),
        "intra_stretch": ("Day trading", "Price stretched far from its 24-hour average", _sign(_z(px, 24), 1.5)),
    }


def run_intraday() -> dict | None:
    times, px = load_hourly()
    if len(px) < 3000:
        return None
    states = hourly_states(times, px)
    days = [t[:10] for t in times]
    split = days[int(len(days) * 0.55)]
    recent_from = (dt.date.fromisoformat(days[-1]) - dt.timedelta(days=180)).isoformat()
    result = {"market": "WTI futures, hourly", "as_of": times[-1], "split": split, "recent_from": recent_from, "horizons": {}}
    for hname, h in INTRA_H.items():
        up = outcomes(px, h)
        base = base_rate(up, h)
        tracks = []
        for name, (desk, reads, st) in states.items():
            prob = walk_forward(st, up, h, base)
            prob[:1000] = np.nan
            tracks.append(Track(name, desk, reads, hname, h, prob, up, base))
        for t in tracks:
            t.score = score(t, days, split, recent_from)
        result["horizons"][hname] = {"h": h, "base_now": _r(base[-1]), "forecasters": [_row(t) for t in tracks]}
    return result


def run(m: research.Market | None = None, search: bool = False) -> dict:
    out = {"daily": run_daily(m, search), "intraday": run_intraday()}
    edges = []
    for part in ("daily", "intraday"):
        r = out.get(part)
        if not r:
            continue
        for hname, hz in r["horizons"].items():
            for f in hz["forecasters"]:
                if f.get("edge"):
                    edges.append({"part": part, "horizon": hname, **f})
    edges += [{"part": "daily", **f} for f in (out["daily"] or {}).get("pairs_with_edge", [])]
    out["edges"] = edges
    return out


if __name__ == "__main__":
    import json
    import time
    t0 = time.time()
    r = run(search=True)
    for part in ("daily", "intraday"):
        if not r.get(part):
            continue
        for hname, hz in r[part]["horizons"].items():
            print(f"\n== {part} {hname} (base now {hz['base_now']})")
            for f in hz["forecasters"]:
                s = lambda k: f[k]["skill"] if f.get(k) else None  # noqa: E731
                print(f"{f['name']:18s} des {s('design')}  conf {s('confirm')}  rec {s('recent')}  p {f['p']}  "
                      f"{'EDGE' if f['edge'] else ''}  now {f['now']}")
    print("\nedges:", json.dumps([(e['horizon'], e['name']) for e in r['edges']]), f"\n{time.time() - t0:.0f}s")
