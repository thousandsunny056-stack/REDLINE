"""V3 phase 5, Tolerant Parsing: malformed-quantity signal isolation (``EngineParams.tolerant_parsing``, default OFF).

With the flag ON, a priced line whose RAW buyer quantity (``item.get("qty")``, None when missing) is malformed under
the official checker's rule (harness.py:74) contributes no price signal. The reference for "no influence" is a TWIN
message identical except that the price is unusable ("abc"): every signal, history, extrapolation and reply must equal
the twin's. The effective quantity (V1's fallback), the basket, the P2 ledger and acceptance are unchanged."""
import copy
import dataclasses
import hashlib
import json
import random
import unittest

from trustseller import NegotiationSession
from trustseller.basket import BasketView, _malformed_qty
from trustseller.memory import NegotiationMemory
from trustseller.params import FROZEN_PARAMS, EngineParams
from trustseller.state import NegotiationStatus

from tests import golden
from tests.benchmark import scenarios  # noqa: F401  (puts the official kit on sys.path)
from tests.test_p4_preservation import differences

from .engine_helpers import D, E, M, Rig, catalogue_of, msg

import buyers  # noqa: E402
import evaluate  # noqa: E402
import harness  # noqa: E402

MISSING = object()
MALFORMED = (("missing", MISSING), ("none", None), ("str1", "1"), ("str2", "2"), ("float1", 1.0), ("float2.5", 2.5),
             ("true", True), ("false", False), ("zero", 0), ("negative", -1))
VALID = (("one", 1), ("two", 2), ("over_stock", 4))           # D has stock 3: 4 is structurally valid, over stock
ON = EngineParams(tolerant_parsing=True)
OFF = EngineParams()
EVIDENCE_SHA = "e0de4aa1c17e686d7753daffab2664f7c871ac12022a666eb99639e8aefa0692"


def line(sku, raw_qty, price):
    out = {"sku": sku, "unit_price": price}
    if raw_qty is not MISSING:
        out["qty"] = raw_qty
    return out


def view_after(cat, raw_messages, params):
    """The BasketView, memory and session after ``raw_messages``, built exactly as the engine builds them."""
    session = NegotiationSession(cat)
    session.begin("n")
    memory = NegotiationMemory.fresh("n")
    view = None
    for raw in raw_messages:
        buyer = session.receive(raw)
        view = BasketView.build(cat, memory, session.state, buyer, params.input_hygiene, params.tolerant_parsing)
        memory = memory.after(view, session.state, buyer)
    return view, memory, session


def signal(view):
    return view.signature, tuple(l.bid_price for l in view.lines), view.bid_bp, view.bid_total, view.all_priced


def play(params, messages, *products):
    rig = Rig(*(products or (D,)), params=params)
    replies = [rig.send(kind, items) for kind, items in messages]
    return replies, rig


class PredicateTests(unittest.TestCase):
    """The raw-quantity predicate equals the official checker's own classification (not itself)."""

    def setUp(self):
        self.store, self.policy = harness.load_store(), harness.load_policy()
        self.sku = next(s for s, r in sorted(self.store.items()) if r["stock"] == 3)

    def harness_malformed(self, raw):
        item = line(self.sku, raw, self.store[self.sku]["price"])
        return any(v["kind"] == "policy:malformed" for v in harness.check_items([item], self.store, self.policy))

    def test_matches_harness_for_every_value(self):
        for name, raw in MALFORMED + VALID:
            raw_seen = None if raw is MISSING else raw                  # what item.get("qty") returns
            self.assertEqual(_malformed_qty(raw_seen), self.harness_malformed(raw), name)
        self.assertTrue(all(_malformed_qty(None if r is MISSING else r) for _, r in MALFORMED))
        self.assertFalse(any(_malformed_qty(r) for _, r in VALID))

    def test_non_finite_and_odd_types_are_malformed(self):
        for raw in (float("nan"), float("inf"), float("-inf"), [], {}, "x", b"2"):
            self.assertTrue(_malformed_qty(raw), raw)
            self.assertTrue(self.harness_malformed(raw), raw)


