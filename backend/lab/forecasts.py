"""Forecast log and scorecard: how often is each desk right?

Every desk writes down, for each horizon, the chance that oil will be HIGHER at the end of it:
  - Intraday: the next 4 trading hours (WTI hourly history, 2023 to today)
  - Short term: the next week, and the next 4 weeks
  - Long term: the next 3 months
A call is scored once its horizon has passed, with the Brier score (Tetlock, Superforecasting):
the squared gap between the stated chance and what happened (1 = up, 0 = not up). Lower is better.
The yardstick is "oil's normal odds": how often oil rose over that horizon in all the years before.
A desk only has skill if its calls beat that yardstick.

Honesty rules (no look-ahead):
  - A desk's chance for a reading (e.g. "breakout is long") is how often oil rose after that same
    reading in the PAST only, counting only past calls whose result was already known that day.
    Small samples are pulled towards the normal odds (20 imaginary average cases).
  - History is scored as weekly calls (every 4 hours intraday), the same way the live log works.
  - The live log (journal/forecasts.json, only on this Mac) records new calls from now on and
    scores them when they come due, so the track record keeps growing by itself.
"""
from __future__ import annotations

import bisect
import datetime as dt
import json
import math
import statistics
import time

from ..core import ROOT, log, store
from . import history, research

SHRINK = 20
WARMUP_DAYS = 750      # about 3 years of daily history before the first scored call
WARMUP_HOURS = 1500    # about 3 months of hourly history
LOG_FILE = ROOT / "journal" / "forecasts.json"

HORIZONS = [
    {"id": "intraday", "name": "Next 4 hours", "group": "Intraday", "bars": 4, "every": 4},
    {"id": "week", "name": "Next week", "group": "Short term", "bars": 5, "every": 5},
    {"id": "month", "name": "Next 4 weeks", "group": "Short term", "bars": 20, "every": 5},
    {"id": "quarter", "name": "Next 3 months", "group": "Long term", "bars": 63, "every": 5},
]
DAILY = [h for h in HORIZONS if h["id"] != "intraday"]

DESKS = {
    "vote": ("Playbook vote", "How many of the 3 Playbook setups lean up or down today (the direction meter)."),
    "breakout": ("Breakout desk", "Is the 55-day breakout trade long, short or flat?"),
    "season": ("Season desk", "Spring buy (Feb-Apr), autumn sell (Sep-Nov), otherwise flat."),
    "curve": ("Curve desk", "Is the futures curve in backwardation (tight market) or contango (oversupplied)?"),
    "trend": ("Trend desk", "Is oil up or down over the last 1, 3 and 12 months combined?"),
    "funds": ("Hedge fund desk", "Did hedge funds add to or cut their bet on oil over the last 4 weekly reports?"),
    "team": ("Whole team", "The average of all desks' chances."),
}
INTRADAY_DESKS = {
    "push": ("Last 4 hours", "Did oil rise or fall over the last 4 hours?"),
    "day": ("Last 24 hours", "Is oil up or down on the last 24 hours?"),
    "hour": ("Time of day", "Some hours of the trading day tend to rise more than others."),
    "vote": ("Playbook vote", "The daily Playbook vote, used for the next few hours."),
    "team": ("Whole team", "The average of all intraday desks' chances."),
}


# ---------------------------------------------------------------- desk readings
def _held(m: research.Market, h: research.Hypothesis) -> list[int | None]:
    """Direction of the setup's trade held after each close (the trade runs from its entry close up to its
    exit close), with the same entry, stop and holding rules as the backtest. Open trades count too."""
    px, n = m.p.px, len(m.p.px)
    out: list[int | None] = [0] * n
    free_at = -1
    for i in sorted(h.signals):
        e = i + h.entry_delay
        if e <= free_at or e >= n:
            continue
        d = h.signals[i]
        stop = h.stop_atr * m.atr[e] if h.stop_atr and m.atr[e] else None
        x = e + h.hold
        for j in range(e + 1, min(e + h.hold, n - 1) + 1):
            if stop and d * (px[j] - px[e]) <= -stop:
                x = j
                break
        for j in range(e, min(x, n)):
            out[j] = d
        free_at = x
    first = min(h.signals) if h.signals else n
    return [None if j < first else v for j, v in enumerate(out)]


