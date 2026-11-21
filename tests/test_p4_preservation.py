"""P4 decision preservation (spec section 6, T19 = D1-D4, plus T11 and T21 checks on the same runs).

Every negotiation of both development families (2 x 2,100) is replayed through the real harness and evaluator and
compared turn by turn with the golden fixture recorded from the frozen P3 code: buyer message types and items, seller
message types and items, the full P2 ledger after every turn, the final ledger and status, the outcome, the deal and
the evaluator score. Only the seller text may differ, and only in D2."""
import json
import unittest

from trustseller import OfferLine, load_catalogue
from trustseller.composer import RUNG_EMPTY, TextComposer
from trustseller.textgate import GateResult

from tests import golden

TEXT = 4                                                     # index of the seller text in a fixture turn


def normalised(rows):
    return json.loads(json.dumps(rows))


def differences(expected_rows, actual_rows, ignore_text):
    """Every negotiation that differs, with the first differing field or turn."""
    out = []
    if set(expected_rows) != set(actual_rows):
        return [("keys", sorted(set(expected_rows) ^ set(actual_rows))[:5])]
    for key, expected in expected_rows.items():
        actual = actual_rows[key]
        final_e = {k: v for k, v in expected.items() if k != "turns"}
        final_a = {k: v for k, v in actual.items() if k != "turns"}
        if final_e != final_a:
            out.append((key, "final", final_e, final_a))
            continue
        if len(expected["turns"]) != len(actual["turns"]):
            out.append((key, "turn count", len(expected["turns"]), len(actual["turns"])))
            continue
        for index, (e, a) in enumerate(zip(expected["turns"], actual["turns"])):
            if ignore_text:
                e, a = e[:TEXT] + e[TEXT + 1:], a[:TEXT] + a[TEXT + 1:]
            if e != a:
                out.append((key, index, e, a))
                break
    return out


class RaisingComposer:
    """D3: a composer that fails on every call."""

    def _fail(self, *args, **kwargs):
        raise RuntimeError("injected composer failure")

    offer = accept = walk_away = unavailable = ask_for_basket = _fail


def reject_everything(text, spans, facts):
    return GateResult(False, ("forced-reject",))


class ComparatorSelfTests(unittest.TestCase):
    """The differential comparison must detect every kind of change it guards against."""

    def test_detects_changes_to_items_ledger_type_outcome_score_and_text(self):
        fixture = golden.load_fixture()["families"]["official"]
        key = next(k for k, r in fixture.items() if len(r["turns"]) > 1)
        base = {key: fixture[key]}
        mutations = {
            "items": lambda r: r["turns"][0][3].__setitem__(0, [r["turns"][0][3][0][0], 1, 1]),
            "ledger digest": lambda r: r["turns"][1].__setitem__(5, "0" * 24),
            "type": lambda r: r["turns"][0].__setitem__(2, "walk_away"),
            "score": lambda r: r.__setitem__("score", r["score"] + 1e-12),
            "deal": lambda r: r.__setitem__("deal", None),
            "final ledger": lambda r: r["ledger"].append([99]),
        }
        for label, mutate in mutations.items():
            changed = json.loads(json.dumps(base))
            mutate(changed[key])
            self.assertTrue(differences(base, changed, ignore_text=True), label)
            self.assertTrue(differences(base, changed, ignore_text=False), label)
        text_only = json.loads(json.dumps(base))
        text_only[key]["turns"][0][TEXT] = "changed"
        self.assertEqual(differences(base, text_only, ignore_text=True), [])
        self.assertTrue(differences(base, text_only, ignore_text=False))
        self.assertTrue(differences(base, {}, ignore_text=True))


class DecisionPreservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from seller import Seller
        cls.Seller = Seller
        cls.golden = golden.load_fixture()["families"]
        cls.catalogue = load_catalogue()

    def replay(self, composer_factory):
        sellers = []

        def factory(store, policy):
            seller = self.Seller(store, policy, None, composer_factory())
            sellers.append(seller)
            return seller

        return normalised(golden.record_all(factory)), sellers

    def assert_identical(self, rows, ignore_text):
        for family in ("official", "perturbed"):
            found = differences(self.golden[family], rows[family], ignore_text)
            self.assertEqual(found[:3], [], f"{family}: {len(found)} negotiations differ from frozen P3")

    def test_d1_no_composer_reproduces_frozen_p3_exactly(self):
        rows, sellers = self.replay(lambda: None)
        self.assert_identical(rows, ignore_text=False)
        for seller in sellers:
            self.assertEqual((seller.faults, seller.text_faults, seller.engine.text_log), ((), (), ()))

    def test_d2_default_composer_changes_only_the_text(self):
        rows, sellers = self.replay(TextComposer)
        self.assert_identical(rows, ignore_text=True)
        messages = 0
        for family in ("official", "perturbed"):
            for key, row in rows[family].items():
                self.assertEqual((row["policy"], row["truth"], row["violations"]), (0, 0, []), key)   # T21
                for turn in row["turns"]:
                    self.assertTrue(turn[TEXT], (key, turn))                       # every message carries text
                    messages += 1
                self.check_accept_text(key, row)
        for seller in sellers:
            self.assertEqual(seller.faults, ())                                    # 0 engine faults (T21)
            self.assertEqual(seller.text_faults, ())                               # 0 text faults (stop condition)
            self.assertEqual(len(seller.engine.text_log), sum(len(r["turns"]) for r in rows[
                "official" if seller is sellers[0] else "perturbed"].values()))
        self.assertGreater(messages, 8000)

    def check_accept_text(self, key, row):  # T11 (integration): the text is built from exactly the bid the harness binds
        if row["status"] != "deal_seller_accepted":
            return
        last = row["turns"][-1]
        self.assertEqual(last[2], "accept", key)
        bid = tuple(OfferLine(s, q, p) for s, q, p in row["deal"])                 # harness last_bid = the deal
        self.assertEqual(last[TEXT], TextComposer().accept(bid, self.catalogue).message_text, key)
        self.assertTrue(last[TEXT].startswith("Agreed"), key)

    def test_d3_a_composer_that_always_raises_preserves_every_decision(self):
        rows, sellers = self.replay(RaisingComposer)
        self.assert_identical(rows, ignore_text=False)                             # texts are all "" as in P3
        for family, seller in zip(("official", "perturbed"), sellers):
            turns = sum(len(r["turns"]) for r in rows[family].values())
            self.assertEqual(len(seller.text_faults), turns)
            self.assertTrue(all(f.reasons_by_rung == (("exception", ("RuntimeError",)),) for f in seller.text_faults))
            self.assertEqual(seller.faults, ())

    def test_d4_a_gate_that_rejects_every_rung_preserves_every_decision(self):
        rows, sellers = self.replay(lambda: TextComposer(reject_everything))
        self.assert_identical(rows, ignore_text=False)
        for family, seller in zip(("official", "perturbed"), sellers):
            turns = sum(len(r["turns"]) for r in rows[family].values())
            self.assertEqual(len(seller.text_faults), turns)                       # +1 per message
            self.assertTrue(all(r.rung == RUNG_EMPTY for r in seller.engine.text_log))
            self.assertEqual(seller.faults, ())


if __name__ == "__main__":
    unittest.main()