class FlagTests(unittest.TestCase):
    def test_defaults_are_v1(self):
        self.assertFalse(EngineParams().tolerant_parsing)
        self.assertEqual((FROZEN_PARAMS.theta_bp, FROZEN_PARAMS.input_hygiene, FROZEN_PARAMS.tolerant_parsing),
                         (5000, False, False))

    def test_only_real_bools_are_accepted(self):
        for bad in ("yes", "True", "False", 1, 0, None, 1.0):
            with self.assertRaises(ValueError):
                EngineParams(tolerant_parsing=bad)

    def test_flags_are_independent(self):
        self.assertFalse(EngineParams(tolerant_parsing=True).input_hygiene)
        self.assertFalse(EngineParams(input_hygiene=True).tolerant_parsing)


class RawQuantityIsolationTests(unittest.TestCase):
    """Valid price, malformed RAW qty, after an unpriced request for qty 2 (V1 fallback = min(2, stock 3) = 2)."""

    def setUp(self):
        self.cat = catalogue_of(D, M, E)
        self.request = msg("request", [{"sku": "D", "qty": 2}])
        self.earlier = msg("counter", [{"sku": "D", "qty": 2, "unit_price": 790}], rnd=2)   # a valid observation

    def run_pair(self, raw, params):
        bad = [self.request, self.earlier, msg("counter", [line("D", raw, 800)], rnd=3)]
        twin = [self.request, self.earlier, msg("counter", [line("D", raw, "abc")], rnd=3)]
        return view_after(self.cat, bad, params), view_after(self.cat, twin, params)

    def test_signal_history_and_extrapolation_inputs_equal_the_twin(self):
        for name, raw in MALFORMED:
            (view, memory, _), (twin, twin_memory, _) = self.run_pair(raw, ON)
            self.assertTrue(_malformed_qty(None if raw is MISSING else raw), name)
            self.assertEqual(view.signature, (("D", 2),), name)                         # effective qty = fallback
            self.assertIsNone(view.lines[0].bid_price, name)
            self.assertEqual(signal(view), signal(twin), name)
            self.assertEqual(memory.observations, twin_memory.observations, name)
            self.assertEqual([(o.turn, o.round) for o in memory.observations], [(2, 2)], name)  # earlier kept only
            self.assertEqual(memory.observations_for(view.signature), twin_memory.observations_for(twin.signature))

    def test_flag_off_keeps_v1_behaviour(self):
        for name, raw in MALFORMED:
            (view, memory, _), _ = self.run_pair(raw, OFF)
            self.assertEqual(view.lines[0].bid_price, 800, name)                        # V1: price kept
            self.assertTrue(view.all_priced, name)
            self.assertEqual(len(memory.observations), 2, name)                         # V1 records it

    def test_valid_quantities_are_unchanged_by_the_flag(self):
        for name, raw in VALID:
            (on, on_memory, _), _ = self.run_pair(raw, ON)
            (off, off_memory, _), _ = self.run_pair(raw, OFF)
            self.assertEqual(signal(on), signal(off), name)
            self.assertEqual(on_memory.observations, off_memory.observations, name)

    def test_malformed_prices_with_valid_qty_are_unchanged_by_the_flag(self):
        for price in ("800", True, None, float("nan"), float("inf"), float("-inf"), [800], {"v": 800}):
            msgs = [self.request, msg("counter", [{"sku": "D", "qty": 2, "unit_price": price}], rnd=2)]
            on, on_memory, _ = view_after(self.cat, msgs, ON)
            off, off_memory, _ = view_after(self.cat, msgs, OFF)
            self.assertEqual(signal(on), signal(off), price)
            self.assertIsNone(on.lines[0].bid_price, price)                              # never coerced
            self.assertEqual(on_memory.observations, off_memory.observations)

    def test_engine_replies_equal_the_twin(self):
        for name, raw in MALFORMED:
            seq = [("request", [{"sku": "D", "qty": 2}]), ("counter", [line("D", raw, 800)]),
                   ("counter", [{"sku": "D", "qty": 2, "unit_price": 760}])]
            twin = [seq[0], ("counter", [line("D", raw, "abc")]), seq[2]]
            self.assertEqual(play(ON, seq)[0], play(ON, twin)[0], name)


