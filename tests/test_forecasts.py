import json
import random

from backend.lab import forecasts as F


def test_walk_forward_uses_only_known_results():
    """A call's chance may only use outcomes that were known on the day of the call."""
    random.seed(1)
    px = [100.0]
    for _ in range(400):
        px.append(px[-1] * (1 + random.gauss(0, 0.01)))
    n = len(px)
    states = {"a": [i % 2 for i in range(n)]}
    stamps = [f"2000-01-01T{i:05d}" for i in range(n)]
    calls, _ = F.walk_forward(px, states, h=5, every=5, warmup=100, stamps=stamps)
    first = calls[0]
    i = stamps.index(first["t"])
    known = [(states["a"][j], int(px[j + 5] > px[j])) for j in range(i - 5 + 1)]
    ups = sum(u for s, u in known if s == states["a"][i])
    cnt = sum(1 for s, _ in known if s == states["a"][i])
    base = (sum(u for _, u in known) + F.SHRINK * 0.5) / (len(known) + F.SHRINK)
    assert abs(first["p"]["a"] - (ups + F.SHRINK * base) / (cnt + F.SHRINK)) < 1e-12
    assert abs(first["base"] - base) < 1e-12
    # changing the future must not change past calls
    px2 = px[:i + 1] + [p * 3 for p in px[i + 1:]]
    calls2, _ = F.walk_forward(px2, states, h=5, every=5, warmup=100, stamps=stamps)
    assert calls2[0]["p"] == first["p"]


def test_perfect_desk_beats_guessing_and_noise_does_not():
    random.seed(2)
    px = [100.0]
    for _ in range(3000):
        px.append(px[-1] * (1 + random.gauss(0, 0.01)))
    n = len(px)
    seer = [(1 if px[i + 5] > px[i] else -1) if i + 5 < n else None for i in range(n)]
    noise = [random.choice((-1, 1)) for _ in range(n)]
    stamps = [f"{2000 + i // 250}-01-01" for i in range(n)]
    calls, _ = F.walk_forward(px, {"seer": seer, "noise": noise}, 5, 5, 500, stamps)
    assert F.score(calls, "seer", 5, 5, "2006")["verdict"] == "beats"
    assert F.score(calls, "noise", 5, 5, "2006")["verdict"] in ("none", "slight", "worse")


def test_history_scorecard_covers_every_horizon():
    h = F.build_history()
    assert set(h["markets"]) == {"brent", "wti"}
    assert {"week", "month", "quarter"} <= set(h["markets"]["brent"]["horizons"])
    assert "intraday" in h["markets"]["wti"]["horizons"]
    week = h["markets"]["brent"]["horizons"]["week"]
    assert week["calls"] > 1000 and {r["desk"] for r in week["desks"]} >= {"vote", "curve", "team"}


def test_daily_call_is_scored_when_due(tmp_path, monkeypatch):
    from backend.core import store
    from backend.lab import research as R
    monkeypatch.setattr(F, "LOG_FILE", tmp_path / "forecasts.json")
    store.put("prices", {})
    store.put("curve", {})
    m = R.Market.load()
    d = m.p.dates[-30]
    up = int(m.p.px[-25] > m.p.px[-30])
    F.LOG_FILE.write_text(json.dumps([{"id": "brent:week:old", "market": "brent", "horizon": "week", "made": 0, "date": d,
                                       "bars": 5, "p": {"team": 0.6}, "base": 0.5}]))
    hist = {"tables": {}}
    out = F.live_calls(hist)
    row = json.loads(F.LOG_FILE.read_text())[0]
    assert row["y"] == up and row["end_date"] == m.p.dates[-25]
    assert out["log"]["scored"] == 1
