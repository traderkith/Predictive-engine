"""The portal's web server. Start it with ./start.command (Mac) or
`uv run python -m backend`. Then open http://localhost:8800."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from calendar import timegm

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .brain import brain
from .core import DATA, WEB, Job, env, run_job, store
from .geo import assets
from .shock import PRESETS, calculate, cases
from .sources import ais, calendar, cot, eia, gdelt, news, portwatch, prices, sanctions

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

MIN = 60
JOBS = [
    Job("prices", prices.refresh_prices, every=60, first_delay=0),
    Job("events", gdelt.refresh_events, every=15 * MIN, first_delay=1),
    Job("news", news.refresh_news, every=10 * MIN, first_delay=3),
    Job("cot", cot.refresh_cot, every=6 * 60 * MIN, first_delay=5),
    Job("eia", eia.refresh_eia, every=3 * 60 * MIN, first_delay=7),
    Job("calendar", calendar.refresh_calendar, every=12 * 60 * MIN, first_delay=9),
    Job("ofac", sanctions.refresh_ofac, every=2 * 60 * MIN, first_delay=11),
    Job("straits", portwatch.refresh_straits, every=30 * MIN, first_delay=13),
    Job("curve", prices.refresh_curve, every=30 * MIN, first_delay=20),
    Job("opec_production", eia.refresh_opec_production, every=24 * 60 * MIN, first_delay=25),
]


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    tasks = [asyncio.create_task(run_job(j)) for j in JOBS]
    tasks.append(asyncio.create_task(ais.run_ais()))
    yield
    for t in tasks:
        t.cancel()


app = FastAPI(title="Predictive Engine: oil geopolitics portal", lifespan=lifespan)


def _payload(key: str) -> JSONResponse:
    return JSONResponse(store.payload(key))


@app.get("/api/status")
def status():
    return {"server_time": time.time(), "sources": store.status(),
            "keys": {"eia": bool(env("EIA_API_KEY")), "aisstream": bool(env("AISSTREAM_API_KEY")),
                     "ig": bool(env("IG_API_KEY"))}}


for _key in ["prices", "curve", "eia", "cot", "events", "news", "ofac", "calendar", "ships", "opec_production"]:
    app.add_api_route(f"/api/{_key.replace('_', '-')}", (lambda k: (lambda: _payload(k)))(_key), methods=["GET"])


STRAIT_WORDS = {
    "chokepoint6": ["hormuz"], "chokepoint4": ["bab el-mandeb", "bab al-mandab", "red sea", "houthi"],
    "chokepoint1": ["suez"], "chokepoint5": ["malacca"], "chokepoint3": ["bosporus", "bosphorus", "turkish straits"],
    "chokepoint10": ["danish straits", "oresund", "baltic sea"], "chokepoint7": ["cape of good hope"],
    "chokepoint2": ["panama canal"], "chokepoint8": ["gibraltar"], "chokepoint9": ["dover", "english channel"],
}


def strait_news(strait_id: str, extra: list[str] | None = None) -> dict:
    """Red/orange headlines from the last 24 h that name this strait."""
    words = STRAIT_WORDS.get(strait_id, []) + (extra or [])
    cutoff = time.time() - 86400
    hits = [n for n in (store.get("news").data or {}).get("items", [])
            if n["level"] in ("red", "orange") and n["time"] >= cutoff
            and any(w in n["title"].lower() for w in words)]
    red = [n for n in hits if n["level"] == "red"]
    top = (red or hits or [None])[0]
    return {"red": len(red), "orange": len(hits) - len(red),
            "level": "red" if red else "orange" if hits else "green",
            "top": {"title": top["title"], "url": top["url"]} if top else None}


@app.get("/api/straits")
def straits():
    p = store.payload("straits")
    if not p["data"]:  # before the first PortWatch answer, still show the straits
        p["data"] = [{**{k: v for k, v in s.items() if k != "ais_box"}, "series": [], "level": "unknown",
                      "reading": "Waiting for IMF PortWatch data."} for s in assets()["straits"]]
    live = (store.get("ships").data or {}).get("straits", [])
    by_id = {s["id"]: s for s in live}
    for s in p["data"]:
        s["ais"] = by_id.get(s["id"])
        s["news"] = strait_news(s["id"], s.get("keywords"))
    return p


@app.get("/api/assets")
def get_assets():
    a = assets()
    return {k: v for k, v in a.items() if not k.startswith("_")}


@app.get("/api/sanctions")
def get_sanctions():
    progs = sanctions.programs()
    return {"programs": progs, "countries": sanctions.country_pressure(progs), "ofac": store.payload("ofac")}


@app.get("/api/shock")
def shock(lost: float = Query(2.0, ge=0, le=30), days: float = Query(30, ge=1, le=730),
          spare: float = Query(3.0, ge=0, le=15), spr: float = Query(0.0, ge=0, le=10), fear: str = "medium"):
    price = ((store.get("prices").data or {}).get("brent") or {}).get("price")
    return calculate(lost, days, spare, spr, fear, price)


@app.get("/api/shock/meta")
def shock_meta():
    return {"cases": cases(), "presets": PRESETS}


@app.get("/api/brain")
def brain_search(q: str = Query("", max_length=300), limit: int = Query(12, le=50)):
    b = brain()
    return {"stats": b.stats(), "results": b.match(q, limit=limit) if q else []}


@app.get("/api/alerts")
def alerts():
    """The right-hand feed: red and orange items from every source, newest first."""
    items = []
    for n in (store.get("news").data or {}).get("items", []):
        if n["level"] in ("red", "orange"):
            items.append({"kind": "news", "level": n["level"], "time": n["time"], "title": n["title"],
                          "reason": n["reason"], "bias": n["bias"], "url": n["url"], "publisher": n["publisher"],
                          "category": n["category"], "brain": n.get("brain", [])})
    for s in store.get("straits").data or []:
        if s.get("level") in ("red", "orange") and s.get("latest_date"):
            items.append({"kind": "strait", "level": s["level"], "time": timegm(time.strptime(s["latest_date"], "%Y-%m-%d")),
                          "title": f"{s['name']}: {s['reading']}", "reason": s["note"], "bias": "bullish" if (s.get("change_pct") or 0) < 0 else "neutral",
                          "category": "Strait anomaly", "lon": s["coord"][0], "lat": s["coord"][1]})
    for e in ((store.get("events").data or {}).get("events", []))[:300]:
        if e["level"] == "red":
            t = timegm(time.strptime(e["date_added"], "%Y%m%d%H%M%S"))
            items.append({"kind": "event", "level": "red", "time": t,
                          "title": f"{e['what']} near {e['near']} ({e['km']} km)",
                          "reason": e["headline"] or e["place"], "url": e["url"], "bias": "bullish",
                          "category": "Conflict", "lon": e["lon"], "lat": e["lat"]})
    items.sort(key=lambda i: -i["time"])
    return {"items": items[:150]}


app.mount("/data", StaticFiles(directory=DATA), name="data")
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")
