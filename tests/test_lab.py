from backend.lab import engine, history


def _prices(vals):
    return engine.Prices([f"2000-01-{i + 1:02d}" for i in range(len(vals))], vals)


def test_thin_drops_overlapping_trades():
    assert engine.thin([(0, 1), (3, 1), (5, -1), (11, 1)], 5) == [(0, 1), (5, -1), (11, 1)]


def test_score_counts_hits_against_chance():
    p = _prices([10, 11, 12, 11, 10, 11, 12, 13, 14, 15, 16])
    rule = engine.Rule("t", "t", "", "", [], 2, "state", "2000-01-06", obs=[(0, 1), (2, -1), (4, 1)])
    s = engine.score(p, rule)
    assert s["n"] == 3 and s["hits"] == 3
    assert 0 <= s["chance"] <= 1


def test_score_until_ignores_trades_not_finished():
    p = _prices(list(range(10, 40)))
    rule = engine.Rule("t", "t", "", "", [], 5, "state", "2000-01-10", obs=[(0, 1), (5, 1), (10, 1), (15, 1), (20, 1)])
    assert engine.score(p, rule, until=15)["n"] == 3   # trades starting at 0, 5, 10 end by day 15


def test_odds_shrink_small_samples_to_chance():
    s = {"hit": 1.0, "n": 2, "up_share": 0.5}
    assert 0.5 < engine.odds(s, 1) < 0.6


def test_seasonal_norm_uses_same_week_in_past_years():
    rows = []
    import datetime as dt
    d = dt.date(2000, 1, 7)
    for k in range(400):
        rows.append(((d + dt.timedelta(weeks=k)).isoformat(), 300000.0 + k))
    lvl, _ = engine.seasonal_norm(rows, 380)
    assert 300000 + 380 - 5 * 53 < lvl < 300000 + 380


def test_full_run_on_saved_history():
    r = engine.run()
    ids = {x["id"] for x in r["rules"]}
    assert {"trend200", "curve", "stocks_level", "cot_crowded", "ev_war", "ev_opec_cut",
            "crack", "season", "breakout", "producers", "flow_trend"} <= ids
    assert all(x["score"] for x in r["rules"])
    assert r["walk_forward"]["calls"] > 50
    assert history.as_of("brent") >= "2026-01-01"
