"""Run the app on this computer and open it in the browser: python -m pricing_app"""
from __future__ import annotations

import os
import threading
import time
import urllib.request
import webbrowser

import uvicorn

PORT = int(os.environ.get("PORT", "8002"))
URL = f"http://localhost:{PORT}"


def _open_when_ready() -> None:
    for _ in range(60):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/healthz", timeout=2).close()
        except OSError:
            time.sleep(0.5)
        else:
            print(f"\n*** Ready: {URL} - keep this window open while you work ***\n", flush=True)
            webbrowser.open(URL)
            return


if __name__ == "__main__":
    threading.Thread(target=_open_when_ready, daemon=True).start()
    uvicorn.run("pricing_app.api:app", host="127.0.0.1", port=PORT, log_level="warning")
