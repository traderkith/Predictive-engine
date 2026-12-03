"""The 'Now' page: what is happening, in plain words, and what it could
mean for a trade.

The trade lean counts simple signals that the books and the EIA/COT
basics agree on. The weights are NOT backtested yet (that is phase 2),
so the page says how many signals point each way instead of pretending
to know the odds.
"""
from __future__ import annotations

import time
from collections import Counter

from .core import store


def _price() -> dict | None:
    p = store.get("prices").data or {}
    b, w = p.get("brent") or {}, p.get("wti") or {}
    if not b.get("price"):
        return None
    live = "IG" in (b.get("feed") or "")
    return {
        "brent": b.get("price"), "brent_chg": b.get("change_pct"),
        "wti": w.get("price"), "wti_chg": w.get("change_pct"),
        "live": live, "delay_note": "Live" if live else "15 min delayed",
        "time": b.get("time"),
        "brent_series": [x[1] for x in (b.get("intraday") or [])[-96:]],
    }


def _stories(limit: int = 4) -> list[dict]:
    """The biggest stories of the last 24 h: red first, most-reported first."""
    news = (store.get("news").data or {}).get("items", [])
    day = time.time() - 86400
    recent = [n for n in news if n["level"] in ("red", "orange") and n.get("latest", n["time"]) >= day]
    recent.sort(key=lambda n: (n["level"] != "red", -min(n.get("also", 1), 10), -n["time"]))
    out = []
    for n in recent[:limit]:
        x = n.get("explain") or {}
        out.append({"title": n["title"], "url": n["url"], "level": n["level"], "bias": n["bias"],
                    "time": n.get("latest", n["time"]), "outlets": n.get("also", 1),
                    "plain": x.get("plain", n["reason"]), "watch": x.get("watch", ""),
                    "lesson": (x.get("lessons") or [None])[0]})
    return out


TESTED = {"Supply right now": "curve", "US oil stocks": "stocks_week", "Hedge fund bets": "cot_crowded",
          "Hedge fund flow": "cot_flow"}
VERDICT_WORDS = {"works": "Tested: works", "promising": "Tested: small edge", "faded": "Tested: mixed",
                 "no": "Tested: no better than chance", "reverse": "Tested: history says the opposite", "nodata": ""}


def _lab() -> dict:
    return store.get("lab").data or {}


def _tested(sig: list[dict]) -> list[dict]:
    """Add what the test lab found about each signal's rule."""
    rules = {r["id"]: r for r in _lab().get("rules", [])}
    for s in sig:
        r = rules.get(s.get("lab_id") or TESTED.get(s["name"], ""))
        if r and r.get("score"):
            sc = r["score"]
            s["tested"] = {"verdict": r["verdict"], "label": VERDICT_WORDS.get(r["verdict"], ""),
                           "line": f"Right {sc['hits']} of {sc['n']} times in the past ({sc['hit']:.0%}); chance was {sc['chance']:.0%}."}
    return sig


def odds() -> dict | None:
    """The tested odds for the next 4 weeks, and how well that method did when tested without peeking."""
    lab = _lab()
    c, wf = lab.get("combined_now"), lab.get("walk_forward")
    if not wf:
        return None
    out = {"check": {"calls": wf["calls"], "right": wf["right"], "hit": wf["hit"], "chance": wf["chance"], "from": wf["from"]}}
    if c:
        pu = c["p_up"]
        out.update({"p_up": pu, "word": "higher" if pu >= 0.5 else "lower", "pct": round(max(pu, 1 - pu) * 100),
                    "rules": [p["name"] for p in c["parts"]]})
    out["trusted"] = bool(wf["hit"] and wf["hit"] - wf["chance"] >= 0.05 and wf["calls"] >= 40)
    return out


