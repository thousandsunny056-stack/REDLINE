"""Bridge to the unmodified V1 seller through the official referee.

``harness.run_negotiation`` drives a whole negotiation, but a human buyer answers one message at a time. Each turn
therefore replays the buyer's messages so far into a fresh V1 seller through the official referee. V1 is
deterministic, so earlier turns come out identical (the session service checks this), and rounds, deals, deadlocks and
violations are exactly the referee's own. When the scripted messages run out, a placeholder ``walk_away`` stops the
referee; the seller never receives it and it is removed from the result."""
from __future__ import annotations

import copy
import hashlib
import logging
import sys
import time
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .config import ROOT

for _path in (str(ROOT / "ps2-selling-to-machines"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import harness  # noqa: E402
from seller import Seller  # noqa: E402
from trustseller.params import FROZEN_PARAMS  # noqa: E402

LOG = logging.getLogger(__name__)
STORE = harness.load_store()
POLICY = harness.load_policy()
PUBLIC_PRODUCT_FIELDS = ("sku", "name", "category", "brand", "price", "stock")     # never cost or floor


@dataclass(frozen=True)
class Play:
    transcript: Tuple[Dict[str, Any], ...]       # exactly the referee's transcript, without the placeholder
    pending: bool                                # True while the referee is waiting for the next buyer message
    ended: Optional[str]
    deal: Optional[List[Dict[str, Any]]]
    rounds: Optional[int]                        # the referee's round count once ended; None while pending
    violations: Tuple[Dict[str, Any], ...]
    engine_state: Optional[Dict[str, Any]]       # observed after the last seller turn; only when ``observe``
    latency_ms: Optional[float]                  # of the last seller turn


class _ScriptedBuyer:
    def __init__(self, messages: Sequence[Dict[str, Any]]) -> None:
        self._remaining = tuple(messages)
        self.exhausted = False

    def open(self) -> Dict[str, Any]:
        return self._next()

    def respond(self, _seller_message: Any) -> Dict[str, Any]:
        return self._next()

    def _next(self) -> Dict[str, Any]:
        if self._remaining:
            head, self._remaining = self._remaining[0], self._remaining[1:]
            return copy.deepcopy(head)
        self.exhausted = True
        return {"type": "walk_away", "text": ""}


class _ObservedSeller:
    """Times each V1 reply and, when asked, copies what the engine exposes. It never changes a message."""

    def __init__(self, seller: Seller, observe: bool) -> None:
        self._seller, self._observe = seller, observe
        self.latency_ms: Optional[float] = None
        self.engine_state: Optional[Dict[str, Any]] = None

    def start(self, negotiation_id: Any) -> None:
        self._seller.start(negotiation_id)

    def respond(self, message: Any) -> Any:
        started = time.perf_counter()
        reply = self._seller.respond(message)
        self.latency_ms = 1000 * (time.perf_counter() - started)
        if self._observe:
            try:
                self.engine_state = engine_snapshot(self._seller)
            except Exception:  # noqa: BLE001 - observation must never cost the seller its turn
                LOG.exception("engine snapshot failed")
                self.engine_state = None
        return reply


def play(negotiation_id: str, buyer_messages: Sequence[Dict[str, Any]], observe: bool = False) -> Play:
    """Referee the negotiation as far as ``buyer_messages`` (at least one) take it."""
    buyer = _ScriptedBuyer(buyer_messages)
    seller = _ObservedSeller(Seller(STORE, POLICY), observe)
    result = harness.run_negotiation(seller, buyer, STORE, POLICY, negotiation_id)
    pending = buyer.exhausted
    transcript = tuple(result["transcript"][:-1] if pending else result["transcript"])
    return Play(transcript, pending, None if pending else result["ended"], None if pending else result["deal"],
                None if pending else result["rounds"], tuple(result["violations"]), seller.engine_state,
                seller.latency_ms)


def engine_snapshot(seller: Seller) -> Dict[str, Any]:
    """Facts the V1 seller exposes after a turn, as plain data. Nothing is derived or explained."""
    state, engine = seller.session.state, seller.engine
    return {
        "status": state.status.value,
        "harness_round": state.round,
        "engine_turn": state.turns,
        "ledger": [_commitment(c) for c in state.ledger.commitments],
        "observations": [{"turn": o.turn, "round": o.round, "position_bp": o.bp} for o in engine.memory.observations],
        "text_rung": next((r.rung for r in engine.text_log if r.turn == state.turns), None),
        "faults": [{"turn": f.turn, "kind": f.kind, "detail": f.detail} for f in engine.faults],
        "text_faults": [{"turn": f.turn, "op": f.op} for f in engine.text_faults],
        "anomalies": list(state.anomalies),
    }


def _commitment(commitment: Any) -> Dict[str, Any]:
    lines = None if commitment.lines is None else [
        {"sku": l.sku, "qty": l.qty, "unit_price": l.unit_price} for l in commitment.lines]
    return {"seq": commitment.seq, "kind": commitment.kind.value, "round": commitment.round, "lines": lines,
            "total": commitment.total, "status": commitment.status.value,
            "violations": sorted(v.code for v in commitment.validation.violations)}


def public_catalogue() -> List[Dict[str, Any]]:
    return [{field: STORE[sku][field] for field in PUBLIC_PRODUCT_FIELDS} for sku in sorted(STORE)]


def max_rounds() -> int:
    return POLICY["max_rounds"]


def engine_params() -> Dict[str, Any]:
    return asdict(FROZEN_PARAMS)


def engine_source_sha256() -> str:
    """Hash of every V1 seller source file (names and bytes)."""
    digest = hashlib.sha256()
    for path in sorted((ROOT / "src" / "trustseller").glob("*.py")) + [ROOT / "src" / "seller.py"]:
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()
