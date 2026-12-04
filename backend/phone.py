"""Phone alerts through a free Telegram bot (optional).

Setup, once: in Telegram message @BotFather, send /newbot, copy the bot's
token, open your new bot and press Start. Paste the token in the portal's
"Your free keys" box and click "Send test message". The portal finds your
chat by itself and remembers it in .env.

What is sent: a new playbook trade (the same moment as the Mac notification),
and big red news stories reported by at least two sources. Nothing is sent
when no token is saved.
"""
from __future__ import annotations

import json
import time

import httpx

from .core import CACHE_DIR, env, log, store

API = "https://api.telegram.org/bot{token}/{method}"
SEEN = CACHE_DIR / "phone_news_seen.json"
MAX_PER_CHECK = 3          # never flood the phone
NEWS_WINDOW = 2 * 3600     # only stories from the last two hours


def enabled() -> bool:
    return bool(env("TELEGRAM_BOT_TOKEN") and env("TELEGRAM_CHAT_ID"))


def _call(method: str, **params) -> dict:
    url = API.format(token=env("TELEGRAM_BOT_TOKEN"), method=method)
    r = httpx.post(url, json=params, timeout=10)
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(data.get("description") or f"Telegram answered {r.status_code}")
    return data


def find_chat() -> str | None:
    """The chat of the last person who wrote to the bot (that is you, after pressing Start)."""
    for upd in reversed(_call("getUpdates").get("result", [])):
        msg = upd.get("message") or upd.get("channel_post") or {}
        chat = msg.get("chat", {}).get("id")
        if chat is not None:
            return str(chat)
    return None


CLOUD_HEARTBEAT = "https://raw.githubusercontent.com/traderkith/predictive-engine/desk-data/heartbeat.json"
_cloud = {"checked": 0.0, "alive": False}


def cloud_watcher_alive() -> bool:
    """True when the 24/7 desk on GitHub checked in during the last hour. The Mac then leaves phone alerts to
    it, so the same alert never arrives twice. Checked at most every 10 minutes."""
    if env("GITHUB_ACTIONS") == "true":
        return False
    now = time.time()
    if now - _cloud["checked"] > 600:
        _cloud["checked"] = now
        try:
            beat = httpx.get(CLOUD_HEARTBEAT, timeout=8).json()
            _cloud["alive"] = now - float(beat.get("time", 0)) < 3600
        except Exception:  # noqa: BLE001
            _cloud["alive"] = False
    return _cloud["alive"]


def send(text: str) -> bool:
    """Send one message; never raises, so an alert problem can't stop the portal."""
    if not enabled() or cloud_watcher_alive():
        return False
    try:
        _call("sendMessage", chat_id=env("TELEGRAM_CHAT_ID"), text=text[:4000], disable_web_page_preview=True)
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("phone alert failed: %s", exc)
        return False


def pick_news(items: list[dict], seen: set[str], now: float) -> list[dict]:
    """Red stories from the last two hours, confirmed by two or more sources, not sent before."""
    fresh = [n for n in items if n.get("level") == "red" and n.get("also", 1) >= 2
             and n.get("latest", n.get("time", 0)) >= now - NEWS_WINDOW and n.get("id") not in seen]
    fresh.sort(key=lambda n: (-min(n.get("also", 1), 10), -n.get("time", 0)))
    return fresh[:MAX_PER_CHECK]


def news_text(n: dict) -> str:
    lean = {"bullish": "may push oil up", "bearish": "may push oil down"}.get(n.get("bias", ""), "watch oil")
    return f"RED NEWS ({n.get('category', 'oil')}): {n['title']}\nReported by {n.get('also', 1)} sources, {lean}.\n{n.get('url', '')}"


async def news_alerts() -> None:
    if not enabled():
        return
    try:
        seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    except Exception:  # noqa: BLE001
        seen = set()
    items = (store.get("news").data or {}).get("items", [])
    first_run = not SEEN.exists()
    picked = [] if first_run else pick_news(items, seen, time.time())
    for n in picked:
        send(news_text(n))
    # remember everything red so far, so old stories are never sent later
    seen |= {n["id"] for n in items if n.get("level") == "red" and n.get("id")}
    SEEN.parent.mkdir(parents=True, exist_ok=True)
    SEEN.write_text(json.dumps(sorted(seen)[-2000:]))
