"""Desktop launcher: runs the backend in a thread and opens it in a native window.

Uses pywebview when installed; otherwise prints the URL so it can be opened in a browser.
The server only listens on 127.0.0.1.
"""
from __future__ import annotations

import sys
import threading
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "backend"))

from thadayam import main as backend  # noqa: E402


def wait_until_up(url: str, timeout: float = 30.0) -> bool:
    """Poll the health endpoint until the server answers."""
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(url + "/api/system/health", timeout=1):
                return True
        except OSError:
            time.sleep(0.3)
    return False


def run() -> None:
    """Start the backend thread, then show the window (or print the URL)."""
    server = backend.make_server()
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://{backend.HOST}:{backend.port()}"
    if not wait_until_up(url):
        print("Backend did not start; check that PostgreSQL is running.", file=sys.stderr)
        sys.exit(1)
    try:
        import webview  # type: ignore
    except ImportError:
        print(f"pywebview is not installed. Open {url} in a browser. Press Ctrl+C to stop.")
        try:
            while thread.is_alive():
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    else:
        webview.create_window("Thadayam", url, width=1360, height=860)
        webview.start()
    server.should_exit = True
    thread.join(timeout=5)


if __name__ == "__main__":
    run()
