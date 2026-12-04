"""The portal's web server. Start it with ./start.command (Mac) or
`uv run python -m backend`. Then open http://localhost:8800."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from calendar import timegm

import os
import re

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .brain import brain
from .lab import refresh_forecasts, refresh_lab, refresh_playbook
from .explain import explain_event
from .core import DATA, ROOT, WEB, Job, env, run_job, store
from .geo import assets
from . import phone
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
    Job("lab", refresh_lab, every=24 * 60 * MIN, first_delay=2),
    Job("playbook", refresh_playbook, every=5 * MIN, first_delay=45),
    Job("forecasts", refresh_forecasts, every=5 * MIN, first_delay=75),
    Job("phone_news", phone.news_alerts, every=10 * MIN, first_delay=90),
]


_ais_task: asyncio.Task | None = None


def _start_ais() -> None:
    global _ais_task
    if _ais_task and not _ais_task.done():
        _ais_task.cancel()
    _ais_task = asyncio.create_task(ais.run_ais())


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    tasks = [asyncio.create_task(run_job(j)) for j in JOBS]
    _start_ais()
    yield
    for t in tasks:
        t.cancel()
    if _ais_task:
        _ais_task.cancel()


app = FastAPI(title="Predictive Engine: oil geopolitics portal", lifespan=lifespan)


def _payload(key: str) -> JSONResponse:
    return JSONResponse(store.payload(key))


@app.get("/api/status")
def status():
    return {"server_time": time.time(), "sources": store.status(),
            "keys": {"eia": bool(env("EIA_API_KEY")), "aisstream": bool(env("AISSTREAM_API_KEY")),
                     "ig": bool(env("IG_API_KEY")), "phone": phone.enabled(),
                     "phone_token": bool(env("TELEGRAM_BOT_TOKEN"))}}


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


KEY_NAMES = ["EIA_API_KEY", "AISSTREAM_API_KEY", "IG_API_KEY", "IG_USERNAME", "IG_PASSWORD", "TELEGRAM_BOT_TOKEN"]


def write_env(updates: dict[str, str], path=None) -> None:
    """Set KEY=value lines in .env, keeping every other line as it is."""
    path = path or ROOT / ".env"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    if not lines and (ROOT / ".env.example").exists():
        lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    done = set()
    for i, line in enumerate(lines):
        m = re.match(r"\s*([A-Z_]+)\s*=", line)
        if m and m.group(1) in updates:
            lines[i] = f"{m.group(1)}={updates[m.group(1)]}"
            done.add(m.group(1))
    lines += [f"{k}={v}" for k, v in updates.items() if k not in done]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@app.post("/api/keys")
async def save_keys(request: Request, payload: dict = Body(...)):
    # only from this computer: the portal listens on localhost, this is a second check
    if request.client and request.client.host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "Keys can only be changed from this computer.")
    updates = {}
    for k, v in payload.items():
        if k not in KEY_NAMES or not isinstance(v, str):
            continue
        v = v.strip()
        if not v:
            continue  # empty box: keep the existing key
        if any(c in v for c in "\r\n") or len(v) > 300:
            raise HTTPException(400, f"{k} does not look like a key.")
        updates[k] = v
    if not updates:
        raise HTTPException(400, "Paste a key first.")
    write_env(updates)
    os.environ.update(updates)
    # use the new keys right away, no restart needed
    if "AISSTREAM_API_KEY" in updates:
        _start_ais()
    if "EIA_API_KEY" in updates:
        asyncio.create_task(eia.refresh_opec_production())
    if "TELEGRAM_BOT_TOKEN" in updates:
        os.environ.pop("TELEGRAM_CHAT_ID", None)  # a new bot: find the chat again on the test message
    if any(k.startswith("IG_") for k in updates):
        prices._ig_session.clear()
        asyncio.create_task(prices.refresh_prices())
    return {"saved": sorted(updates)}


@app.post("/api/phone-test")
def phone_test(request: Request):
    """Find your Telegram chat (after you pressed Start in your bot) and send a test message."""
    if request.client and request.client.host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(403, "Only from this computer.")
    if not env("TELEGRAM_BOT_TOKEN"):
        raise HTTPException(400, "Save your Telegram bot token first.")
    try:
        chat = env("TELEGRAM_CHAT_ID") or phone.find_chat()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(400, f"Telegram did not accept the token: {exc}") from exc
    if not chat:
        raise HTTPException(400, "Open your bot in Telegram, press Start (or send it any message), then try again.")
    if chat != env("TELEGRAM_CHAT_ID"):
        write_env({"TELEGRAM_CHAT_ID": chat})
        os.environ["TELEGRAM_CHAT_ID"] = chat
    if not phone.send("Predictive Engine: phone alerts are on. You'll get new playbook trades and big red oil news here."):
        raise HTTPException(400, "Telegram did not deliver the test message. Check the token and try again.")
    return {"sent": True}


@app.get("/api/now")
def now_page():
    from .summary import now
    return now()


@app.get("/api/lab")
def lab():
    """The strategy test lab: every book rule scored on past Brent prices."""
    return store.payload("lab")


_desk_cache: dict = {"at": 0.0, "data": None}
DESK_RAW = "https://raw.githubusercontent.com/traderkith/predictive-engine/desk-data/{name}"


@app.get("/api/desk")
def desk():
    """The 24/7 desk on GitHub: its last check-in, the Scoreboard and its research log (refreshed every 10 minutes).
    If the desk is not running yet, the Scoreboard is computed here instead."""
    import httpx
    from .lab import scoreboard
    now = time.time()
    if now - _desk_cache["at"] > 600 or _desk_cache["data"] is None:
        data: dict = {"cloud": False}
        try:
            beat = httpx.get(DESK_RAW.format(name="heartbeat.json"), timeout=10)
            if beat.status_code == 200:
                data["heartbeat"] = beat.json()
                data["cloud"] = now - float(data["heartbeat"].get("time", 0)) < 3600
                data["scoreboard"] = httpx.get(DESK_RAW.format(name="scoreboard.json"), timeout=20).json()
                data["log"] = httpx.get(DESK_RAW.format(name="desk_log.md"), timeout=10).text.splitlines()[-30:]
        except Exception:  # noqa: BLE001
            pass
        if not data.get("scoreboard"):
            try:
                data["scoreboard"] = scoreboard.run()
            except Exception as exc:  # noqa: BLE001
                data["error"] = str(exc)
        _desk_cache.update(at=now, data=data)
    return _desk_cache["data"]


@app.get("/api/playbook")
def playbook_get():
    """Tested setups, their track record, and which ones have a trade open right now."""
    return store.payload("playbook")


@app.get("/api/forecasts")
def forecasts_get():
    return store.payload("forecasts")


@app.get("/api/journal")
def journal_get():
    from . import journal
    trades = journal.load()
    for t in trades:
        t["result_pct"] = journal.result_pct(t)
    trades.sort(key=lambda t: -t["opened"])
    return {"trades": trades, "stats": journal.stats(trades)}


@app.post("/api/journal")
def journal_open(data: dict = Body(...)):
    from . import journal
    from .summary import now
    try:
        return journal.open_trade(data, now())
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/api/journal/{trade_id}/close")
def journal_close(trade_id: str, data: dict = Body(...)):
    from . import journal
    try:
        return journal.close_trade(trade_id, float(data.get("exit") or 0), str(data.get("notes") or ""))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except KeyError:
        raise HTTPException(404, "Trade not found.")


@app.delete("/api/journal/{trade_id}")
def journal_delete(trade_id: str):
    from . import journal
    try:
        journal.delete_trade(trade_id)
    except KeyError:
        raise HTTPException(404, "Trade not found.")
    return {"deleted": trade_id}


@app.get("/api/summary")
def summary():
    from .summary import build
    return {"items": build()}


@app.get("/api/api-preview")
def api_preview():
    """Headlines about the American Petroleum Institute's Tuesday stock numbers."""
    from .sources.eia import parse_api_headline
    items = []
    for n in (store.get("news").data or {}).get("items", []):
        if re.search(r"american petroleum institute|\bAPI\b", n["title"]) and re.search(r"crude|inventor|stock", n["title"], re.I):
            items.append({**{k: n[k] for k in ("title", "url", "time", "publisher")}, **parse_api_headline(n["title"])})
    items.sort(key=lambda i: -i["time"])
    return {"items": items[:6]}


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
    recent = time.time() - 36 * 3600
    for n in (store.get("news").data or {}).get("items", []):
        if n["level"] in ("red", "orange") and n.get("latest", n["time"]) >= recent:
            items.append({"kind": "news", "level": n["level"], "time": n["time"], "title": n["title"],
                          "reason": n["reason"], "bias": n["bias"], "url": n["url"], "publisher": n["publisher"],
                          "category": n["category"], "explain": n.get("explain"), "outlets": n.get("also", 1)})
    for s in store.get("straits").data or []:
        if s.get("level") in ("red", "orange") and s.get("latest_date"):
            items.append({"kind": "strait", "level": s["level"], "time": timegm(time.strptime(s["latest_date"], "%Y-%m-%d")),
                          "title": f"{s['name']}: {s['reading']}", "reason": s["note"], "bias": "bullish" if (s.get("change_pct") or 0) < 0 else "neutral",
                          "category": "Strait anomaly", "lon": s["coord"][0], "lat": s["coord"][1]})
    for e in ((store.get("events").data or {}).get("events", []))[:300]:
        if e["level"] == "red":
            t = timegm(time.strptime(e["date_added"], "%Y%m%d%H%M%S"))
            items.append({"kind": "event", "level": "red", "time": t,
                          "title": f"{e['what']} reported near {e['near']}",
                          "reason": e["place"], "headline": e["headline"], "url": e["url"], "bias": "bullish",
                          "plain": explain_event(e["what"], e["near"], e["km"], e["level"]),
                          "category": "Conflict", "lon": e["lon"], "lat": e["lat"]})
    for sp in ((store.get("playbook").data or {}).get("setups") or []):
        o = sp.get("open")
        if o and not o.get("state"):
            t = timegm(time.strptime(o["entry_date"], "%Y-%m-%d"))
            if time.time() - t < 3 * 86400:
                side = "Buy" if o["dir"] > 0 else "Sell"
                items.append({"kind": "setup", "level": "red", "time": t, "category": "Playbook trade",
                              "title": f"Playbook: {side} Brent ({sp['name']})",
                              "reason": f"Tested setup fired. Stop {o['stop_pct']}% away; hold until about {o['exit_by']}." if o.get("stop_pct")
                              else f"Tested setup fired. Hold until about {o['exit_by']}.",
                              "bias": "bullish" if o["dir"] > 0 else "bearish", "url": "#playbook"})
    items.sort(key=lambda i: -i["time"])
    return {"items": items[:150]}


app.mount("/data", StaticFiles(directory=DATA), name="data")
app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")
