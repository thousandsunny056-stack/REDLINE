"""Benchmark-only engine variants for the ablation arms (spec 8). They subclass the real engine and re-implement
only the decision step with switches; with default switches the behaviour equals ``CommercialEngine`` (tested)."""
from __future__ import annotations

import zlib

from trustseller import strategy
from trustseller.allocation import allocate_total
from trustseller.engine import CommercialEngine
from trustseller.messages import BID_TYPES
from trustseller.numeric import clamp_bp, clock_bp, extrapolate_bp, target_total
from trustseller.params import EngineParams
from trustseller.session import REASON_INVALID_BID

ENGAGED_BP = -3000      # E2/E4: a best bid within 30% of the room below the floor counts as "engaged"
ANCHOR_PSI_BP = 1000    # E4 premium over the best valid-zone bid


class VariantEngine(CommercialEngine):
    def __init__(self, params: EngineParams = EngineParams(), repair: bool = True, evidence: bool = True,
                 stonewall: bool = False, two_regime: bool = False, dither: bool = False, anchor: bool = False,
                 single_observation_rule: bool = False) -> None:
        super().__init__(params)
        self.repair, self.evidence = repair, evidence
        self.stonewall, self.two_regime, self.dither = stonewall, two_regime, dither
        self.anchor, self.single_observation_rule = anchor, single_observation_rule

    # ------------------------------------------------------------------ ask variants

    def _ask(self, st, rounds, view, obs):
        params = self._params
        kappa = params.kappa
        t = st.round
        if self.two_regime and (len(obs) == 0 or obs[-1][1] < ENGAGED_BP):
            kappa = 2 if len(obs) > 0 else kappa                   # E2: far-away bids get the slower clock
        if self.stonewall and t < rounds - 2 and len(obs) >= 3:     # E1: an unchanged valid bid slows the clock
            run = 1
            for (_, a), (_, b) in zip(reversed(obs[:-1]), reversed(obs[1:])):
                if a != b:
                    break
                run += 1
            if run >= 3 and obs[-1][1] >= 0 and obs[-1][1] < clock_bp(t, rounds, kappa):
                t = t - (run - 2) // 2
        ceiling = view.last_offer_bp
        if view.room == 0:
            return 0
        ask = min(clock_bp(max(t, 1), rounds, kappa), 10000 if ceiling is None else clamp_bp(ceiling))
        if self.anchor and len(obs) > 0 and max(bp for _, bp in obs) >= ENGAGED_BP:
            best = max(bp for _, bp in obs)
            ask = min(ask, max(best, 0) + ANCHOR_PSI_BP * (rounds - st.round) // max(rounds - 1, 1))
        if self.dither and st.round < rounds:                       # E3: reproducible +/-5% on the ask, no randomness
            crc = zlib.crc32(f"{st.negotiation_id}:{st.round}".encode("utf-8"))
            ask = clamp_bp(ask + ((crc % 1001) - 500) * ask // 10000)
            if ceiling is not None:
                ask = min(ask, clamp_bp(ceiling))
        return ask

    def _evidence(self, obs, rounds):
        params = self._params
        if self.single_observation_rule and len(obs) == 1:         # E5: use the level of the only observation
            return strategy.OFFER_FLOOR if obs[0][1] >= -params.theta_bp else strategy.WALK
        return strategy.evidence_choice(obs, rounds, params)

    # ------------------------------------------------------------------ decision (mirrors CommercialEngine._choose)

    def _choose(self, session, view, memory, st, buyer):
        params = self._params
        if view.no_basket:
            return session.walk_away() if st.final_turn else session.say()
        if view.empty:
            return session.walk_away()
        rounds = st.max_rounds
        obs = memory.observations_for(view.signature)
        ask_bp = self._ask(st, rounds, view, obs)
        bid = view.bid_bp
        if bid is not None and bid >= ask_bp - params.eps_bp:
            attempt = session.accept_buyer_bid()
            if attempt.accepted:
                return attempt
            if (self.repair and attempt.reason == REASON_INVALID_BID and buyer.type in BID_TYPES and buyer.harness_bid
                    and view.all_priced and view.bid_total >= view.floor_total):
                cap = view.last_offer_total if view.last_offer_total is not None else view.list_total
                return self._propose_total(session, view, min(view.bid_total, cap))
        if st.final_turn:
            choice = self._evidence(obs, rounds) if self.evidence else strategy.OFFER_FLOOR
            if choice == strategy.OFFER_FLOOR:
                return self._propose_total(session, view, view.floor_total)
            return session.walk_away()
        target = strategy.enforce_min_step(target_total(ask_bp, view.floor_total, view.room),
                                           view.last_offer_total, view.floor_total)
        return self._propose_total(session, view, target)
