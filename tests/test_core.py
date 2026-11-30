"""Offline tests: parsers run on saved copies of the real pages, so they
don't need the internet. Run with:  uv run pytest"""
import datetime as dt
from pathlib import Path

from backend.classify import classify, level_for_event
from backend.shock import calculate, sensitivity
from backend.sources.calendar import parse_ecb, parse_fomc, recurring
from backend.sources.cot import summarise as cot_summary
from backend.sources.eia import parse_leaf_html, summarise as eia_summary
from backend.sources.gdelt import parse_export
from backend.sources.news import _words, same_story
from backend.sources.portwatch import assess
from backend.sources.prices import curve_symbols
from backend.sources.sanctions import country_pressure, parse_ofac, programs

FX = Path(__file__).parent / "fixtures"


def test_classify_levels():
    assert classify("Houthi drone strike hits Ras Tanura refinery").level == "red"
    assert classify("US destroys Iranian sea drone laying mines in Strait of Hormuz").level == "red"
    assert classify("OPEC+ calls emergency meeting after price slump").level == "red"
    assert classify("EU adopts new sanctions on Russian oil tankers").level == "orange"
    assert classify("OPEC+ keeps output quota unchanged").level == "orange"
    assert classify("Gas prices drop in Denver").level == "green"
    assert classify("Ceasefire deal raises hopes, oil falls").bias == "bearish"
    assert classify("Pipeline explosion halts exports").bias == "bullish"


def test_event_levels_need_oil_words_for_red():
    assert level_for_event(20, "19", 50, oil_words=False) == "orange"
    assert level_for_event(20, "18", 1, oil_words=True) == "red"
    assert level_for_event(300, "19", 50, oil_words=True) == "green"


def test_news_clustering():
    a = _words("US says it destroyed Iranian sea drone before it could lay mines in Strait of Hormuz")
    b = _words("U.S. Forces Destroy IRGC Sea Drone to Disrupt Mine-Laying Attempt in Strait of Hormuz")
    c = _words("Attack Risks Rise for Tankers as Iran Vows to Block More Hormuz Routes")
    assert same_story(a, b)
    assert not same_story(a, c)


def test_eia_parser_and_summary():
    s = parse_leaf_html((FX / "eia_leaf.html").read_text(encoding="latin1"))
    assert len(s) > 200
    assert s[-1] == ("2026-11-20", 418906.0)
    summ = eia_summary(s)
    assert summ["change"] == 418906.0 - 417797.0


def test_gdelt_parser_keeps_events_near_oil():
    events = parse_export((FX / "gdelt_export.zip").read_bytes())
    assert events, "expected some violent events near oil assets"
    assert all(e["km"] <= 400 for e in events)
    assert {e["level"] for e in events} <= {"red", "orange", "green"}


def test_ofac_parser():
    acts = parse_ofac((FX / "ofac_recent.html").read_text())
    assert acts[0]["title"] == "Iran-related Designations"
    assert acts[0]["date"] == "2026-11-23"
    assert acts[0]["oil_relevant"]


def test_calendar_parsers():
    fomc = parse_fomc((FX / "fomc.html").read_text(encoding="utf-8-sig"))
    dates = {e["date"] for e in fomc}
    assert "2026-12-09" in dates and "2027-01-27" in dates
    ecb = parse_ecb((FX / "ecb.html").read_text())
    assert any(e["date"] == "2026-12-17" for e in ecb)
    rec = recurring(dt.date(2026, 11, 30), days=8)
    titles = [e["title"] for e in rec]
    assert "EIA weekly petroleum status report" in titles
    assert any(e["date"] == "2026-12-06" and "OPEC+" in e["title"] for e in rec)  # first Sunday


def test_sanctions():
    progs = programs(dt.date(2026, 11, 30))
    eu = next(p for p in progs if p["id"] == "eu-russia-economic")
    assert eu["days_left"] == 62
    assert country_pressure(progs)["RUS"] == "red"


def test_cot_summary():
    rows = [{"report_date_as_yyyy_mm_dd": f"2026-0{m}-01T00:00:00.000", "open_interest_all": "100",
             "m_money_positions_long_all": str(10 * m), "m_money_positions_short_all": "5",
             "prod_merc_positions_long": "1", "prod_merc_positions_short": "1",
             "swap_positions_long_all": "1", "swap__positions_short_all": "1"} for m in range(9, 0, -1)]
    out = cot_summary(rows)
    assert out["latest"]["managed_money_net"] == 85
    assert out["percentile_3y"] == 100


def test_strait_assessment():
    normal = [("d", 50.0)] * 90
    drop = [("d", 30.0)] * 7
    assert assess(normal + drop, None)["level"] == "red"
    assert assess(normal + [("d", 50.0)] * 7, None)["level"] == "green"
    assert assess([], 40.0)["level"] == "unknown"


def test_shock_calculator():
    assert 5 < sensitivity() < 80
    small = calculate(0.5, 10, 3.0)
    big = calculate(10, 120, 3.0, fear="high")
    assert big["move_pct"]["central"] > small["move_pct"]["central"] > 0
    assert len(big["analogues"]) == 3


def test_curve_skips_expiring_contracts():
    syms = [s for s, _ in curve_symbols("BZ", dt.date(2026, 11, 30))]
    assert syms[0] == "BZG27.NYM"  # January Brent expires on 30 Nov
