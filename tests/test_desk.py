import numpy as np

from backend import watch
from backend.lab import scoreboard


def test_walk_forward_uses_only_known_outcomes():
    # a state that perfectly predicts the next day: odds must stay at the base rate until enough cases are known
    n = 400
    state = np.array([1.0 if i % 2 else -1.0 for i in range(n)])
    px = np.cumprod(np.where(state > 0, 1.01, 0.99))
    px = np.concatenate([[1.0], px])[:n]
    up = scoreboard.outcomes(px, 1)
    base = scoreboard.base_rate(up, 1)
    p = scoreboard.walk_forward(state, up, 1, base)
    first = np.where(~np.isnan(base))[0][0]
    assert np.allclose(p[first:first + 10], base[first:first + 10])   # not enough cases yet
    assert np.nanmax(p) > 0.9 and np.nanmin(p) < 0.1                    # learnt later


def test_no_edge_for_noise():
    rng = np.random.default_rng(1)
    n = 3000
    px = np.cumprod(1 + rng.normal(0, 0.02, n))
    dates = [f"{1990 + i // 250}-01-01" for i in range(n)]
    up = scoreboard.outcomes(px, 5)
    base = scoreboard.base_rate(up, 5)
    state = np.sign(rng.normal(size=n))
    t = scoreboard.Track("noise", "x", "x", "1 week", 5, scoreboard.walk_forward(state, up, 5, base), up, base)
    assert not scoreboard.score(t, dates, "2003-01-01", "2000-01-01")["edge"]


def test_open_and_close_alerts():
    pb = {"setups": [{"id": "season", "name": "Season", "rule": "r", "open": {"dir": 1, "entry_date": "2026-02-02", "now": 80}}],
          "high_prob": [], "current": []}
    state: dict = {}
    first = watch.check_trades(pb, state)
    assert len(first) == 1 and first[0].startswith("Tested trades open right now")
    assert watch.check_trades(pb, state) == []           # same trade: silent
    pb["setups"][0]["open"] = None
    msgs = watch.check_trades(pb, state)
    assert len(msgs) == 1 and msgs[0].startswith("CLOSE")
