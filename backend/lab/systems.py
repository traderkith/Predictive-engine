"""Round 5: full trading systems from the books, traded as continuous positions.

Unlike the research desk's fixed-hold trades, these systems hold a position every day whose size follows a
forecast, as the professionals in the uploaded books do. Parameters are the books' published defaults, fixed
before testing:

  * Carver, Systematic Trading: EWMAC trend at three speeds (16/64, 32/128, 64/256 days), each forecast
    scaled to an average absolute value of 10 and capped at 20, blended equally; plus a carry forecast from
    the futures curve. Position = forecast / 10 x volatility scaling.
  * Clenow, Following the Trend: trade only with the trend (50-day average above / below the 100-day),
    enter on a 50-day breakout close, exit on a 3x ATR trailing stop. Sized by ATR.

Each system is judged the same way as the research desk: costs on every change of position, design years
1988-2012, confirmation 2013 onwards, plus the latest 2 years ("current market") on Brent to today.
"""
from __future__ import annotations

import math
import random
import statistics

from . import research

TARGET = 0.30          # each system aims at oil's typical 30%-a-year swing
SPEEDS = ((16, 64), (32, 128), (64, 256))


def ema(xs: list[float], n: int) -> list[float]:
    a, out = 2 / (n + 1), []
    for i, v in enumerate(xs):
        out.append(v if i == 0 else out[-1] + a * (v - out[-1]))
    return out


def daily_vol(px: list[float], n: int = 36) -> list[float]:
    """Exponentially weighted standard deviation of daily returns (Carver's 36-day half-life-ish span)."""
    a, var, out = 2 / (n + 1), 0.0, [0.0]
    for i in range(1, len(px)):
        r = px[i] / px[i - 1] - 1
        var = r * r if i == 1 else var + a * (r * r - var)
        out.append(math.sqrt(var))
    return out


def _scale(f: list[float | None], start: int) -> list[float | None]:
    """Scale a raw forecast so its average absolute value is 10, using only data up to each day; cap +-20."""
    out, tot, cnt = [None] * len(f), 0.0, 0
    for i, v in enumerate(f):
        if v is None:
            continue
        tot, cnt = tot + abs(v), cnt + 1
        if i >= start and cnt > 250 and tot:
            out[i] = max(-20.0, min(20.0, v * 10 / (tot / cnt)))
    return out


def ewmac(px: list[float]) -> list[float | None]:
    vol = daily_vol(px)
    fs = []
    for f, s in SPEEDS:
        ef, es = ema(px, f), ema(px, s)
        raw = [((ef[i] - es[i]) / (px[i] * vol[i])) if i > s and vol[i] else None for i in range(len(px))]
        fs.append(_scale(raw, s))
    out = []
    for i in range(len(px)):
        vals = [x[i] for x in fs if x[i] is not None]
        out.append(max(-20.0, min(20.0, 1.15 * sum(vals) / len(vals))) if len(vals) == len(fs) else None)
    return out


def carry_forecast(m: research.Market) -> list[float | None]:
    """Annualised roll yield between the 1st and 2nd month (about 1 month apart), divided by annual volatility."""
    vol = daily_vol(m.p.px)
    raw = [None] * len(m.p.px)
    if not m.curve:
        return raw
    for i, (c1, c2, _) in m.curve.items():
        if c1 > 0 and c2 > 0 and vol[i]:
            raw[i] = ((c1 - c2) / c2 * 12) / (vol[i] * math.sqrt(252))
    return _scale(raw, 300)


def clenow(m: research.Market) -> list[float]:
    """Clenow core trend model: +1/-1/0 position."""
    px, atr = m.p.px, m.atr
    e50, e100 = ema(px, 50), ema(px, 100)
    pos, d, best = [0.0] * len(px), 0, 0.0
    for i in range(100, len(px)):
        if d:
            best = max(best, px[i]) if d > 0 else min(best, px[i])
            if d * (best - px[i]) >= 3 * atr[i]:
                d = 0
        if not d:
            w = px[i - 50:i]
            if e50[i] > e100[i] and px[i] > max(w):
                d, best = 1, px[i]
            elif e50[i] < e100[i] and px[i] < min(w):
                d, best = -1, px[i]
        pos[i] = float(d)
    return pos


def run_positions(m: research.Market, raw_pos: list[float | None], cost: float = research.COST) -> list[tuple[str, float]]:
    """Daily returns of holding raw_pos (decided at day i's close, earning day i+1), scaled by volatility.
    Cost: half the round-trip cost per unit of position change."""
    px, vol = m.p.px, daily_vol(m.p.px)
    rets, prev = [], 0.0
    for j in range(1, len(px)):
        i = j - 1
        p = raw_pos[i] or 0.0
        size = min(2.0, TARGET / (vol[i] * math.sqrt(252))) if vol[i] else 0.0
        pos = p * size
        r = pos * (px[j] / px[i] - 1) - abs(pos - prev) * cost / 2
        prev = pos
        if m.p.dates[j] >= research.START:
            rets.append((m.p.dates[j], r))
    return rets


