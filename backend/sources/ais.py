"""Live tankers near the oil straits from aisstream.io (free key).

Free AIS comes from coastal receivers, so it sees ships near land well
and the open ocean poorly. That suits straits, which are narrow and
close to shore. Without AISSTREAM_API_KEY in .env this layer stays off.
"""
from __future__ import annotations

import asyncio
import json
import math
import time

from ..core import env, log, store
from ..geo import assets, in_box

URL = "wss://stream.aisstream.io/v0/stream"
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


async def run_ais() -> None:
    key = env("AISSTREAM_API_KEY")
    if not key:
        store.fail("ships", "Off: add a free aisstream.io key to .env to see live tankers.",
                   source="aisstream.io (coastal AIS)", latency="seconds",
                   note="Optional. See README step 5.")
        return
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
                        store.put("ships", snapshot(), source="aisstream.io (coastal AIS)", latency="seconds")
                        last_pub = time.time()
        except Exception as exc:  # noqa: BLE001
            log.warning("aisstream disconnected: %s (retry in %ss)", exc, backoff)
            store.fail("ships", f"aisstream: {exc}")
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 300)
