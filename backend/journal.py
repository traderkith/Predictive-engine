"""Trade journal: your own trades, saved only on this Mac (journal/trades.json).

When you open a trade, the journal saves a snapshot of every signal on the
Now page and the tested odds at that moment. When you close it, it can
measure, per signal: how did your trades do when that signal agreed with
you, and when it disagreed? Over time that shows which signals help YOUR
trading.
"""
from __future__ import annotations

import json
import statistics
import time
import uuid

from .core import ROOT

FOLDER = ROOT / "journal"
FILE = FOLDER / "trades.json"
STYLES = {"day": "Day trade", "swing": "Swing trade", "invest": "Investment"}
MIN_TRADES = 5   # below this, a signal's numbers are shown as "not enough trades yet"


def load() -> list[dict]:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def save(trades: list[dict]) -> None:
    FOLDER.mkdir(exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(trades, indent=1), encoding="utf-8")
    tmp.replace(FILE)


def snapshot(now: dict) -> dict:
    """What the portal said when the trade was opened."""
    odds = now.get("odds") or {}
    return {
        "signals": [{"name": s["name"], "points": s["points"]} for s in now.get("signals", [])],
        "lean": (now.get("lean") or {}).get("tone"),
        "p_up": odds.get("p_up"),
        "tested_rules": odds.get("rules", []),
    }


def open_trade(data: dict, now: dict) -> dict:
    side = data.get("side")
    if side not in ("long", "short"):
        raise ValueError("Choose buy (long) or sell (short).")
    entry = float(data.get("entry") or 0)
    if entry <= 0:
        raise ValueError("Enter the price you got in at.")
    t = {
        "id": uuid.uuid4().hex[:10],
        "opened": time.time(),
        "instrument": data.get("instrument") if data.get("instrument") in ("brent", "wti") else "brent",
        "side": side,
        "style": data.get("style") if data.get("style") in STYLES else "swing",
        "entry": entry,
        "stop": float(data["stop"]) if data.get("stop") else None,
        "target": float(data["target"]) if data.get("target") else None,
        "reason": str(data.get("reason") or "")[:500],
        "snapshot": snapshot(now),
        "closed": None, "exit": None, "notes": "",
    }
    trades = load()
    trades.append(t)
    save(trades)
    return t


def close_trade(trade_id: str, exit_price: float, notes: str = "") -> dict:
    if exit_price <= 0:
        raise ValueError("Enter the price you got out at.")
    trades = load()
    for t in trades:
        if t["id"] == trade_id:
            t["closed"], t["exit"], t["notes"] = time.time(), exit_price, notes[:500]
            save(trades)
            return t
    raise KeyError(trade_id)


def delete_trade(trade_id: str) -> None:
    trades = load()
    keep = [t for t in trades if t["id"] != trade_id]
    if len(keep) == len(trades):
        raise KeyError(trade_id)
    save(keep)


def result_pct(t: dict) -> float | None:
    if not t.get("exit"):
        return None
    sign = 1 if t["side"] == "long" else -1
    return sign * (t["exit"] / t["entry"] - 1) * 100


def _group(trades: list[dict]) -> dict:
    res = [result_pct(t) for t in trades]
    wins = [r for r in res if r > 0]
    return {"n": len(res), "wins": len(wins), "win_rate": len(wins) / len(res) if res else None,
            "avg": statistics.fmean(res) if res else None, "enough": len(res) >= MIN_TRADES}


def stats(trades: list[dict]) -> dict:
    closed = [t for t in trades if t.get("exit")]
    out = {"all": _group(closed), "by_style": {}, "signals": [], "odds": None}
    for k, label in STYLES.items():
        sel = [t for t in closed if t["style"] == k]
        if sel:
            out["by_style"][k] = {"label": label, **_group(sel)}

    names = sorted({s["name"] for t in closed for s in t["snapshot"]["signals"]} | {"Tested odds", "Overall lean"})
    for name in names:
        agree, against = [], []
        for t in closed:
            want = "up" if t["side"] == "long" else "down"
            snap = t["snapshot"]
            if name == "Tested odds":
                pu = snap.get("p_up")
                pts = None if pu is None else "up" if pu > 0.5 else "down" if pu < 0.5 else None
            elif name == "Overall lean":
                pts = snap.get("lean")
            else:
                pts = next((s["points"] for s in snap["signals"] if s["name"] == name), None)
            if pts in ("up", "down"):
                (agree if pts == want else against).append(t)
        if agree or against:
            out["signals"].append({"name": name, "agree": _group(agree) if agree else None,
                                   "against": _group(against) if against else None})
    return out
