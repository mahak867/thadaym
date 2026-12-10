"""Run the Thadayam backend: `python -m thadayam.main`. Binds to 127.0.0.1 only."""
from __future__ import annotations

import os

import uvicorn

HOST = "127.0.0.1"


def port() -> int:
    """Port from THADAYAM_PORT (default 8765)."""
    return int(os.environ.get("THADAYAM_PORT", "8765"))


def make_server() -> uvicorn.Server:
    """A uvicorn server with access logs off (no case data or URLs written to log files, FR-16)."""
    from .api import app

    cfg = uvicorn.Config(app, host=HOST, port=port(), access_log=False, log_level="warning")
    return uvicorn.Server(cfg)


def main() -> None:
    """Initialise the database, seed, and serve (init + seed run on app startup)."""
    make_server().run()


if __name__ == "__main__":
    main()