def _state(sig: dict[int, int], n: int) -> list[int | None]:
    return [sig.get(i) for i in range(n)]


def desk_states(m: research.Market) -> dict[str, list[int | None]]:
    hy = {h.id: h for h in research.build(m)}
    n = len(m.p.px)
    held = {k: _held(m, hy[k]) for k in ("donchian55", "season", "carry_trend") if k in hy}
    vote = [None if any(held[k][i] is None for k in held) else sum(held[k][i] for k in held) for i in range(n)]
    out = {"vote": vote, "breakout": held["donchian55"], "season": held["season"], "trend": _state(hy["tsmom"].signals, n)}
    if "carry" in hy:
        out["curve"] = _state(hy["carry"].signals, n)
    if "cot_flow" in hy:
        out["funds"] = _state(hy["cot_flow"].signals, n)
    return out


def with_brent_curve(m: research.Market) -> research.Market:
    """Brent spot with the ICE Brent curve (1st vs 2nd month, your TradingView exports) attached, so the
    curve desk can speak about Brent too."""
    b1, b2 = dict(history.load("brn1")), dict(history.load("brn2"))
    m.curve = {i: (b1[d], b2[d], b2[d]) for i, d in enumerate(m.p.dates) if d in b1 and d in b2}
    return m


# ---------------------------------------------------------------- walk-forward chances
class Calib:
    """Counts of 'oil rose after this reading' using only results already known."""

    def __init__(self) -> None:
        self.base = [0, 0]
        self.by: dict = {}

    def add(self, state, up: int) -> None:
        self.base[0] += up
        self.base[1] += 1
        if state is not None:
            c = self.by.setdefault(state, [0, 0])
            c[0] += up
            c[1] += 1

    def base_p(self) -> float:
        return (self.base[0] + SHRINK * 0.5) / (self.base[1] + SHRINK)

    def p(self, state) -> float:
        b = self.base_p()
        if state is None:
            return b
        c = self.by.get(state, [0, 0])
        return (c[0] + SHRINK * b) / (c[1] + SHRINK)

    def table(self) -> dict:
        return {"base": self.base, "by": {str(k): v for k, v in self.by.items()}}

    @classmethod
    def from_table(cls, t: dict) -> "Calib":
        c = cls()
        c.base = list(t["base"])
        c.by = {_key(k): list(v) for k, v in t["by"].items()}
        return c


def _key(k: str):
    try:
        return int(k)
    except ValueError:
        return k


def walk_forward(px: list[float], states: dict[str, list], h: int, every: int, warmup: int,
                 stamps: list[str]) -> tuple[list[dict], dict[str, Calib]]:
    """Replay history bar by bar. At every `every`-th bar after the warm-up, each desk states its chance
    that the price is higher `h` bars later, from what was known that day. Returns the scored calls and the
    final counts (used for today's live calls)."""
    n = len(px)
    cal = {k: Calib() for k in states}
    base = Calib()
    calls = []
    for i in range(n):
        j = i - h
        if j >= 0:
            up = int(px[i] > px[j])
            base.add(None, up)
            for k, s in states.items():
                cal[k].add(s[j], up)
        if i < warmup or (i - warmup) % every or i + h >= n:
            continue
        ps = {k: cal[k].p(states[k][i]) for k in states}
        ps["team"] = statistics.fmean(ps.values())
        calls.append({"t": stamps[i], "y": int(px[i + h] > px[i]), "r": (px[i + h] - px[i]) / px[i], "base": base.base_p(), "p": ps})
    cal["_base"] = base
    return calls, cal


