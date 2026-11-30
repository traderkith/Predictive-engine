"""Run the portal: python -m backend"""
import threading
import time
import webbrowser

import uvicorn

from .core import env

PORT = int(env("PORT", "8800") or 8800)


def _open_browser() -> None:
    time.sleep(2.5)
    webbrowser.open(f"http://localhost:{PORT}")


if __name__ == "__main__":
    if env("OPEN_BROWSER", "1") != "0":
        threading.Thread(target=_open_browser, daemon=True).start()
    print(f"\n  Oil geopolitics portal running at  http://localhost:{PORT}\n  Close this window (or press Ctrl+C) to stop it.\n")
    uvicorn.run("backend.app:app", host="127.0.0.1", port=PORT, log_level="warning")
