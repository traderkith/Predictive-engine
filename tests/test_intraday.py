import datetime as dt

from backend.lab import intraday as I

NY = I.NY


def _ts(d, h, m=0):
    return int(dt.datetime(d.year, d.month, d.day, h, m, tzinfo=NY).timestamp())


def _prices(today, ranges, bars):
    daily = []
    for k, r in enumerate(ranges):
        d = today - dt.timedelta(days=len(ranges) - k)
        daily.append([_ts(d, 0), 80 + r / 2, 80 - r / 2])
    daily.append([_ts(today, 0), 81, 79])  # today's unfinished bar is ignored
    return {"wti": {"daily_hl": daily, "bars15": bars}}


TODAY = dt.date(2026, 12, 2)  # a Wednesday
NARROW = [2.0, 2.5, 1.8, 2.2, 3.0, 2.1, 1.2]


def test_not_a_setup_day():
    st = I.status(_prices(TODAY, [2.0, 2.5, 1.0, 2.2, 3.0, 2.1, 1.2], []), dt.datetime(2026, 12, 2, 11, tzinfo=NY))
    assert st["state"] == "no_setup"


def test_waiting_before_ten():
    st = I.status(_prices(TODAY, NARROW, []), dt.datetime(2026, 12, 2, 9, 30, tzinfo=NY))
    assert st["state"] == "waiting"


def test_orders_then_breakout():
    first = [[_ts(TODAY, 9, m), 80, 80.5, 79.6, 80.1] for m in (0, 15, 30, 45)]
    st = I.status(_prices(TODAY, NARROW, first), dt.datetime(2026, 12, 2, 10, 5, tzinfo=NY))
    assert st["state"] == "orders" and st["high"] == 80.5 and st["low"] == 79.6
    assert st["size"]["barrels"] > 0
    brk = first + [[_ts(TODAY, 10, 0), 80.1, 80.3, 80.0, 80.2], [_ts(TODAY, 10, 15), 80.2, 80.9, 80.1, 80.8]]
    st = I.status(_prices(TODAY, NARROW, brk), dt.datetime(2026, 12, 2, 10, 40, tzinfo=NY))
    assert st["state"] == "in_trade" and st["trade"]["dir"] == 1 and st["trade"]["stop"] == 79.6


def test_session_date_evening_belongs_to_next_day():
    assert I.session_date(dt.datetime(2026, 12, 1, 19, tzinfo=NY)) == dt.date(2026, 12, 2)