def summary(rets: list[tuple[str, float]]) -> dict | None:
    v = [r for _, r in rets]
    if len(v) < 250:
        return None
    mu, sd = statistics.fmean(v), statistics.pstdev(v)
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in v:
        eq *= 1 + r
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    return {"sharpe": mu / sd * math.sqrt(252) if sd else 0, "per_year": mu * 252, "t": mu / sd * math.sqrt(len(v)) if sd else 0,
            "max_drawdown": mdd, "from": rets[0][0], "to": rets[-1][0]}


def split(rets, latest_from: str) -> dict:
    years: dict[str, float] = {}
    for d, r in rets:
        years[d[:4]] = years.get(d[:4], 1.0) * (1 + r)
    return {"design": summary([x for x in rets if x[0] < research.SPLIT]),
            "confirm": summary([x for x in rets if x[0] >= research.SPLIT]),
            "latest": summary([x for x in rets if x[0] >= latest_from]),
            "all": summary(rets), "years": {y: round(v - 1, 4) for y, v in years.items()}}


def shuffle_test(m: research.Market, raw_pos: list[float | None], runs: int = 200, seed: int = 7) -> float:
    """Aronson-style check: how often does the same pattern of positions, shifted to a random point in time
    (circular shift), earn as much? Returns the share of random shifts that do at least as well (a p-value)."""
    real = summary(run_positions(m, raw_pos))
    if not real:
        return 1.0
    rng, n, beat = random.Random(seed), len(raw_pos), 0
    for _ in range(runs):
        k = rng.randrange(250, n - 250)
        shifted = raw_pos[k:] + raw_pos[:k]
        s = summary(run_positions(m, shifted))
        if s and s["sharpe"] >= real["sharpe"]:
            beat += 1
    return (beat + 1) / (runs + 1)


# ---------------------------------------------------------------- Clenow, Following the Trend (2nd ed.)
def clenow_core(m: research.Market) -> list[float]:
    """Ch.4 core model: long on a new 100-day closing high while EMA50 > EMA100, short on a new 100-day low
    while EMA50 < EMA100; exit at the opposite 50-day extreme or when the trend filter flips."""
    px = m.p.px
    e50, e100 = ema(px, 50), ema(px, 100)
    pos, d = [0.0] * len(px), 0
    for i in range(100, len(px)):
        up = e50[i] > e100[i]
        if d > 0 and (not up or px[i] < min(px[i - 50:i])):
            d = 0
        elif d < 0 and (up or px[i] > max(px[i - 50:i])):
            d = 0
        if not d:
            if up and px[i] > max(px[i - 100:i]):
                d = 1
            elif not up and px[i] < min(px[i - 100:i]):
                d = -1
        pos[i] = float(d)
    return pos


def clenow_carry(m: research.Market) -> list[float]:
    """Ch.8 carry: weekly, annualised carry between the 1st and 4th month (3 months apart). Short when
    contango is 15% a year or more, long when backwardation is 7.5% a year or more; hold one week."""
    pos, d = [0.0] * len(m.p.px), 0
    if not m.curve:
        return pos
    for i in range(len(m.p.px)):
        if i in m.curve and (i == 0 or m.p.dates[i][:10] and __import__("datetime").date.fromisoformat(m.p.dates[i]).weekday() <= (
                __import__("datetime").date.fromisoformat(m.p.dates[i - 1]).weekday() - 1)):
            c1, _, c4 = m.curve[i]
            ann = (c1 / c4 - 1) * 4 if c4 > 0 else 0
            d = 1 if ann >= 0.075 else -1 if ann <= -0.15 else 0
        pos[i] = float(d)
    return pos


def clenow_dip(m: research.Market) -> list[float]:
    """Ch.7 counter-trend: while EMA40 > EMA80, buy a close 3 ATR below the 20-day high close; exit after
    20 days or when the trend turns down. Mirror for shorts in a downtrend."""
    px, atr = m.p.px, m.atr
    e40, e80 = ema(px, 40), ema(px, 80)
    pos, d, since = [0.0] * len(px), 0, 0
    for i in range(80, len(px)):
        up = e40[i] > e80[i]
        if d:
            since += 1
            if since >= 20 or (d > 0) != up:
                d = 0
        if not d:
            if up and px[i] <= max(px[i - 20:i + 1]) - 3 * atr[i]:
                d, since = 1, 0
            elif not up and px[i] >= min(px[i - 20:i + 1]) + 3 * atr[i]:
                d, since = -1, 0
        pos[i] = float(d)
    return pos