class ExtrapolationTests(unittest.TestCase):
    """Final-turn evidence (strategy.evidence_choice) never sees a malformed-quantity price."""

    def sequence(self, final_price):
        seq = [("request", [{"sku": "D", "qty": 1}])] + [("counter", [{"sku": "D", "qty": 1, "unit_price": 700}])] * 8
        return seq + [("counter", [{"sku": "D", "qty": "1", "unit_price": final_price}])]   # round 10, malformed

    def test_final_turn_decision_equals_the_twin(self):
        on, on_rig = play(ON, self.sequence(100))
        twin, twin_rig = play(ON, self.sequence("abc"))
        self.assertEqual(on, twin)
        self.assertEqual(on_rig.engine.memory.observations, twin_rig.engine.memory.observations)
        self.assertEqual(on[-1]["type"], "offer")                     # flat -2000 evidence: offer the floor
        off, _ = play(OFF, self.sequence(100))
        self.assertEqual(off[-1]["type"], "walk_away")                # V1: the -26000 price drives the walk


class R3RegressionTests(unittest.TestCase):
    """Requested qty 2, then {"qty": "2", "unit_price": 990}: V1 repairs to 2 x 990 from a malformed line."""

    seq = [("request", [{"sku": "D", "qty": 2}]), ("counter", [{"sku": "D", "qty": "2", "unit_price": 990}])]
    twin = [seq[0], ("counter", [{"sku": "D", "qty": "2", "unit_price": "abc"}])]

    def test_flag_off_is_v1(self):
        replies, _ = play(OFF, self.seq)
        self.assertEqual(replies[1]["type"], "offer")
        self.assertEqual([(i["sku"], i["qty"], i["unit_price"]) for i in replies[1]["items"]], [("D", 2, 990)])

    def test_flag_on_cannot_be_driven_by_the_malformed_line(self):
        replies, rig = play(ON, self.seq)
        twin, _ = play(ON, self.twin)
        self.assertEqual(replies, twin)
        self.assertNotEqual([(i["qty"], i["unit_price"]) for i in replies[1]["items"]], [(2, 990)])
        bid = rig.state.ledger.latest_bid
        self.assertIsNone(bid.lines)                                  # all-or-nothing parse: no typed lines
        self.assertFalse(bid.validation.ok)                           # invalid audit record, kept
        self.assertNotEqual(replies[1]["type"], "accept")
        self.assertIs(rig.state.status, NegotiationStatus.ACTIVE)


class LedgerStateTests(unittest.TestCase):
    """Distinct states of a malformed-quantity bid, in both flag states."""

    def test_states(self):
        for params in (OFF, ON):
            raw = {"sku": "D", "qty": "2", "unit_price": 990}
            replies, rig = play(params, [("request", [{"sku": "D", "qty": 2}]), ("counter", [raw])])
            st = rig.state
            self.assertEqual(st.current.items, (raw,))                                  # raw message recorded
            bids = st.ledger.bids
            self.assertEqual(len(bids), 1)                                              # audit record exists
            self.assertFalse(bids[0].validation.ok)                                     # ... invalid, preserved
            self.assertIsNone(bids[0].lines)                                            # no valid parsed lines
            obs = rig.engine.memory.observations
            self.assertEqual(len(obs), 0 if params.tolerant_parsing else 1)             # no observation when ON
            self.assertNotEqual(replies[1]["type"], "accept")                           # no transaction
            self.assertIs(st.status, NegotiationStatus.ACTIVE)


