"""The local HTTP server: JSON API plus the static frontend directory. It binds to the loopback interface only."""
from __future__ import annotations

import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from .api import Api
from .config import ServerConfig
from .errors import ApiError, invalid
from .static import content_type, resolve_static

LOG = logging.getLogger(__name__)
LOOPBACK = "127.0.0.1"
ALLOWED_HOSTS = ("127.0.0.1", "localhost")       # refuses DNS-rebinding requests from other web pages
MAX_BODY = 64 * 1024
MAX_DRAIN = 1024 * 1024


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


class Handler(BaseHTTPRequestHandler):
    server_version = "TrustSeller"
    sys_version = ""
    timeout = 15                                  # seconds a stalled client may hold a thread

    def do_GET(self) -> None:  # noqa: N802
        self._dispatch()

    do_HEAD = do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_GET

    def _dispatch(self) -> None:
        try:
            raw = self._read_body()     # always consumed first: unread bytes would reset the connection
            self._check_host()
            path = urlsplit(self.path).path
            if path == "/api" or path.startswith("/api/"):
                body = self._parse_json(raw) if self.command == "POST" else None
                status, payload = self.server.api.handle(self.command, path, body)
                self._send_json(status, payload)
            else:
                self._send_static(path)
        except ApiError as error:
            self._send_error_json(error)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception:  # noqa: BLE001 - log the detail, tell the client nothing about it
            LOG.exception("unhandled error on %s %s", self.command, self.path[:200])
            self._send_error_json(ApiError(500, "internal_error", "the server could not process the request"))

    def _check_host(self) -> None:
        host = self.headers.get("Host", "").rsplit(":", 1)[0].lower()
        if host not in ALLOWED_HOSTS:
            raise ApiError(403, "forbidden_host", "use http://127.0.0.1 or http://localhost")

    def _read_body(self) -> Optional[bytes]:
        """The request body, ``None`` when no Content-Length was sent; refuses oversized bodies."""
        declared = self.headers.get("Content-Length")
        if declared is None:
            return None
        try:
            length = int(declared)
        except ValueError:
            raise invalid("a valid Content-Length is required") from None
        if length < 0:
            raise invalid("a valid Content-Length is required")
        if length > MAX_BODY:
            self.rfile.read(min(length, MAX_DRAIN))      # drain so the client can read the answer
            raise ApiError(413, "payload_too_large", f"the body may be at most {MAX_BODY} bytes")
        return self.rfile.read(length)

    def _parse_json(self, raw: Optional[bytes]) -> Any:
        if raw is None:
            raise invalid("a valid Content-Length is required")
        declared = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if declared != "application/json":               # also blocks cross-site form posts
            raise ApiError(415, "unsupported_media_type", "send Content-Type: application/json")
        if not raw:
            raise invalid("a JSON body is required (send {} when there are no fields)")
        try:
            return json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
        except (ValueError, RecursionError):
            raise ApiError(400, "invalid_json", "the body is not valid JSON") from None

    def _send_static(self, path: str) -> None:
        if self.command not in ("GET", "HEAD"):
            raise ApiError(405, "method_not_allowed", "static files accept GET and HEAD")
        found = resolve_static(self.server.api.config.static_dir, path)
        if found is None:
            raise ApiError(404, "not_found", "no such file")
        self._send(200, content_type(found), found.read_bytes())

    def _send_json(self, status: int, payload: Dict[str, Any]) -> None:
        self._send(status, "application/json; charset=utf-8", json.dumps(payload).encode("utf-8"))

    def _send_error_json(self, error: ApiError) -> None:
        self._send_json(error.status, {"ok": False, "error": {"code": error.code, "message": error.message}})

    def _send(self, status: int, kind: str, body: bytes) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - signature fixed by the base class
        if not self.server.quiet:
            super().log_message(format, *args)


class TrustSellerServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64      # the default of 5 resets connections when several arrive at once

    def __init__(self, config: ServerConfig, quiet: bool) -> None:
        self.api = Api(config)
        self.quiet = quiet
        super().__init__((LOOPBACK, config.port), Handler)


def build_server(config: ServerConfig, quiet: bool = False) -> TrustSellerServer:
    return TrustSellerServer(config, quiet)
