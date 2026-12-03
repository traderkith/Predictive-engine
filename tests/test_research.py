from backend.lab import engine, research


def _market(px):
    p = engine.Prices([f"1990-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(len(px))], px)
    return research.Market._with_atr(p)


def test_trade_pays_costs_and_exits_on_time():
    m = _market([100.0] * 30 + [110.0] * 30)
    h = research.Hypothesis("x", "T", "x", "", "", [], 10, None, {25: 1})
    t = research.simulate(m, h)[0]
    assert t["days"] == 10 and t["exit"] == "time"
    assert abs(t["ret"] - (0.10 - research.COST)) < 1e-9


def test_stop_loss_cuts_the_trade():
    px = [100.0 + (i % 2) for i in range(40)] + [90.0] * 20   # calm, then a drop
    m = _market(px)
    h = research.Hypothesis("x", "T", "x", "", "", [], 15, 2.0, {38: 1})
    t = research.simulate(m, h)[0]
    assert t["exit"] == "stop" and t["ret"] < 0


def test_false_discovery_check_needs_strong_p_values():
    assert research.benjamini_hochberg({"a": 0.001, "b": 0.04, "c": 0.5, "d": 0.9}) == {"a", "b"}
    assert research.benjamini_hochberg({"a": 0.2, "b": 0.3}) == set()


def test_futures_index_rolls_without_jumps():
    m = research.Market.load_futures()
    jumps = [abs(m.p.px[i] / m.p.px[i - 1] - 1) for i in range(1, len(m.p.px))]
    big = [m.p.dates[i + 1][:4] for i, j in enumerate(jumps) if j > 0.15]
    # only the real crash days (1991 Gulf war, April 2020 negative oil, 8 April 2026), no monthly roll artefacts
    assert set(big) <= {"1991", "2020", "2026"} and len(big) <= 9


def test_vol_scale_shrinks_in_wild_markets():
    from backend.lab import engine, playbook, research
    import math
    calm = [100 * math.exp(0.002 * (1 if k % 2 else -1)) for k in range(200)]
    wild = [100 * math.exp(0.05 * (1 if k % 2 else -1)) for k in range(200)]
    d = [f"2020-01-{k:03d}" for k in range(200)]
    sc = playbook.vol_scale(research.Market._with_atr(engine.Prices(d, calm)))
    sw = playbook.vol_scale(research.Market._with_atr(engine.Prices(d, wild)))
    assert sc[-1] == 2.0 and sw[-1] < 0.5


def test_direction_meter_reads_vote_table():
    from backend.lab import playbook
    table = {"0": {"p_up": 0.55, "days": 10, "p_up_design": 0.5, "p_up_confirm": 0.6},
             "-3": {"p_up": 0.35, "days": 10, "p_up_design": 0.4, "p_up_confirm": 0.3}}
    setups = [{"name": n, "open": {"dir": -1}} for n in "abc"]
    m = playbook.direction_meter(setups, table)
    assert m["vote"] == -3 and m["p_up"] == 0.35 and m["strong"]


def test_futures_index_reaches_today_with_tradingview_data():
    m = research.Market.load_futures()
    assert m.p.dates[-1] >= "2026-12-01" and len(m.curve) == len(m.p.px)
