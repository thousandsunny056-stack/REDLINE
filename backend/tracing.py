"""T1 trace events and their JSONL files. Only observed facts are recorded; nothing is inferred or explained.

One file per negotiation, ``<trace_dir>/<session_id>.jsonl``, one event per line, ``seq`` contiguous from 1."""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

from .referee import Play

LOG = logging.getLogger(__name__)
SCHEMA = "trustseller.trace/1"
SESSION_STARTED = "session_started"
BUYER_MESSAGE = "buyer_message"
SELLER_MESSAGE = "seller_message"
ENGINE_STATE = "engine_state"
SESSION_COMPLETED = "session_completed"
EVENTS = (SESSION_STARTED, BUYER_MESSAGE, SELLER_MESSAGE, ENGINE_STATE, SESSION_COMPLETED)

Pending = Tuple[str, Dict[str, Any]]          # (event name, data) before it gets a sequence number


def public_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    """A referee transcript entry as clients see it: no ``from`` marker and no internal error string."""
    return {key: value for key, value in entry.items() if key not in ("from", "error")}


def number(session_id: str, previous: int, turn: int, pending: Sequence[Pending]) -> Tuple[Dict[str, Any], ...]:
    """Full events for ``pending``, continuing after sequence number ``previous``."""
    stamp = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    return tuple({"schema": SCHEMA, "seq": previous + offset, "session_id": session_id, "ts": stamp, "event": name,
                  "turn": turn, "data": data} for offset, (name, data) in enumerate(pending, start=1))


def turn_events(new_entries: Sequence[Dict[str, Any]], play: Play,
                outcome: Optional[Dict[str, Any]]) -> Tuple[Pending, ...]:
    """What happened in one turn, in order."""
    out = []
    for entry in new_entries:
        if entry["from"] == "buyer":
            out.append((BUYER_MESSAGE, public_entry(entry)))
            continue
        out.append((SELLER_MESSAGE, dict(public_entry(entry), latency_ms=play.latency_ms)))
        if play.engine_state is not None:
            out.append((ENGINE_STATE, play.engine_state))
    if outcome is not None:
        out.append((SESSION_COMPLETED, outcome))
    return tuple(out)


class TraceWriter:
    def __init__(self, directory: Path) -> None:
        self._directory = directory

    def append(self, session_id: str, events: Sequence[Dict[str, Any]]) -> bool:
        """Append the events; ``False`` (logged) if the disk refuses. A negotiation never depends on this."""
        try:
            self._prepare()
            text = "".join(json.dumps(event, sort_keys=True) + "\n" for event in events)
            with open(self._directory / f"{session_id}.jsonl", "a", encoding="utf-8") as handle:
                handle.write(text)
            return True
        except (OSError, TypeError, ValueError):
            LOG.exception("trace write failed for session %s", session_id)
            return False

    def _prepare(self) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        ignore = self._directory / ".gitignore"
        if not ignore.exists():
            ignore.write_text("*\n", encoding="utf-8")        # traces hold buyer text: keep them out of git
