"""Replay a recorded negotiation from its saved JSONL file. Reading only: no seller is ever created here."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from . import tracing
from .errors import ApiError
from .validation import check_session_id

MAX_TRACE_BYTES = 5_000_000
REQUIRED = ("schema", "seq", "session_id", "event", "turn", "data")


def load_replay(trace_dir: Path, session_id: str) -> Dict[str, Any]:
    check_session_id(session_id)
    events = _read(trace_dir, session_id)
    return {"session_id": session_id, "events": events, "summary": _summary(events)}


def _malformed(reason: str) -> ApiError:
    return ApiError(422, "malformed_trace", f"the saved trace cannot be replayed: {reason}")


def _missing() -> ApiError:
    return ApiError(404, "replay_not_found", "no saved trace for this session")


def _read(trace_dir: Path, session_id: str) -> List[Dict[str, Any]]:
    path = trace_dir / f"{session_id}.jsonl"
    try:
        if path.resolve().parent != trace_dir.resolve() or not path.is_file():
            raise _missing()
        if path.stat().st_size > MAX_TRACE_BYTES:
            raise _malformed("the file is too large")
        text = path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        raise _malformed("the file is not UTF-8") from None
    except OSError:
        raise _missing() from None
    events = [_event(line, number, session_id) for number, line in enumerate(text.splitlines(), start=1)]
    if not events:
        raise _malformed("the file is empty")
    return events


def _event(line: str, number: int, session_id: str) -> Dict[str, Any]:
    try:
        event = json.loads(line)
    except (ValueError, RecursionError):
        raise _malformed(f"line {number} is not valid JSON") from None
    if not isinstance(event, dict) or any(key not in event for key in REQUIRED):
        raise _malformed(f"line {number} is not a trace event")
    if event["schema"] != tracing.SCHEMA or event["event"] not in tracing.EVENTS:
        raise _malformed(f"line {number} has an unsupported schema or event type")
    if event["session_id"] != session_id or event["seq"] != number:
        raise _malformed(f"line {number} belongs to another session or is out of order")
    if not isinstance(event["data"], dict) or not isinstance(event["turn"], int):
        raise _malformed(f"line {number} has invalid data")
    return event


def _summary(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    outcome = next((e["data"] for e in reversed(events) if e["event"] == tracing.SESSION_COMPLETED), None)
    return {"status": "incomplete" if outcome is None else "completed",
            "turns": max(e["turn"] for e in events), "outcome": outcome}
