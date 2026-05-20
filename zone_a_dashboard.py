"""Launcher for the FastAPI Zone A dashboard."""

from __future__ import annotations

import uvicorn

from zone_a_app import app


HOST = "127.0.0.1"
PORT = 8010


def main() -> None:
    uvicorn.run(app, host=HOST, port=PORT, reload=False)


if __name__ == "__main__":
    main()