# ---------------------------------------------------------------- scoring
def score(calls: list[dict], desk: str, h: int, every: int, split: str | None = None) -> dict | None:
    rows = [(c["p"].get(desk), c["base"], c["y"], c["t"]) for c in calls if c["p"].get(desk) is not None]
    if len(rows) < 30:
        return None
    bs = [(p - y) ** 2 for p, _, y, _ in rows]
    bb = [(b - y) ** 2 for _, b, y, _ in rows]
    gain = [b - s for s, b in zip(bs, bb)]
    n_eff = len(rows) * min(1.0, every / h)
    sd = statistics.pstdev(gain)
    t = statistics.fmean(gain) / (sd / math.sqrt(n_eff)) if sd else 0.0
    B, Bb = statistics.fmean(bs), statistics.fmean(bb)
    view = [(p, y) for p, _, y, _ in rows if abs(p - 0.5) > 0.005]
    conf = [(p, y) for p, _, y, _ in rows if abs(p - 0.5) >= 0.08]
    hit = lambda xs: sum((p > 0.5) == bool(y) for p, y in xs) / len(xs) if xs else None
    out = {"n": len(rows), "brier": round(B, 4), "brier_base": round(Bb, 4),
           "skill": round(1 - B / Bb, 4) if Bb else 0.0, "t": round(t, 2),
           "right": hit(view), "calls_with_view": len(view),
           "base_right": sum((b > 0.5) == bool(y) for _, b, y, _ in rows) / len(rows),
           "up_share": sum(y for *_, y, _ in rows) / len(rows),
           "confident": len(conf), "confident_right": hit(conf),
           "from": rows[0][3][:10], "to": rows[-1][3][:10]}
    if split:
        a = [c for c in calls if c["t"] < split]
        b = [c for c in calls if c["t"] >= split]
        out["early"] = _skill(a, desk)
        out["late"] = _skill(b, desk)
        out["split"] = split[:10]
    # Trading the lean: go with the desk whenever its chance is above (buy) or below (sell) the normal odds.
    lean = [(1 if c["p"][desk] > c["base"] + 0.005 else -1 if c["p"][desk] < c["base"] - 0.005 else 0) * c["r"]
            for c in calls if c["p"].get(desk) is not None and "r" in c]
    if lean:
        sd = statistics.pstdev(lean)
        out["lean_avg"] = round(statistics.fmean(lean), 5)
        out["lean_t"] = round(statistics.fmean(lean) / (sd / math.sqrt(n_eff)), 2) if sd else 0.0
    out["verdict"] = verdict(out)
    return out


def _skill(calls: list[dict], desk: str) -> float | None:
    rows = [(c["p"][desk], c["base"], c["y"]) for c in calls if c["p"].get(desk) is not None]
    if len(rows) < 20:
        return None
    B = statistics.fmean((p - y) ** 2 for p, _, y in rows)
    Bb = statistics.fmean((b - y) ** 2 for _, b, y in rows)
    return round(1 - B / Bb, 4) if Bb else 0.0


def verdict(s: dict) -> str:
    both = all((s.get(k) or 0) > 0 for k in ("early", "late")) if "early" in s else True
    if s["skill"] > 0 and s["t"] >= 2 and both:
        return "beats"
    if s["skill"] > 0 and s["t"] >= 1:
        return "slight"
    if s["t"] <= -1:
        return "worse"
    return "none"


def calibration(calls: list[dict], desk: str = "team") -> list[dict]:
    """When the desk said X% up, how often did oil really rise?"""
    bins = [(0, 0.45, "under 45%"), (0.45, 0.5, "45-50%"), (0.5, 0.55, "50-55%"), (0.55, 0.6, "55-60%"), (0.6, 1.01, "60% or more")]
    out = []
    for lo, hi, lab in bins:
        ys = [c["y"] for c in calls if lo <= c["p"][desk] < hi]
        if ys:
            ps = [c["p"][desk] for c in calls if lo <= c["p"][desk] < hi]
            out.append({"said": lab, "avg_said": round(statistics.fmean(ps), 3), "rose": round(sum(ys) / len(ys), 3), "n": len(ys)})
    return out


