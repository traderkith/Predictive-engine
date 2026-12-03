"""Telegram phone alerts: what gets sent, and the test-message button."""
from fastapi.testclient import TestClient

from backend import app as appmod
from backend import phone


def test_pick_news_only_fresh_confirmed_red():
    now = 1_000_000.0
    items = [
        {"id": "a", "level": "red", "also": 3, "time": now - 600, "title": "A"},
        {"id": "b", "level": "red", "also": 1, "time": now - 600, "title": "B"},       # one source only
        {"id": "c", "level": "orange", "also": 5, "time": now - 600, "title": "C"},    # not red
        {"id": "d", "level": "red", "also": 4, "time": now - 5 * 3600, "title": "D"},  # too old
        {"id": "e", "level": "red", "also": 2, "time": now - 60, "title": "E"},
        {"id": "f", "level": "red", "also": 9, "time": now - 60, "title": "F"},        # already sent
    ]
    picked = phone.pick_news(items, {"f"}, now)
    assert [n["id"] for n in picked] == ["a", "e"]


def test_pick_news_caps_the_count():
    now = 1_000_000.0
    items = [{"id": str(i), "level": "red", "also": 2, "time": now} for i in range(10)]
    assert len(phone.pick_news(items, set(), now)) == phone.MAX_PER_CHECK


def test_send_does_nothing_without_keys(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert phone.send("hi") is False


def test_test_button_finds_chat_and_sends(monkeypatch, tmp_path):
    calls = []

    def fake_call(method, **params):
        calls.append((method, params))
        if method == "getUpdates":
            return {"ok": True, "result": [{"message": {"chat": {"id": 4242}, "text": "/start"}}]}
        return {"ok": True}

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.setattr(phone, "_call", fake_call)
    saved = {}
    monkeypatch.setattr(appmod, "write_env", lambda updates, path=None: saved.update(updates))
    r = TestClient(appmod.app).post("/api/phone-test")
    assert r.status_code == 200, r.text
    assert saved == {"TELEGRAM_CHAT_ID": "4242"}
    assert calls[-1][0] == "sendMessage" and calls[-1][1]["chat_id"] == "4242"
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)


def test_test_button_asks_to_press_start(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    monkeypatch.setattr(phone, "_call", lambda method, **p: {"ok": True, "result": []})
    r = TestClient(appmod.app).post("/api/phone-test")
    assert r.status_code == 400 and "Start" in r.json()["detail"]
