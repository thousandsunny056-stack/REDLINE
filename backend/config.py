"""Server configuration: immutable, built once from the command line."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PORT = 8765
DEFAULT_STATIC_DIR = ROOT / "frontend"
DEFAULT_TRACE_DIR = ROOT / "var" / "traces"
DEFAULT_MAX_SESSIONS = 500


@dataclass(frozen=True)
class ServerConfig:
    port: int = DEFAULT_PORT
    static_dir: Path = DEFAULT_STATIC_DIR
    trace_enabled: bool = False                  # T1 logging is OFF unless explicitly enabled
    trace_dir: Path = DEFAULT_TRACE_DIR
    max_sessions: int = DEFAULT_MAX_SESSIONS
    evidence_root: Path = ROOT
