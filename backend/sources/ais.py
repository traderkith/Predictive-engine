"""Live tankers from free AIS (ship position) feeds.

1. aisstream.io (free key): tankers near every oil strait worldwide.
   aisstream.io shuts down on 31 December 2026, so this part switches
   itself off after that date.
2. Finland's Digitraffic (free, no key, government open data): every
   ship in the Gulf of Finland and the northern Baltic, which is where
   Russia's Baltic oil ports (Primorsk, Ust-Luga) ship crude and fuel.
   It keeps working without any key.

Free AIS comes from coastal receivers, so it sees ships near land well
and the open ocean poorly. For daily tanker counts through every strait,
the map also uses IMF PortWatch (see portwatch.py), which needs no key.
"""
from __future__ import annotations

import asyncio
import json
import math
import time

from ..core import env, log, store
from ..geo import assets, in_box

import datetime as dt

URL = "wss://stream.aisstream.io/v0/stream"
AISSTREAM_END = dt.date(2027, 1, 1)   # aisstream.io shuts down 31 Dec 2026
DIGITRAFFIC = "https://meri.digitraffic.fi/api/ais/v1"
DT_HEADERS = {"Digitraffic-User": "PredictiveEngine/personal", "Accept-Encoding": "gzip"}
KEEP_SECONDS = 45 * 60
TANKER_TYPES = range(80, 90)

_ships: dict[int, dict] = {}
_types: dict[int, dict] = {}