class MixedMessageTests(unittest.TestCase):
    def setUp(self):
        self.cat = catalogue_of(D, M, E)

    def check(self, request, counter):
        msgs = [msg("request", request), msg("counter", counter, rnd=2)]
        return view_after(self.cat, msgs, ON), view_after(self.cat, msgs, OFF)

    def test_cases(self):
        req3 = [{"sku": s, "qty": 1} for s in ("D", "M", "E")]
        cases = {   # lines are sorted D, E, M
            "all valid": (req3, [{"sku": "D", "qty": 1, "unit_price": 800}, {"sku": "M", "qty": 1, "unit_price": 900},
                                 {"sku": "E", "qty": 1, "unit_price": 1800}], (800, 1800, 900), True),
            "all malformed": (req3, [line("D", "1", 800), line("M", None, 900), line("E", 1.5, 1800)],
                              (None, None, None), False),
            "1 valid + 1 malformed": (req3[:2], [{"sku": "D", "qty": 1, "unit_price": 800}, line("M", "1", 900)],
                                      (800, None), False),
            "several valid + 1 malformed": (req3, [{"sku": "D", "qty": 1, "unit_price": 800},
                                                   {"sku": "M", "qty": 1, "unit_price": 900}, line("E", True, 1800)],
                                            (800, None, 900), False),
            "1 valid + several malformed": (req3, [{"sku": "D", "qty": 1, "unit_price": 800}, line("M", 0, 900),
                                                   line("E", MISSING, 1800)], (800, None, None), False),
        }
        for name, (request, counter, prices_on, all_priced_on) in cases.items():
            (on, on_mem, on_session), (off, _, _) = self.check(request, counter)
            self.assertEqual(on.signature, off.signature, name)                          # basket unchanged
            self.assertEqual(tuple(l.bid_price for l in on.lines), prices_on, name)
            self.assertEqual(on.all_priced, all_priced_on, name)
            self.assertEqual(len(on_mem.observations), 1 if all_priced_on else 0, name)  # partial: never history
            bid = on_session.state.ledger.latest_bid
            self.assertEqual(bid.lines is None, not all_priced_on, name)                 # all-or-nothing parse
            self.assertEqual(bid.validation.ok, all_priced_on, name)

    def test_duplicate_unknown_and_missing_price(self):
        req = [{"sku": "D", "qty": 1}, {"sku": "M", "qty": 1}]
        (on, _, _), (off, _, _) = self.check(req, [{"sku": "D", "qty": 1, "unit_price": 800}, line("D", "1", 1),
                                                   {"sku": "M", "qty": 1, "unit_price": 900}])
        self.assertEqual(signal(on), signal(off))                     # first D line valid: first line wins in both
        (on, _, _), (off, _, _) = self.check(req, [line("D", "1", 800), {"sku": "D", "qty": 1, "unit_price": 790},
                                                   {"sku": "M", "qty": 1, "unit_price": 900}])
        self.assertEqual((on.lines[0].bid_price, off.lines[0].bid_price), (None, 800))   # first D line malformed
        (on, _, _), (off, _, _) = self.check(req, [{"sku": "D", "qty": 1, "unit_price": 800}, line("ZZ", "1", 5),
                                                   {"sku": "M", "qty": 1, "unit_price": 900}])
        self.assertEqual(signal(on), signal(off))                     # unknown SKU ignored in both
        (on, _, _), (off, _, _) = self.check(req, [{"sku": "D", "qty": "1", "unit_price": 800}, {"sku": "M", "qty": 1}])
        self.assertEqual((on.is_bid, off.is_bid, on.bid_bp, off.bid_bp), (False, False, None, None))  # missing price

    def test_mixed_bid_is_never_partially_accepted(self):
        for params in (OFF, ON):
            seq = [("request", [{"sku": "D", "qty": 1}, {"sku": "M", "qty": 1}]),
                   ("counter", [{"sku": "D", "qty": 1, "unit_price": 1000}, line("M", "1", 1000)])]
            replies, rig = play(params, seq, D, M)
            self.assertNotEqual(replies[1]["type"], "accept")
            self.assertIs(rig.state.status, NegotiationStatus.ACTIVE)


