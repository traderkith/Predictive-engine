import time

from backend.sources import ais


def test_digitraffic_keeps_only_fresh_tankers():
    now_ms = time.time() * 1000
    loc = {"features": [
        {"mmsi": 1, "geometry": {"coordinates": [28.7, 60.3]}, "properties": {"sog": 11.2, "cog": 250, "timestampExternal": now_ms}},
        {"mmsi": 2, "geometry": {"coordinates": [25.0, 60.0]}, "properties": {"sog": 9, "cog": 90, "timestampExternal": now_ms}},
        {"mmsi": 3, "geometry": {"coordinates": [26.0, 60.0]}, "properties": {"sog": 9, "cog": 90, "timestampExternal": now_ms - 3 * 3600e3}},
    ]}
    vessels = [{"mmsi": 1, "name": "BALTIC TANKER", "shipType": 80, "destination": "PRIMORSK"},
               {"mmsi": 2, "name": "FERRY", "shipType": 60},
               {"mmsi": 3, "name": "OLD TANKER", "shipType": 84}]
    ships, types = ais.parse_digitraffic(loc, vessels)
    assert list(ships) == [1]
    assert ships[1]["lat"] == 60.3 and ships[1]["lon"] == 28.7
    assert types[1]["destination"] == "PRIMORSK"
