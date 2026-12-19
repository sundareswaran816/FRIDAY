"""Entry point: ``python -m friday`` or the ``friday`` console script."""

from __future__ import annotations

import argparse
import logging
import socket
import sys
import threading
import time
import webbrowser

from friday import __version__
from friday.config import ConfigError, _validate, load_config
from friday.server import create_app


def _port_in_use(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)
        return sock.connect_ex((host, port)) == 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="friday", description="Run F.R.I.D.A.Y., your local offline-first voice assistant."
    )
    parser.add_argument("--config", help="Path to friday.toml (default: config/friday.toml)")
    parser.add_argument("--host", help="Override bind host (loopback only)")
    parser.add_argument("--port", type=int, help="Override port")
    parser.add_argument("--no-browser", action="store_true", help="Don't open the HUD automatically")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s  %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        cfg = load_config(args.config)
        if args.host:
            cfg.server.host = args.host
        if args.port:
            cfg.server.port = args.port
        _validate(cfg)
    except ConfigError as exc:
        print(f"Config error: {exc}", file=sys.stderr)
        return 2

    if _port_in_use(cfg.server.host, cfg.server.port):
        print(
            f"Port {cfg.server.port} on {cfg.server.host} is already in use. "
            "Is another F.R.I.D.A.Y. running? Change [server].port in config/friday.toml "
            "or pass --port.",
            file=sys.stderr,
        )
        return 1

    try:
        import uvicorn
    except ImportError:
        print("uvicorn isn't installed. Run: uv sync --extra dev", file=sys.stderr)
        return 1

    app = create_app(cfg)
    url = f"http://{cfg.server.host}:{cfg.server.port}"
    print()
    print("  F.R.I.D.A.Y.  v" + __version__)
    print("  " + "-" * 46)
    print(f"  HUD      {url}")
    print(f"  Bind     {cfg.server.host}:{cfg.server.port} (loopback only)")
    print("  Offline  local brain, local ears, local voice, local data")
    print("  Stop     Ctrl+C")
    print()

    if cfg.server.open_browser and not args.no_browser:
        def _open() -> None:
            time.sleep(1.3)
            try:
                webbrowser.open(url)
            except Exception:
                pass

        threading.Thread(target=_open, name="friday-open-browser", daemon=True).start()

    uvicorn.run(app, host=cfg.server.host, port=int(cfg.server.port), log_level="warning", access_log=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