def _bearing(lon1, lat1, lon2, lat2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def handle(msg: dict) -> None:
    kind = msg.get("MessageType")
    meta = msg.get("MetaData", {})
    mmsi = meta.get("MMSI")
    if not mmsi:
        return
    if kind == "ShipStaticData":
        sd = msg["Message"]["ShipStaticData"]
        _types[mmsi] = {"type": sd.get("Type"), "destination": (sd.get("Destination") or "").strip(),
                        "name": (sd.get("Name") or meta.get("ShipName") or "").strip(),
                        "length": (sd.get("Dimension") or {}).get("A", 0) + (sd.get("Dimension") or {}).get("B", 0)}
    elif kind == "PositionReport":
        pr = msg["Message"]["PositionReport"]
        _ships[mmsi] = {"mmsi": mmsi, "name": (meta.get("ShipName") or "").strip(),
                        "lat": meta.get("latitude"), "lon": meta.get("longitude"),
                        "sog": pr.get("Sog"), "cog": pr.get("Cog"), "t": time.time()}


def snapshot() -> dict:
    now = time.time()
    for k in [k for k, v in _ships.items() if now - v["t"] > KEEP_SECONDS]:
        _ships.pop(k, None)
    ships = []
    for mmsi, s in _ships.items():
        info = _types.get(mmsi, {})
        t = info.get("type")
        if t is not None and t not in TANKER_TYPES:
            continue
        ships.append({**s, **{k: v for k, v in info.items() if v}, "tanker": t in TANKER_TYPES if t is not None else None})
    per_strait = []
    for st in assets()["straits"]:
        inside = [s for s in ships if s["lat"] is not None and in_box(s["lon"], s["lat"], st["ais_box"])]
        cx, cy = st["coord"]
        inbound = 0
        for s in inside:
            if s.get("cog") is None or (s.get("sog") or 0) < 1:
                continue
            to_center = _bearing(s["lon"], s["lat"], cx, cy)
            if abs((s["cog"] - to_center + 180) % 360 - 180) < 60:
                inbound += 1
        per_strait.append({"id": st["id"], "name": st["name"], "tankers_now": sum(1 for s in inside if s.get("tanker")),
                           "unknown_type": sum(1 for s in inside if s.get("tanker") is None), "inbound": inbound})
    return {"ships": ships, "straits": per_strait, "count": len(ships)}


def _source_label() -> str:
    parts = []
    if _aisstream_on():
        parts.append("aisstream.io (straits, until 31 Dec 2026)")
    parts.append("Digitraffic Finland (Baltic, free)")
    return " + ".join(parts)


def _aisstream_on() -> bool:
    return bool(env("AISSTREAM_API_KEY")) and dt.date.today() < AISSTREAM_END


def _publish() -> None:
    note = "" if _aisstream_on() else (
        "aisstream.io has shut down, so live tankers now cover the Baltic only. Daily tanker counts for every strait come from IMF PortWatch."
        if dt.date.today() >= AISSTREAM_END else
        "Live tankers cover the Baltic only. Add your aisstream.io key (works until 31 Dec 2026) to see the other straits.")
    store.put("ships", snapshot(), source=_source_label(), latency="seconds to 1 minute", note=note)


def parse_digitraffic(locations: dict, vessels: list[dict]) -> tuple[dict, dict]:
    """GeoJSON positions + vessel details -> ({mmsi: position}, {mmsi: details})."""
    now = time.time()
    ships, types = {}, {}
    for v in vessels or []:
        m = v.get("mmsi")
        if m:
            types[m] = {"type": v.get("shipType"), "destination": (v.get("destination") or "").strip(),
                        "name": (v.get("name") or "").strip(),
                        "length": (v.get("referencePointA") or 0) + (v.get("referencePointB") or 0)}
    for f in (locations or {}).get("features", []):
        p = f.get("properties") or {}
        m = f.get("mmsi") or p.get("mmsi")
        coords = (f.get("geometry") or {}).get("coordinates") or [None, None]
        ts = (p.get("timestampExternal") or 0) / 1000 or now
        if not m or coords[0] is None or now - ts > KEEP_SECONDS:
            continue
        t = (types.get(m) or {}).get("type")
        if t is None or t not in TANKER_TYPES:
            continue   # Digitraffic sees ~15,000 ships: keep only known tankers
        ships[m] = {"mmsi": m, "name": (types.get(m) or {}).get("name", ""), "lat": coords[1], "lon": coords[0],
                    "sog": p.get("sog"), "cog": p.get("cog"), "t": ts, "feed": "Digitraffic"}
    return ships, types


async def run_digitraffic() -> None:
    """Poll Finland's free AIS open data every minute (ship details every 6 hours)."""
    from ..core import fetch

    vessels: list[dict] = []
    vessels_at = 0.0
    while True:
        try:
            if time.time() - vessels_at > 6 * 3600 or not vessels:
                vessels = (await fetch(f"{DIGITRAFFIC}/vessels", headers=DT_HEADERS)).json()
                vessels_at = time.time()
            loc = (await fetch(f"{DIGITRAFFIC}/locations", headers=DT_HEADERS)).json()
            ships, types = parse_digitraffic(loc, vessels)
            for m in [m for m, s in _ships.items() if s.get("feed") == "Digitraffic" and m not in ships]:
                _ships.pop(m, None)
            _types.update({m: t for m, t in types.items() if m in ships})
            _ships.update(ships)
            _publish()
        except Exception as exc:  # noqa: BLE001
            log.warning("Digitraffic AIS failed: %s", exc)
            if not _ships:
                store.fail("ships", f"Digitraffic: {exc}", source=_source_label(), latency="1 minute")
        await asyncio.sleep(60)


async def run_ais() -> None:
    tasks = [asyncio.create_task(run_digitraffic())]
    if _aisstream_on():
        tasks.append(asyncio.create_task(run_aisstream()))
    try:
        await asyncio.gather(*tasks)
    finally:
        for t in tasks:
            t.cancel()


async def run_aisstream() -> None:
    key = env("AISSTREAM_API_KEY")
    import websockets  # imported here so the portal runs without it

    boxes = [[[b[0][1], b[0][0]], [b[1][1], b[1][0]]] for b in (s["ais_box"] for s in assets()["straits"])]
    sub = {"APIKey": key, "BoundingBoxes": boxes, "FilterMessageTypes": ["PositionReport", "ShipStaticData"]}
    backoff = 5
    while True:
        try:
            async with websockets.connect(URL, ping_interval=30, max_size=2**22) as ws:
                await ws.send(json.dumps(sub))
                backoff = 5
                last_pub = 0.0
                async for raw in ws:
                    handle(json.loads(raw))
                    if time.time() - last_pub > 20:
                        _publish()
                        last_pub = time.time()
        except Exception as exc:  # noqa: BLE001
            log.warning("aisstream disconnected: %s (retry in %ss)", exc, backoff)
            if not _ships:
                store.fail("ships", f"aisstream: {exc}")
            if dt.date.today() >= AISSTREAM_END:
                return   # the service is gone; Digitraffic keeps running
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
