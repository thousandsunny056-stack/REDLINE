"""The six endpoints, independent of HTTP: ``handle(method, path, body) -> (status, payload)``."""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, Tuple

from . import referee
from .config import ServerConfig
from .errors import ApiError
from .metrics import build_metrics
from .replay import load_replay
from .sessions import SessionService
from .tracing import public_entry
from .validation import check_session_id, validate_start, validate_turn

Reply = Tuple[int, Dict[str, Any]]


class Api:
    def __init__(self, config: ServerConfig) -> None:
        self.config = config
        self.sessions = SessionService(config)
        self._routes: Tuple[Tuple[str, Any, Callable[..., Reply]], ...] = (
            ("GET", re.compile(r"/api/health"), self._health),
            ("GET", re.compile(r"/api/metrics"), self._metrics),
            ("POST", re.compile(r"/api/start"), self._start),
            ("POST", re.compile(r"/api/turn"), self._turn),
            ("GET", re.compile(r"/api/trace/([^/]+)"), self._trace),
            ("GET", re.compile(r"/api/replay/([^/]+)"), self._replay),
        )

    def handle(self, method: str, path: str, body: Any = None) -> Reply:
        for allowed, pattern, action in self._routes:
            found = pattern.fullmatch(path)
            if found is None:
                continue
            if method != allowed:
                raise ApiError(405, "method_not_allowed", f"use {allowed} for this endpoint")
            status, payload = action(*found.groups()) if method == "GET" else action(body)
            return status, dict(payload, ok=True)
        raise ApiError(404, "not_found", "no such endpoint")

    def _health(self) -> Reply:
        return 200, {"status": "ok", "engine": "V1", "params": referee.engine_params(),
                     "engine_source_sha256": referee.engine_source_sha256(),
                     "trace_enabled": self.sessions.tracing, "sessions": self.sessions.count(),
                     "frontend_present": self.config.static_dir.is_dir()}

    def _metrics(self) -> Reply:
        return 200, build_metrics(self.config.evidence_root)

    def _start(self, body: Any) -> Reply:
        validate_start(body)
        session = self.sessions.start()
        return 201, {"session_id": session.session_id, "status": session.status,
                     "max_rounds": referee.max_rounds(), "trace_enabled": self.sessions.tracing,
                     "catalogue": referee.public_catalogue()}

    def _turn(self, body: Any) -> Reply:
        session_id, message = validate_turn(body)
        result = self.sessions.turn(session_id, message)
        entries = {e["from"]: public_entry(e) for e in result.new_entries}
        session = result.session
        return 200, {"session_id": session_id, "turn": session.turns, "status": session.status,
                     "buyer": entries.get("buyer"), "seller": entries.get("seller"), "outcome": session.outcome}

    def _trace(self, session_id: str) -> Reply:
        check_session_id(session_id)
        if not self.sessions.tracing:
            raise ApiError(409, "trace_disabled", "tracing is off; start the server with --trace")
        session = self.sessions.get(session_id)
        return 200, {"session_id": session_id, "status": session.status, "events": list(session.events),
                     "write_errors": session.trace_write_errors}

    def _replay(self, session_id: str) -> Reply:
        return 200, load_replay(self.config.trace_dir, session_id)