# ---------------------------------------------------------------- history (the backfilled track record)
def hourly_market() -> tuple[list[str], list[float]]:
    rows = history.load("cl1_hourly")
    return [r[0] for r in rows], [r[1] for r in rows]


def intraday_states(stamps: list[str], px: list[float], daily_dates: list[str], daily_vote: list) -> dict[str, list]:
    n = len(px)
    push = [None] * n
    day = [None] * n
    for i in range(n):
        if i >= 4:
            push[i] = 1 if px[i] > px[i - 4] else -1 if px[i] < px[i - 4] else 0
        if i >= 23:
            day[i] = 1 if px[i] > px[i - 23] else -1 if px[i] < px[i - 23] else 0
    hour = [int(s[11:13]) for s in stamps]
    vote = []
    for s in stamps:
        k = bisect.bisect_left(daily_dates, s[:10]) - 1   # last daily close strictly before this day
        vote.append(daily_vote[k] if k >= 0 else None)
    return {"push": push, "day": day, "hour": hour, "vote": vote}


def build_history() -> dict:
    """Score every desk on history. Returns scorecards, the final counts for live calls and the calibration table."""
    t0 = time.time()
    fut = research.Market.load_futures()
    brent = with_brent_curve(research.Market.load())
    out: dict = {"markets": {}, "tables": {}}
    for key, m, label in (("brent", brent, "Brent (spot, curve from ICE Brent 1st and 2nd month)"),
                          ("wti", fut, "WTI (rolled futures)")):
        st = desk_states(m)
        start = m.p.at_or_after("1988-01-01") or 0
        px, dates = m.p.px[start:], m.p.dates[start:]
        st = {k: v[start:] for k, v in st.items()}
        mk = {"label": label, "from": dates[0], "to": dates[-1], "horizons": {}}
        for hz in DAILY:
            calls, cal = walk_forward(px, st, hz["bars"], hz["every"], WARMUP_DAYS, dates)
            mk["horizons"][hz["id"]] = _card(calls, list(st) + ["team"], hz, research.SPLIT)
            out["tables"][f"{key}:{hz['id']}"] = {k: c.table() for k, c in cal.items()}
        out["markets"][key] = mk
        if key == "wti":
            wti_vote = (dates, st["vote"])
    stamps, hpx = hourly_market()
    if len(hpx) > WARMUP_HOURS + 500:
        ist = intraday_states(stamps, hpx, *wti_vote)
        hz = HORIZONS[0]
        calls, cal = walk_forward(hpx, ist, hz["bars"], 1, WARMUP_HOURS, stamps)
        calls = [c for c in calls if int(c["t"][11:13]) % 4 == 0]     # one call every 4 hours, on the clock
        mid = calls[len(calls) // 2]["t"] if calls else None
        out["markets"]["wti"]["horizons"]["intraday"] = _card(calls, list(ist) + ["team"], {**hz, "every": 4}, mid)
        out["markets"]["wti"]["intraday_from"] = stamps[0][:10]
        out["tables"]["intraday"] = {k: c.table() for k, c in cal.items()}
    out["built_in_s"] = round(time.time() - t0, 1)
    return out


def _card(calls: list[dict], desks: list[str], hz: dict, split: str | None) -> dict:
    names = INTRADAY_DESKS if hz["id"] == "intraday" else DESKS
    rows = []
    for d in desks:
        s = score(calls, d, hz["bars"], hz["every"], split)
        if s:
            rows.append({"desk": d, "name": names[d][0], "what": names[d][1], **s})
    rows.sort(key=lambda r: -r["skill"])
    up = sum(c["y"] for c in calls) / len(calls) if calls else None
    return {"calls": len(calls), "up_share": up, "desks": rows, "calibration": calibration(calls) if calls else [],
            "best": next((r for r in rows if r["verdict"] == "beats"), None)}


# ---------------------------------------------------------------- live calls
def _extend(m: research.Market, key: str) -> research.Market:
    """History extended to today with the live daily closes (scaled to the history's level), keeping the
    curve and adding today's curve shape from the live futures curve."""
    dates, px = list(m.p.dates), list(m.p.px)
    q = ((store.get("prices").data or {}).get(key) or {})
    daily = {dt.datetime.fromtimestamp(t, dt.timezone.utc).replace(tzinfo=None).date().isoformat(): c for t, c in (q.get("daily") or [])}
    if q.get("price") and q.get("time"):
        daily[dt.datetime.fromtimestamp(q["time"], dt.timezone.utc).replace(tzinfo=None).date().isoformat()] = float(q["price"])
    anchor = daily.get(dates[-1])
    if anchor:
        ratio = px[-1] / anchor
        for d in sorted(x for x in daily if x > dates[-1]):
            dates.append(d)
            px.append(daily[d] * ratio)
    out = research.Market._with_atr(research.engine.Prices(dates, px))
    out.kind = m.kind
    curve = dict(m.curve or {})
    pts = (((store.get("curve").data or {}).get(key) or {}).get("points") or [])
    far = 1 if key == "brent" else 3
    if len(pts) > far:
        shape = (1.0, 1.0, 0.0) if pts[0]["price"] > pts[far]["price"] else (0.0, 0.0, 1.0)
        for i in range(len(m.p.px), len(px)):
            curve[i] = shape
    out.curve = curve or None
    return out


def _load_log() -> list[dict]:
    try:
        return json.loads(LOG_FILE.read_text()) if LOG_FILE.exists() else []
    except Exception:  # noqa: BLE001
        return []


def _save_log(rows: list[dict]) -> None:
    LOG_FILE.parent.mkdir(exist_ok=True)
    tmp = LOG_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1))
    tmp.replace(LOG_FILE)


