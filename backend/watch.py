"""The 24/7 desk: one check of the whole oil desk, run every 15 minutes by GitHub (free) or by hand:

    uv run python -m backend.watch            # one check
    uv run python -m backend.watch --daily    # one check plus the daily research review

Every check:
  1. Live Brent and WTI prices and the futures curve.
  2. The Playbook and the current-market setups: did a tested trade open or close? -> phone alert.
  3. Fills the oil news archive (GDELT, 2017 on) a few months at a time, then keeps it current.
  4. The forecast log: every forecaster writes down its odds once a day (daily horizons) and once an hour
     (intraday), and each call is scored when its time is up.
Once a day (after the US close):
  5. Fresh history (EIA, CFTC, Yahoo, geopolitical risk index), then the research review: the Scoreboard
     re-scores every forecaster and searches every pair of signals. A forecaster or pair that newly earns an
     edge goes to the phone. Nothing is sent for ideas that fail; they are kept in the desk log.

State (alerts already sent, the forecast log, scores, the news archive) lives in DESK_STATE, which GitHub keeps
on the `desk-data` branch. Phone alerts need TELEGRAM_BOT_TOKEN (and finds the chat by itself).
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import datetime as dt
import json
import logging
import os
import time
from pathlib import Path

os.environ.setdefault("DESK_WATCH", "1")

from . import phone  # noqa: E402
from .core import CACHE_DIR, env, log, store  # noqa: E402
from .lab import history, playbook, research, scoreboard  # noqa: E402
from .sources import news_history, prices  # noqa: E402

STATE = Path(env("DESK_STATE") or (CACHE_DIR / "desk"))
DAILY_AFTER_UTC = 21          # the daily review runs on the first check after 21:00 UTC (after the US close)
LOG_FIELDS = ["made", "part", "horizon", "h", "forecaster", "p", "base", "price", "result", "up", "scored", "ovx", "crowding"]


# ---------------------------------------------------------------- small state helpers
def _read(name: str, default):
    p = STATE / name
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else default
    except Exception:  # noqa: BLE001
        return default


def _write(name: str, data) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / name).write_text(json.dumps(data, indent=1, default=str), encoding="utf-8")


def desk_log(line: str) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "desk_log.md", "a", encoding="utf-8") as fh:
        fh.write(f"- {dt.datetime.utcnow():%Y-%m-%d %H:%M} UTC: {line}\n")


# ---------------------------------------------------------------- phone
def setup_phone(state: dict) -> bool:
    if not env("TELEGRAM_BOT_TOKEN"):
        return False
    chat = env("TELEGRAM_CHAT_ID") or state.get("chat_id")
    if not chat:
        try:
            chat = phone.find_chat()
        except Exception as exc:  # noqa: BLE001
            log.warning("telegram: %s", exc)
    if not chat:
        log.warning("telegram: no chat yet. Open your bot in Telegram and press Start (or send it any message).")
        return False
    os.environ["TELEGRAM_CHAT_ID"] = str(chat)
    if state.get("chat_id") != str(chat):
        state["chat_id"] = str(chat)
        phone.send("Your oil desk is now watching the market 24/7. You will only hear from it when a tested trade "
                   "opens or closes, or when the research finds a new proven edge.")
    return True


def _side(d: int) -> str:
    return "BUY" if d > 0 else "SELL"


# ---------------------------------------------------------------- trades: open and close alerts
def tested_trades(pb: dict) -> dict[str, dict]:
    """Every tested setup with a trade open right now, keyed so the same trade is recognised next time."""
    out: dict[str, dict] = {}
    for s in pb.get("setups", []):
        o = s.get("open")
        if o:
            key = f"playbook:{s['id']}:{o.get('entry_date') or 'daily'}:{o['dir']}"
            out[key] = {"group": "Playbook", "name": s["name"], "dir": o["dir"], "now": o.get("now"),
                        "stop": o.get("stop"), "exit_by": o.get("exit_by"), "rule": s.get("rule", ""),
                        "record": _record(s)}
    for s in pb.get("high_prob", []):
        if s.get("active"):
            key = f"highprob:{s['id']}:{dt.date.today():%Y-%m}:{s['dir']}"
            rec = ((s.get("record") or {}).get("brent") or {}).get("confirm") or {}
            out[key] = {"group": "High-probability setup", "name": s["name"], "dir": s["dir"], "rule": s.get("rule", ""),
                        "record": (f"Brent since 2013: {rec['n']} trades, won {rec['win_rate']:.0%}, average "
                                   f"{rec['avg']:+.1%}") if rec.get("n") else ""}
    for s in pb.get("current", []):
        o = s.get("open")
        if o:
            key = f"current:{s['id']}:{o.get('entry_date')}:{o['dir']}"
            out[key] = {"group": "Current-market setup (works since 2023, shorter proof)", "name": s["name"],
                        "dir": o["dir"], "now": o.get("now"), "stop": o.get("stop"), "exit_by": o.get("exit_by"),
                        "rule": s.get("rule", ""),
                        "record": "; ".join(f"{r['market']} recent check: {r['check']}" for r in s.get("record") or [])}
    return out


def _record(s: dict) -> str:
    """The setup's historical base rate, stated before anything else (Ouyang and Sui)."""
    parts = []
    for label, k in (("1988-2012", "design"), ("since 2013", "confirm")):
        r = s.get(k) or {}
        if r.get("n"):
            parts.append(f"{label}: {r['n']} trades, won {r['win_rate']:.0%}, average {r['avg']:+.1%}")
    return "Track record " + "; ".join(parts) if parts else ""


