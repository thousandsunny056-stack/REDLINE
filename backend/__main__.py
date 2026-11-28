"""Start the server:  python3 -B -m backend [--port 8765] [--trace] [--trace-dir DIR] [--static-dir DIR]"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional, Sequence

from .config import DEFAULT_PORT, DEFAULT_STATIC_DIR, DEFAULT_TRACE_DIR, ServerConfig
from .server import LOOPBACK, build_server


def parse_args(argv: Optional[Sequence[str]] = None) -> ServerConfig:
    parser = argparse.ArgumentParser(prog="python3 -B -m backend", description="TrustSeller V2 local server")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="port on 127.0.0.1")
    parser.add_argument("--static-dir", type=Path, default=DEFAULT_STATIC_DIR, help="frontend directory to serve")
    parser.add_argument("--trace", action="store_true", help="record JSONL traces (off by default)")
    parser.add_argument("--trace-dir", type=Path, default=DEFAULT_TRACE_DIR, help="where traces are saved and read")
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    return ServerConfig(port=args.port, static_dir=args.static_dir.resolve(), trace_enabled=args.trace,
                        trace_dir=args.trace_dir.resolve())


def main(argv: Optional[Sequence[str]] = None) -> int:
    config = parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        server = build_server(config)
    except OSError as error:
        print(f"could not start on {LOOPBACK}:{config.port}: {error.strerror}", file=sys.stderr)
        return 1
    tracing = f"on ({config.trace_dir})" if config.trace_enabled else "off"
    print(f"TrustSeller V2 on http://{LOOPBACK}:{server.server_address[1]}/  tracing {tracing}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