def _chances(tables: dict, states: dict) -> dict:
    cal = {k: Calib.from_table(v) for k, v in tables.items()}
    ps = {k: cal[k].p(s) for k, s in states.items() if k in cal}
    if ps:
        ps["team"] = statistics.fmean(ps.values())
    return {"p": {k: round(v, 4) for k, v in ps.items()}, "base": round(cal["_base"].base_p(), 4)}


def _near(series: list, ts: float) -> float | None:
    """Last price in a [time, close] series at or before ts."""
    best = None
    for t, c in series:
        if t <= ts:
            best = c
    return best


def live_calls(hist: dict, now: float | None = None) -> dict:
    """Today's chances for every market and horizon; log new calls when one is due and score old ones."""
    now = now or time.time()
    today = dt.datetime.fromtimestamp(now, dt.timezone.utc).replace(tzinfo=None)
    week = "%d-W%02d" % today.isocalendar()[:2]
    prices = store.get("prices").data or {}
    markets = {"brent": with_brent_curve(research.Market.load()), "wti": research.Market.load_futures()}
    rows = _load_log()
    have = {r["id"] for r in rows}
    current: dict = {}
    for key, base_m in markets.items():
        m = _extend(base_m, key)
        st = {k: v[-1] for k, v in desk_states(m).items()}
        current[key] = {"as_of": m.p.dates[-1], "readings": st, "horizons": {}}
        for hz in DAILY:
            tb = hist["tables"].get(f"{key}:{hz['id']}")
            if not tb:
                continue
            ch = _chances(tb, st)
            current[key]["horizons"][hz["id"]] = ch
            cid = f"{key}:{hz['id']}:{week}"
            if cid not in have:
                rows.append({"id": cid, "market": key, "horizon": hz["id"], "made": now, "date": m.p.dates[-1],
                             "bars": hz["bars"], **ch})
                have.add(cid)
        # intraday: the 4-hour call, made on the clock (00, 04, 08 ... UTC) while the market trades
        q = prices.get(key) or {}
        series = q.get("intraday") or []
        tb = hist["tables"].get("intraday")
        if tb and q.get("price") and q.get("time") and now - q["time"] < 30 * 60 and series:
            p0 = float(q["price"])
            p4, p24 = _near(series, q["time"] - 4 * 3600), _near(series, q["time"] - 24 * 3600)
            sgn = lambda a, b: None if b is None else (1 if a > b else -1 if a < b else 0)
            ist = {"push": sgn(p0, p4), "day": sgn(p0, p24), "hour": today.hour - today.hour % 4, "vote": st.get("vote")}
            ch = _chances(tb, ist)
            current[key]["horizons"]["intraday"] = ch
            current[key]["intraday_readings"] = ist
            slot = today.replace(minute=0, second=0, microsecond=0, hour=today.hour - today.hour % 4)
            cid = f"{key}:intraday:{slot.isoformat()}"
            if today.hour % 4 == 0 and cid not in have:
                rows.append({"id": cid, "market": key, "horizon": "intraday", "made": now, "price": p0,
                             "target": slot.replace(tzinfo=dt.timezone.utc).timestamp() + 4 * 3600, **ch})
                have.add(cid)
        # score calls that came due
        for r in rows:
            if r["market"] != key or "y" in r:
                continue
            if r["horizon"] == "intraday":
                if q.get("time") and q["time"] >= r["target"] and series:
                    after = [c for t, c in series if t >= r["target"]]
                    if after:
                        r["end_price"], r["y"], r["scored"] = after[0], int(after[0] > r["price"]), now
            else:
                i = m.p.at_or_after(r["date"])
                if i is not None and m.p.dates[i] == r["date"] and i + r["bars"] < len(m.p.px):
                    r["y"], r["scored"] = int(m.p.px[i + r["bars"]] > m.p.px[i]), now
                    r["end_date"] = m.p.dates[i + r["bars"]]
    _save_log(rows)
    return {"current": current, "log": live_record(rows)}