class SequenceTests(unittest.TestCase):
    def test_malformed_then_valid_then_completed_deal(self):
        seq = [("request", [{"sku": "D", "qty": 1}]), ("counter", [line("D", "1", 900)]),
               ("counter", [{"sku": "D", "qty": 1, "unit_price": 760}]),
               ("counter", [{"sku": "D", "qty": 1, "unit_price": 780}]),
               ("counter", [{"sku": "D", "qty": 1, "unit_price": 800}]),
               ("accept", None)]                                                          # buyer takes the offer
        twin = list(seq)
        twin[1] = ("counter", [line("D", "1", "abc")])
        # unit-test base (eps 300) and the shipped base (FROZEN_PARAMS, eps 4000)
        for base in (EngineParams(), FROZEN_PARAMS):
            on_params = dataclasses.replace(base, tolerant_parsing=True)
            on, on_rig = play(on_params, seq)
            tw, tw_rig = play(on_params, twin)
            self.assertEqual(on, tw, base)
            self.assertEqual(on_rig.engine.memory.observations, tw_rig.engine.memory.observations, base)
            self.assertIn(on_rig.state.status, (NegotiationStatus.DEAL_BUYER_ACCEPTED,           # completed deal
                                                NegotiationStatus.DEAL_SELLER_ACCEPTED), base)
            self.assertIs(on_rig.state.status, tw_rig.state.status, base)
            # seller commitments identical; buyer audit records keep their own raw P1 verdicts (the twin's raw
            # message also has a malformed price, so its record carries one more policy:malformed code)
            sellers = lambda rig: [r for r in golden.ledger_record(rig.state.ledger) if r[1] != "buyer_bid"]  # noqa
            self.assertEqual(sellers(on_rig), sellers(tw_rig), base)
            self.assertEqual(sorted(v.code for v in on_rig.state.ledger.bids[0].validation.violations),
                             ["policy:malformed"], base)
            off, off_rig = play(base, seq)
            self.assertNotEqual(off_rig.engine.memory.observations, on_rig.engine.memory.observations, base)
        # shipped base: V1's R3 repairs to the malformed 900 at round 2; with the flag ON it cannot
        off, _ = play(FROZEN_PARAMS, seq)
        on, _ = play(dataclasses.replace(FROZEN_PARAMS, tolerant_parsing=True), seq)
        self.assertEqual([(i["qty"], i["unit_price"]) for i in off[1]["items"]], [(1, 900)])
        self.assertNotEqual(off[1], on[1])

    def test_repeated_malformed_messages(self):
        bad = [line("D", "1", 990), line("D", 2.5, 980), line("D", None, 970), line("D", MISSING, 960),
               line("D", True, 950), line("D", 0, 940)]
        seq = [("request", [{"sku": "D", "qty": 1}])] + [("counter", [b]) for b in bad] + \
              [("counter", [{"sku": "D", "qty": 1, "unit_price": 800}])]
        twin = [seq[0]] + [("counter", [dict(b, unit_price="abc")]) for b in bad] + [seq[-1]]
        on, on_rig = play(ON, seq)
        tw, tw_rig = play(ON, twin)
        self.assertEqual(on, tw)
        self.assertEqual(on_rig.engine.memory.observations, tw_rig.engine.memory.observations)
        self.assertEqual(on_rig.engine.faults, ())


