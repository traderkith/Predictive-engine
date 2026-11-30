"""Geometry helpers and the oil asset list used for proximity checks."""
from __future__ import annotations

import math
from functools import lru_cache

from .core import load_json


def haversine_km(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@lru_cache(maxsize=1)
def assets() -> dict:
    return load_json("assets.json")


@lru_cache(maxsize=1)
def asset_points() -> list[tuple[str, str, float, float]]:
    """(name, kind, lon, lat) for every point asset plus pipeline vertices."""
    a = assets()
    pts: list[tuple[str, str, float, float]] = []
    for s in a["straits"]:
        pts.append((s["name"], "strait", *s["coord"]))
    for f in a["fields"]:
        pts.append((f["name"], "field", *f["coord"]))
    for t in a["terminals"]:
        pts.append((t["name"], "terminal", *t["coord"]))
    for p in a["pipelines"]:
        for lon, lat in p["path"]:
            pts.append((p["name"] + " pipeline", "pipeline", lon, lat))
    return pts


def nearest_asset(lon: float, lat: float) -> tuple[str, str, float]:
    best = ("", "", float("inf"))
    for name, kind, alon, alat in asset_points():
        # cheap reject before the trig
        if abs(alat - lat) > 12:
            continue
        d = haversine_km(lon, lat, alon, alat)
        if d < best[2]:
            best = (name, kind, d)
    return best


def in_box(lon: float, lat: float, box: list[list[float]]) -> bool:
    (w, s), (e, n) = box
    return w <= lon <= e and s <= lat <= n
