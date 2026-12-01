"""CLI entry point for the mouldrisk HTTP server."""

from __future__ import annotations

import argparse
import sys
from typing import Sequence

from mouldrisk import __version__
from mouldrisk.server import create_server
from mouldrisk.store import Store


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mouldrisk",
        description="Room-level condensation and mould risk dashboard server.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host interface to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8099,
        help="TCP port to listen on (default: 8099)",
    )
    parser.add_argument(
        "--db",
        default=".var/mouldrisk.db",
        help="Path to SQLite database file (default: .var/mouldrisk.db)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = Store(args.db)
    server = create_server(host=args.host, port=args.port, store=store)
    host, port = server.server_address[:2]
    print(f"mouldrisk {__version__} listening on http://{host}:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down mouldrisk server.", flush=True)
    finally:
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