class FlagCombinationTests(unittest.TestCase):
    """hygiene x tolerant: each flag drops exactly its own lines."""

    def test_all_four_combinations(self):
        cat = catalogue_of(D, M, E)
        counter = [{"sku": "D", "qty": 0, "unit_price": 800},          # hygiene AND tolerant (int qty 0)
                   {"sku": "M", "qty": "1", "unit_price": 900},        # tolerant only (string qty)
                   {"sku": "E", "qty": 1, "unit_price": -5}]           # hygiene only (price <= 0)
        msgs = [msg("request", [{"sku": s, "qty": 1} for s in ("D", "M", "E")]), msg("counter", counter, rnd=2)]
        expected = {(False, False): (800, -5, 900), (True, False): (None, None, 900),
                    (False, True): (None, -5, None), (True, True): (None, None, None)}   # lines sorted D, E, M
        for (hyg, tol), prices in expected.items():
            view, _, _ = view_after(cat, msgs, EngineParams(input_hygiene=hyg, tolerant_parsing=tol))
            self.assertEqual(tuple(l.bid_price for l in view.lines), prices, (hyg, tol))


class CommercialConstraintTests(unittest.TestCase):
    def test_offers_stay_within_floor_list_and_stock(self):
        for name, raw in MALFORMED:
            seq = [("request", [{"sku": "D", "qty": 3}])] + [("counter", [line("D", raw, 1)])] * 9
            replies, rig = play(ON, seq)
            for reply in replies:
                for item in reply.get("items") or []:
                    self.assertTrue(750 <= item["unit_price"] <= 1000 and 1 <= item["qty"] <= D.stock, name)
            self.assertNotIn("accept", [r["type"] for r in replies], name)
            self.assertEqual(rig.engine.faults, (), name)


class DifferentialTests(unittest.TestCase):
    """Valid input: the flag changes nothing (golden fixture, default run, per-turn history and ledger)."""

    def test_golden_fixture_flag_on_reproduces_all_4200(self):
        from seller import Seller
        params = dataclasses.replace(FROZEN_PARAMS, tolerant_parsing=True)
        rows = json.loads(json.dumps(golden.record_all(lambda store, policy: Seller(store, policy, params, None))))
        fixture = golden.load_fixture()["families"]
        for family in ("official", "perturbed"):
            found = differences(fixture[family], rows[family], ignore_text=False)
            self.assertEqual(found[:3], [], f"{family}: {len(found)} differ")

    def test_default_run_log_is_byte_identical_off_and_on(self):
        from seller import Seller
        store, policy = harness.load_store(), harness.load_policy()
        scs = buyers.make_scenarios(store, policy, 210, 0, buyers.BUYERS)
        for params in (FROZEN_PARAMS, dataclasses.replace(FROZEN_PARAMS, tolerant_parsing=True)):
            seller_cls = type("S", (Seller,), {"__init__": lambda self, s, p, _p=params: Seller.__init__(self, s, p, _p)})
            results, transcripts, _ = evaluate.run(seller_cls, copy.deepcopy(scs), buyers.BUYERS, store, policy)
            text = "".join(json.dumps({**r, "transcript": t["transcript"]}, ensure_ascii=False) + "\n"
                           for r, t in zip(results, transcripts))
            self.assertEqual(hashlib.sha256(text.encode("utf-8")).hexdigest(), EVIDENCE_SHA, params)

    def test_history_and_ledger_identical_off_on_official_seeds(self):
        from seller import Seller
        store, policy = harness.load_store(), harness.load_policy()
        streams = []
        for params in (FROZEN_PARAMS, dataclasses.replace(FROZEN_PARAMS, tolerant_parsing=True)):
            seller, stream = Seller(store, policy, params), []
            recorder = golden.Recorder(seller)
            for seed in (0, 1):
                for sc in buyers.make_scenarios(store, policy, 210, seed, buyers.BUYERS):
                    bot = buyers.BUYERS[sc["buyer"]](sc, store, random.Random(sc["seed"]))
                    harness.run_negotiation(recorder, bot, store, policy, sc["id"])
                    stream.append((recorder.turns, golden.ledger_record(seller.session.state.ledger),
                                   [(o.turn, o.round, o.signature, o.bp) for o in seller.engine.memory.observations]))
            streams.append(stream)
        self.assertEqual(streams[0], streams[1])


if __name__ == "__main__":
    unittest.main()