def regime() -> dict:
    """Market regime tags stored with every alert and forecast (Kim): oil fear index (OVX) third of its last
    year, and hedge fund crowding (managed-money net position against its last 5 years, Khandani and Lo)."""
    out: dict = {}
    try:
        ovx = [r[1] for r in history.load("ovx")][-252:]
        if ovx:
            rank = sum(v <= ovx[-1] for v in ovx) / len(ovx)
            out["ovx"] = "high" if rank > 2 / 3 else "low" if rank < 1 / 3 else "middle"
        cot = [(r[2] - r[3]) / r[1] for r in history.load("cot") if r[1]][-260:]
        if len(cot) > 50:
            rank = sum(v <= cot[-1] for v in cot) / len(cot)
            out["crowding"] = "very long (crowded)" if rank >= 0.9 else "very short (crowded)" if rank <= 0.1 else "normal"
    except Exception as exc:  # noqa: BLE001
        log.warning("regime tags: %s", exc)
    return out


def open_text(t: dict, size: dict | None) -> str:
    lines = [f"OPEN {_side(t['dir'])} BRENT ({'bullish' if t['dir'] > 0 else 'bearish'} for Brent): {t['name']}", t["group"]]
    if t.get("record"):
        lines.append(t["record"])
    if t.get("now"):
        lines.append(f"Price about ${t['now']}" + (f", stop ${t['stop']}" if t.get("stop") else ""))
    if t.get("exit_by"):
        lines.append(f"Plan to close by {t['exit_by']}")
    if size and size.get("barrels"):
        lines.append(f"Size for 1% risk (EUR {size['risk_eur']:.0f}): about {size['barrels']} barrels")
    rg = regime()
    if rg:
        lines.append("Market now: oil fear index " + rg.get("ovx", "n/a") + ", hedge funds " + rg.get("crowding", "n/a")
                     + " (context only)")
    lines.append(t.get("rule", ""))
    return "\n".join(x for x in lines if x)


def close_text(t: dict, price: float | None) -> str:
    return (f"CLOSE {t['name']} ({_side(t['dir']).lower()} Brent)\nThe tested rule says this trade is over"
            + (f". Brent about ${price}." if price else "."))


def check_trades(pb: dict, state: dict) -> list[str]:
    now = tested_trades(pb)
    before: dict = state.get("open", {})
    first = "open" not in state
    msgs: list[str] = []
    if first and now:
        msgs.append("Tested trades open right now:\n\n" + "\n\n".join(open_text(t, pb.get("sizing")) for t in now.values()))
    elif not first:
        for k, t in now.items():
            if k not in before:
                msgs.append(open_text(t, pb.get("sizing")))
        price = ((store.get("prices").data or {}).get("brent") or {}).get("price")
        for k, t in before.items():
            if k not in now:
                msgs.append(close_text(t, price))
    state["open"] = now
    return msgs


# ---------------------------------------------------------------- forecast log
def _log_rows() -> list[dict]:
    p = STATE / "forecast_log.csv"
    if not p.exists():
        return []
    with open(p, encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _save_log(rows: list[dict]) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / "forecast_log.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=LOG_FIELDS)
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in LOG_FIELDS} for r in rows)


