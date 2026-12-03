from backend.sources import calendar as c


def test_forecast_attaches_to_eia_event(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "FORECAST_LOG", tmp_path / "f.csv")
    rows = [{"title": "Crude Oil Inventories", "country": "USD", "date": "2026-12-09T10:30:00-05:00",
             "forecast": "-1.5M", "previous": "2.1M"},
            {"title": "CPI m/m", "country": "USD", "date": "2026-12-09T08:30:00-05:00", "forecast": "0.2%"}]
    ev = [{"date": "2026-12-09", "title": "EIA weekly petroleum status report", "note": "x"}]
    c.add_forecasts(ev, c.parse_ff(rows))
    assert ev[0]["forecast"] == "-1.5M" and "-1.5M" in ev[0]["note"]
    c.add_forecasts(ev, c.parse_ff(rows))   # no duplicate log rows
    assert (tmp_path / "f.csv").read_text().count("2026-12-09") == 1