def live_record(rows: list[dict]) -> dict:
    out = {"logged": len(rows), "scored": sum(1 for r in rows if "y" in r), "since": None, "cards": {}}
    if rows:
        out["since"] = dt.datetime.fromtimestamp(min(r["made"] for r in rows), dt.timezone.utc).date().isoformat()
    for hz in HORIZONS:
        for key in ("brent", "wti"):
            done = [{"t": dt.datetime.fromtimestamp(r["made"], dt.timezone.utc).replace(tzinfo=None).isoformat(), "y": r["y"], "base": r["base"], "p": r["p"]}
                    for r in rows if r["horizon"] == hz["id"] and r["market"] == key and "y" in r]
            if not done:
                continue
            desks = sorted({d for c in done for d in c["p"]})
            names = INTRADAY_DESKS if hz["id"] == "intraday" else DESKS
            card = []
            for d in desks:
                xs = [c for c in done if d in c["p"]]
                gain = [(c["base"] - c["y"]) ** 2 - (c["p"][d] - c["y"]) ** 2 for c in xs]
                right = [c for c in xs if abs(c["p"][d] - 0.5) > 0.005]
                card.append({"desk": d, "name": names.get(d, (d,))[0], "n": len(xs),
                             "right": sum((c["p"][d] > 0.5) == bool(c["y"]) for c in right) / len(right) if right else None,
                             "beat_base": sum(g > 0 for g in gain), "avg_gain": statistics.fmean(gain)})
            out["cards"][f"{key}:{hz['id']}"] = card
    out["recent"] = [{k: r.get(k) for k in ("market", "horizon", "made", "date", "y", "end_date", "price", "end_price")}
                     | {"team": r["p"].get("team"), "base": r["base"]} for r in sorted(rows, key=lambda r: -r["made"])[:30]]
    return out


# ---------------------------------------------------------------- entry point
_hist: dict | None = None
_hist_at = 0.0


def refresh(force: bool = False) -> dict:
    global _hist, _hist_at
    if force or _hist is None or time.time() - _hist_at > 20 * 3600:
        _hist = build_history()
        _hist_at = time.time()
        log.info("forecast history scored in %ss", _hist["built_in_s"])
    live = live_calls(_hist)
    return {"history": _hist["markets"], "horizons": HORIZONS, "desks": DESKS, "intraday_desks": INTRADAY_DESKS,
            "live": live, "checked": time.time(), "split": research.SPLIT}