def signals() -> list[dict]:
    """Each signal: name, which way it points (up/down/none), and why, in plain words."""
    out = []
    news = (store.get("news").data or {}).get("items", [])
    day = time.time() - 86400
    red = [n for n in news if n["level"] == "red" and n.get("latest", n["time"]) >= day]
    if red:
        bull = sum(1 for n in red if n["bias"] == "bullish")
        bear = sum(1 for n in red if n["bias"] == "bearish")
        topic = Counter(n["category"] for n in red).most_common(1)[0][0].lower()
        if bull > 2 * max(bear, 1) - 1 and bull >= 2:
            out.append({"name": "Big news", "points": "up", "why": f"{len(red)} big stories today, mostly {topic}. Stories like these usually push oil up."})
        elif bear > bull and bear >= 2:
            out.append({"name": "Big news", "points": "down", "why": f"{len(red)} big stories today, mostly pointing to more oil or weaker demand."})
        else:
            out.append({"name": "Big news", "points": "none", "why": "Big stories today point both ways."})
    else:
        out.append({"name": "Big news", "points": "none", "why": "No big oil news today."})

    c = (store.get("curve").data or {}).get("brent")
    if not c:
        out.append(_waiting("Supply right now", "curve", "futures prices"))
    if c:
        if c["shape"] == "backwardation":
            out.append({"name": "Supply right now", "points": "up",
                        "why": f"Oil for delivery now costs ${abs(c['m1_m6']):.0f} more than oil in 6 months: buyers need oil now, supply is tight."})
        else:
            out.append({"name": "Supply right now", "points": "down",
                        "why": f"Oil in 6 months costs ${abs(c['m1_m6']):.0f} more than oil now: there is plenty of oil today."})

    eia = (store.get("eia").data or {}).get("crude")
    if not eia:
        out.append(_waiting("US oil stocks", "eia", "the weekly EIA stock report"))
    if eia and eia.get("verdict"):
        v = eia["verdict"]
        out.append({"name": "US oil stocks", "points": {"bullish": "up", "bearish": "down"}.get(v["bias"], "none"),
                    "why": f"{v['plain']} {v['reading']}"})

    cot = (store.get("cot").data or {}).get("wti")
    if cot and cot.get("percentile_3y") is not None:
        pct = cot["percentile_3y"]
        if pct <= 15:
            out.append({"name": "Hedge fund bets", "points": "up",
                        "why": "Very few bets on rising oil. Good news could make them rush to buy, so rallies can be sharp."})
        elif pct >= 85:
            out.append({"name": "Hedge fund bets", "points": "down",
                        "why": "Crowded bets on rising oil. Bad news could make them rush to sell, so drops can be sharp."})
        else:
            out.append({"name": "Hedge fund bets", "points": "none", "why": "Normal range, no crowding."})

    flow = (_lab().get("live") or {}).get("cot", {}).get("flow_dir")
    if flow:
        out.append({"name": "Hedge fund flow", "points": "up" if flow > 0 else "down",
                    "why": "Hedge funds added to their bets on rising oil over the last 4 weeks." if flow > 0
                    else "Hedge funds cut their bets on rising oil over the last 4 weeks."})

    straits = store.get("straits").data or []
    low = [s for s in straits if s.get("level") in ("red", "orange") and (s.get("change_pct") or 0) < 0]
    if low:
        s = low[0]
        out.append({"name": "Tanker traffic", "points": "up",
                    "why": f"Fewer tankers than normal through {s['name']} ({s['change_pct']:+.0f}%)."})
    out.extend(_lab_signals())
    return _tested(out)


# Plain words for the tested rules from the test lab, when they are active today.
LAB_WHY = {
    "season": {1: "Spring: fuel demand builds towards the summer driving season.",
               -1: "Autumn: fuel demand usually eases after the summer."},
    "crack": {1: "Refiners' margins on petrol and diesel rose over the last 4 weeks, so they want more crude.",
              -1: "Refiners' margins on petrol and diesel fell over the last 4 weeks, so they want less crude."},
    "breakout": {1: "Brent just broke above its highest price of the last 4 weeks.",
                 -1: "Brent just broke below its lowest price of the last 4 weeks."},
    "flow_trend": {1: "Hedge funds are adding bets on rising oil, and the long trend points up too.",
                   -1: "Hedge funds are cutting bets on rising oil, and the long trend points down too."},
}


