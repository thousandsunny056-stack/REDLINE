"""Harness entry point: ``python evaluate.py --seller src/seller.py``.

``Seller(store, policy)`` is the interface the official harness expects (README, harness.py:212, 238). It wires the
P2 ProtocolAdapter to the P3 CommercialEngine and, by default, the P4 TextComposer (truthful, gated message text;
``composer=None`` gives exactly the P3 seller with empty text). ``harness.load_class`` puts this file's directory
(``src``) on ``sys.path`` so ``import trustseller`` resolves. One instance is reused across negotiations; each
``--workers`` worker builds its own, so no state is shared.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, Tuple

from trustseller import CommercialEngine, EngineParams, Fault, NegotiationSession, ProtocolAdapter
from trustseller.composer import TextComposer
from trustseller.engine import TextFault
from trustseller.params import FROZEN_PARAMS

_DEFAULT_COMPOSER = object()          # sentinel: build the standard TextComposer


class Seller:
    def __init__(self, store: Mapping[str, Any], policy: Mapping[str, Any],
                 params: Optional[EngineParams] = None, composer: Any = _DEFAULT_COMPOSER) -> None:
        if composer is _DEFAULT_COMPOSER:
            composer = TextComposer()
        self._engine = CommercialEngine(FROZEN_PARAMS if params is None else params, composer)
        self._adapter = ProtocolAdapter(store, policy, self._engine.decide)

    def start(self, negotiation_id: Any) -> None:
        self._engine.reset(negotiation_id)           # fresh buyer-derived memory, then a fresh P2 session
        self._adapter.start(negotiation_id)

    def respond(self, message: Any) -> Any:
        return self._adapter.respond(message)

    @property
    def engine(self) -> CommercialEngine:
        return self._engine

    @property
    def session(self) -> NegotiationSession:
        return self._adapter.session

    @property
    def faults(self) -> Tuple[Fault, ...]:
        return self._engine.faults

    @property
    def text_faults(self) -> Tuple[TextFault, ...]:
        return self._engine.text_faults


def build_seller(store: Mapping[str, Any], policy: Mapping[str, Any],
                 params: Optional[EngineParams] = None, composer: Any = _DEFAULT_COMPOSER) -> Seller:
    """Factory used by the benchmark to build a Seller with explicit parameters (and, optionally, no text)."""
    return Seller(store, policy, params, composer)
