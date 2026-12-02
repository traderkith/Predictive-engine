import pytest

from backend import journal


@pytest.fixture(autouse=True)
def tmp_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "FOLDER", tmp_path)
    monkeypatch.setattr(journal, "FILE", tmp_path / "trades.json")


NOW_UP = {"signals": [{"name": "Hedge fund flow", "points": "up", "why": ""}, {"name": "Big news", "points": "none", "why": ""}],
          "lean": {"tone": "up"}, "odds": {"p_up": 0.6, "rules": ["Follow the hedge fund flow"]}}


def test_open_close_and_result():
    t = journal.open_trade({"side": "short", "entry": "80", "style": "day"}, NOW_UP)
    assert t["snapshot"]["p_up"] == 0.6 and t["snapshot"]["signals"][0]["points"] == "up"
    journal.close_trade(t["id"], 76.0)
    assert journal.result_pct(journal.load()[0]) == pytest.approx(5.0)


def test_rejects_bad_input():
    with pytest.raises(ValueError):
        journal.open_trade({"side": "maybe", "entry": 80}, NOW_UP)
    with pytest.raises(ValueError):
        journal.open_trade({"side": "long", "entry": 0}, NOW_UP)


def test_signal_stats_split_agree_and_against():
    for side, exit_ in [("long", 82), ("long", 81), ("short", 82)]:
        t = journal.open_trade({"side": side, "entry": 80}, NOW_UP)
        journal.close_trade(t["id"], exit_)
    s = {x["name"]: x for x in journal.stats(journal.load())["signals"]}
    flow = s["Hedge fund flow"]
    assert flow["agree"]["n"] == 2 and flow["agree"]["wins"] == 2
    assert flow["against"]["n"] == 1 and flow["against"]["wins"] == 0
    assert "Big news" not in s   # pointed nowhere, so it can't agree or disagree


def test_delete():
    t = journal.open_trade({"side": "long", "entry": 80}, NOW_UP)
    journal.delete_trade(t["id"])
    assert journal.load() == []