def _lab_signals() -> list[dict]:
    """Tested rules that beat (or nearly beat) chance and are switched on today."""
    out = []
    for r in _lab().get("rules", []):
        if r["id"] not in LAB_WHY or r["verdict"] not in ("works", "promising"):
            continue
        d = r.get("today")
        if d in (1, -1):
            out.append({"name": r["name"], "points": "up" if d > 0 else "down", "why": LAB_WHY[r["id"]][d], "lab_id": r["id"]})
        else:
            out.append({"name": r["name"], "points": "none", "why": "Not switched on right now.", "lab_id": r["id"]})
    return out


def _waiting(name: str, key: str, what: str) -> dict:
    e = store.get(key)
    why = (f"Could not load {what} yet ({e.error}). It retries on its own." if e.error
           else f"Waiting for {what}. This loads within a minute after the portal starts.")
    return {"name": name, "points": "none", "why": why, "waiting": True}


def lean(sig: list[dict]) -> dict:
    up = [s for s in sig if s["points"] == "up"]
    down = [s for s in sig if s["points"] == "down"]
    total = len([s for s in sig if not s.get("waiting")]) or 1
    if len(up) >= len(down) + 2:
        word, tone = "Leaning up", "up"
    elif len(down) >= len(up) + 2:
        word, tone = "Leaning down", "down"
    else:
        word, tone = "Mixed", "none"
    agree = max(len(up), len(down))
    strength = "strong" if agree >= 4 and agree / total >= 0.7 else "moderate" if agree >= 3 else "weak"
    if tone == "up":
        idea = ("Most signals point to higher oil prices. A trader following them would favour buying (long) "
                "over selling, with a stop-loss, and would take profit if the news that drove it is resolved.")
    elif tone == "down":
        idea = ("Most signals point to lower oil prices. A trader following them would favour selling (short) "
                "over buying, with a stop-loss.")
    else:
        idea = "The signals disagree. The usual choice is to wait, or trade smaller."
    return {"word": word, "tone": tone, "up": len(up), "down": len(down), "total": total,
            "strength": strength, "idea": idea}


def upcoming(hours: int = 72) -> list[dict]:
    now = time.time()
    out = []
    for e in store.get("calendar").data or []:
        if e.get("impact") not in ("red", "orange"):
            continue
        t = e.get("time_utc")
        ts = time.mktime(time.strptime(t[:19], "%Y-%m-%dT%H:%M:%S")) - time.timezone if t else \
            time.mktime(time.strptime(e["date"], "%Y-%m-%d")) - time.timezone
        if now - 3600 <= ts <= now + hours * 3600:
            out.append({"title": e["title"].replace(" (estimate)", ""), "time": ts, "estimate": e.get("confirmed") is False,
                        "impact": e["impact"], "category": e["category"]})
    return out[:4]


def now() -> dict:
    sig = signals()
    nxt = upcoming()
    warnings = []
    soon = [e for e in nxt if e["time"] - time.time() < 24 * 3600]
    if soon:
        warnings.append(f"{soon[0]['title']} is within 24 hours. Prices can jump at the release; consider waiting or trading smaller.")
    pb = store.get("playbook").data or {}
    playbook = [{"name": x["name"], "open": x.get("open"), "waiting": x.get("waiting")} for x in pb.get("setups", [])]
    return {"price": _price(), "stories": _stories(), "signals": sig, "lean": lean(sig), "odds": odds(), "playbook": playbook,
            "meters": {k: v for k, v in (pb.get("meters") or {}).items() if k != "vote_table"} or None,
            "high_prob": [{"name": x["name"], "active": x["active"], "dir": x["dir"]} for x in pb.get("high_prob", [])], "upcoming": nxt,
            "warnings": warnings, "generated": time.time()}


def build() -> list[dict]:
    """Short version for the map's side panel."""
    n = now()
    out = [{"tone": {"up": "bullish", "down": "bearish"}.get(s["points"], "neutral"), "text": f"{s['name']}: {s['why']}"} for s in n["signals"]]
    return out
