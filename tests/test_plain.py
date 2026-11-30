"""Tests for the plain-language layer: EIA verdicts, holiday shifts, the
API preview, news explanations and the trade lean on the Now page."""
import datetime as dt
from pathlib import Path

from backend.explain import LESSONS, NEWS, explain_event, explain_news
from backend.sources.calendar import parse_eia_schedule, recurring
from backend.sources.eia import parse_api_headline, verdict
from backend.sources.news import looks_back
from backend.summary import lean

FX = Path(__file__).parent / "fixtures"


def test_eia_holiday_schedule():
    shifts = parse_eia_schedule((FX / "eia_schedule.html").read_text())
    # Martin Luther King week 2026: the report moves to Thursday January 22
    assert shifts["2026-01-21"][0] == "2026-01-22"
    ev = recurring(dt.date(2026, 1, 19), days=4, eia_shifts=shifts)
    eia = [e for e in ev if e["title"].startswith("EIA weekly")]
    api = [e for e in ev if e["title"].startswith("API weekly")]
    assert eia[0]["date"] == "2026-01-22" and "holiday" in eia[0]["title"]
    assert api[0]["date"] == "2026-01-21"


def test_normal_week_has_api_the_day_before():
    ev = recurring(dt.date(2026, 12, 7), days=3)
    api = next(e for e in ev if e["title"].startswith("API weekly"))
    eia = next(e for e in ev if e["title"].startswith("EIA weekly"))
    assert api["date"] == "2026-12-08" and eia["date"] == "2026-12-09"
    assert "slippage" in eia["note"]


def test_stock_verdict_uses_seasonal_normal():
    v = verdict("crude", -6000, -2000, "thousand barrels")
    assert v["word"] == "draw" and v["bias"] == "bullish" and v["vs_normal_m"] == -4.0
    v = verdict("crude", 1100, 1400, "thousand barrels")
    assert v["bias"] == "neutral"  # a build, but about normal for the season
    assert verdict("crude", None, None, "thousand barrels") == {}


def test_api_headline_parser():
    assert parse_api_headline("API reports crude draw of 4.5 million barrels")["api_change_m"] == -4.5
    assert parse_api_headline("Crude stocks rise 2.1 million barrels, API says")["api_change_m"] == 2.1
    assert parse_api_headline("API chief speaks on policy")["api_change_m"] is None


def test_news_explanations_are_plain_and_link_books():
    for cat in NEWS:
        x = explain_news("Something happened", cat, "bullish", "red")
        assert x["plain"] and x["watch"]
        assert all(l["id"] in LESSONS for l in x["lessons"])
    x = explain_news("Iran threatens Strait of Hormuz", "Tension", "bullish", "orange")
    assert "fifth of the world's oil" in x["plain"]
    assert "km" in explain_event("Military force", "Burgan", 21, "red")


def test_old_year_headlines_are_not_news():
    assert looks_back("China refinery output in 2024 hit record", 2026)
    assert not looks_back("Oil at highest since 2022", 2026)
    assert not looks_back("OPEC+ skips 2027 quotas", 2026)
    assert not looks_back("Iran attacks tanker", 2026)


def test_lean_needs_two_more_signals_one_way():
    s = lambda p: {"name": "x", "points": p, "why": ""}  # noqa: E731
    assert lean([s("up"), s("up"), s("up"), s("none")])["tone"] == "up"
    assert lean([s("up"), s("down"), s("up")])["tone"] == "none"
    assert lean([s("down"), s("down")])["tone"] == "down"
    assert lean([])["word"] == "Mixed"