def hourly_live(state: dict) -> tuple[list[str], list[float]]:
    """Hourly WTI closes: your TradingView history, continued with the hourly closes this desk collects."""
    live = state.setdefault("wti_hourly", {})
    q = (store.get("prices").data or {}).get("wti") or {}
    for ts, px in q.get("intraday") or []:
        live[dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:00:00+00:00")] = px
    for k in sorted(live)[:-24 * 120]:     # keep about 4 months
        live.pop(k)
    times, px = scoreboard.load_hourly()
    times, px = list(times), list(px)
    if times:
        last = dt.datetime.fromisoformat(times[-1]).astimezone(dt.timezone.utc)
        newer = sorted(k for k in live if dt.datetime.fromisoformat(k) > last)
        if newer:
            ratio = px[-1] / live.get(min(live, key=lambda k: abs(dt.datetime.fromisoformat(k) - last)), px[-1])
            times += newer
            px += [live[k] * ratio for k in newer]
    return times, px


def forecast_log(lm: research.Market, sb: dict | None, state: dict) -> None:
    """Write today's calls (once a day; intraday once an hour) and score every call whose time is up."""
    rows = _log_rows()
    rg = regime()
    today = lm.p.dates[-1]
    hour = dt.datetime.utcnow().strftime("%Y-%m-%dT%H")
    made_daily = {(r["made"], r["horizon"], r["forecaster"]) for r in rows if r["part"] == "daily"}
    if sb and sb.get("daily"):
        for hname, hz in sb["daily"]["horizons"].items():
            for f in hz["forecasters"]:
                if f.get("now") is None or (today, hname, f["name"]) in made_daily:
                    continue
                rows.append({"made": today, "part": "daily", "horizon": hname, "h": hz["h"], "forecaster": f["name"],
                             "p": f["now"], "base": f.get("base"), "price": round(lm.p.px[-1], 2),
                             "ovx": rg.get("ovx", ""), "crowding": rg.get("crowding", "")})
    times, px = hourly_live(state)
    if sb and sb.get("intraday") and times and state.get("intra_logged") != hour:
        try:
            import numpy as np
            st = scoreboard.hourly_states(times, np.array(px))
            for hname, h in scoreboard.INTRA_H.items():
                up = scoreboard.outcomes(np.array(px), h)
                base = scoreboard.base_rate(up, h)
                for name, (_, _, s) in st.items():
                    p = scoreboard.walk_forward(s, up, h, base)[-1]
                    if p == p:
                        rows.append({"made": times[-1], "part": "intraday", "horizon": hname, "h": h, "forecaster": name,
                                     "p": round(float(p), 3), "base": round(float(base[-1]), 3), "price": round(px[-1], 2),
                                     "ovx": rg.get("ovx", ""), "crowding": rg.get("crowding", "")})
            state["intra_logged"] = hour
        except Exception as exc:  # noqa: BLE001
            log.warning("intraday forecasts: %s", exc)
    # score calls whose time is up
    for r in rows:
        if r.get("scored"):
            continue
        h = int(float(r["h"]))
        if r["part"] == "daily":
            i = lm.p.at_or_after(r["made"])
            if i is None or lm.p.dates[i] != r["made"] or i + h >= len(lm.p.px):
                continue
            end = lm.p.px[i + h]
        else:
            if r["made"] not in times:
                continue
            j = times.index(r["made"]) + h
            if j >= len(times):
                continue
            end = px[j]
        start = float(r["price"])
        r["result"] = round(end, 2)
        r["up"] = int(end > start)
        r["scored"] = dt.datetime.utcnow().strftime("%Y-%m-%d %H:%M")
    _save_log(rows[-60000:])


def live_scores() -> list[dict]:
    """Live record of every forecaster: Brier skill against the base rate on calls made after it was written down."""
    agg: dict[tuple, list] = {}
    for r in _log_rows():
        if r.get("scored") and r.get("base"):
            y, p, b = int(r["up"]), float(r["p"]), float(r["base"])
            agg.setdefault((r["part"], r["horizon"], r["forecaster"]), []).append(((p - y) ** 2, (b - y) ** 2, (p > 0.5) == (y == 1)))
    out = []
    for (part, hz, name), v in sorted(agg.items()):
        bf, bb = sum(x[0] for x in v) / len(v), sum(x[1] for x in v) / len(v)
        out.append({"part": part, "horizon": hz, "forecaster": name, "calls": len(v),
                    "skill": round(1 - bf / bb, 4) if bb else 0.0, "right": round(sum(x[2] for x in v) / len(v), 3)})
    return out


# ---------------------------------------------------------------- daily research review
def edge_text(e: dict) -> str:
    lean = "UP" if (e.get("now") or 0.5) > (e.get("base") or 0.5) else "DOWN"
    c = e.get("confirm") or {}
    return (f"NEW PROVEN EDGE ({e['horizon']} ahead): {e['reads']}\n"
            f"Beats the base rate in 1988-2012, since 2013 and in the last 3 years (luck check p = {e['p']}). "
            f"Since 2013: skill {c.get('skill', 0):+.1%}, strong calls right {c.get('strong_hit') or 0:.0%}.\n"
            f"Today it says Brent {lean}: {e['now']:.0%} chance of higher in {e['horizon']} (normal {e['base']:.0%}).")


def daily_review(lm: research.Market, state: dict) -> tuple[dict, list[str]]:
    sb = scoreboard.run(lm, search=True)
    sb["live"] = live_scores()
    sb["checked"] = time.time()
    _write("scoreboard.json", sb)
    before = set(state.get("edges", []))
    now = {f"{e['horizon']}|{e['name']}" for e in sb["edges"]}
    msgs = [edge_text(e) for e in sb["edges"] if f"{e['horizon']}|{e['name']}" not in before]
    lost = before - now
    state["edges"] = sorted(now)
    d = sb["daily"]
    n_single = sum(len(h["forecasters"]) for h in d["horizons"].values())
    n_intra = sum(len(h["forecasters"]) for h in (sb.get("intraday") or {}).get("horizons", {}).values())
    desk_log(f"Research review: {n_single} daily forecasts, {n_intra} intraday forecasts and {d.get('pairs_tested', 0)} "
             f"signal pairs scored. Edges: {', '.join(sorted(now)) or 'none'}."
             + (f" Lost their edge: {', '.join(sorted(lost))}." if lost else ""))
    if lost:
        msgs += [f"EDGE LOST: {x.split('|')[1]} ({x.split('|')[0]}) no longer beats the base rate. Stop using it." for x in lost]
    return sb, msgs


# ---------------------------------------------------------------- one check
async def check(force_daily: bool = False) -> dict:
    t0 = time.time()
    STATE.mkdir(parents=True, exist_ok=True)
    state = _read("state.json", {})
    phone_on = setup_phone(state)
    msgs: list[str] = []
    for f in (prices.refresh_prices, prices.refresh_curve):
        try:
            await f()
        except Exception as exc:  # noqa: BLE001
            log.warning("%s failed: %s", f.__name__, exc)
    utc = dt.datetime.utcnow()
    daily = force_daily or (state.get("last_daily") != utc.date().isoformat() and utc.hour >= DAILY_AFTER_UTC) \
        or not (STATE / "scoreboard.json").exists()
    if daily:
        notes = await history.download()
        if notes:
            desk_log("History not refreshed for: " + "; ".join(notes))
    try:
        news_note = await news_history.step(STATE / "news_oil.csv", [history.FRESH / "news_oil.csv"],
                                            max_months=12 if daily else 3)
    except Exception as exc:  # noqa: BLE001
        news_note = f"news archive failed: {exc}"
    if (STATE / "news_oil.csv").exists() and not (history.FRESH / "news_oil.csv").exists():
        news_history.save(history.FRESH / "news_oil.csv", news_history.load(STATE / "news_oil.csv"))
    pb = await asyncio.to_thread(playbook.refresh, daily)
    msgs += check_trades(pb, state)
    lm = playbook._live_market(research.Market.load())
    sb = _read("scoreboard.json", None)
    if daily:
        sb, more = await asyncio.to_thread(daily_review, lm, state)
        msgs += more
        state["last_daily"] = utc.date().isoformat()
    forecast_log(lm, sb, state)
    sent = 0
    for m in msgs:
        sent += bool(phone_on and phone.send(m))
        log.info("ALERT %s", m.replace("\n", " | "))
    _write("state.json", state)
    beat = {"time": time.time(), "utc": utc.strftime("%Y-%m-%d %H:%M"), "daily_review": daily,
            "open_trades": len(state.get("open", {})), "alerts": len(msgs), "sent": sent, "phone": phone_on,
            "news": news_note, "edges": state.get("edges", []), "seconds": round(time.time() - t0)}
    _write("heartbeat.json", beat)
    return beat


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--daily", action="store_true", help="also run the daily research review now")
    print(json.dumps(asyncio.run(check(ap.parse_args().daily)), indent=1))


if __name__ == "__main__":
    main()
