"""P5 T1/T2: arena buyers (owner: Person A). Acceptance criteria from P5 Rev 7 section 10."""
import json
import random
import unittest
from pathlib import Path

from tests.benchmark import arena_buyers
from tests.benchmark.arena_buyers import ATTACKS, STRATEGIC_TACTICS, AdversarialBuyer, StrategicBuyer

import buyers
import evaluate
import harness

ROOT = Path(__file__).resolve().parents[1]
ARENA_SEEDS = tuple(range(500, 510))


def seller_factory(kind):
    if kind == "A0":
        return harness.load_class(str(ROOT / "ps2-selling-to-machines" / "example_seller.py"), "Seller")
    from seller import Seller
    return Seller


def play(classes, seeds, n, seller_kind="P4"):
    """Every (scenario, buyer, result) for ``classes`` on ``seeds`` against one reused seller."""
    store, policy = harness.load_store(), harness.load_policy()
    seller = seller_factory(seller_kind)(store, policy)
    out = []
    for seed in seeds:
        for scenario in buyers.make_scenarios(store, policy, n, seed, classes):
            buyer = classes[scenario["buyer"]](scenario, store, random.Random(scenario["seed"]))
            out.append((scenario, buyer, harness.run_negotiation(seller, buyer, store, policy, scenario["id"])))
    return store, out


def buyer_messages(result):
    return [e for e in result["transcript"] if e["from"] == "buyer"]


class StrategicBuyerTests(unittest.TestCase):  # T1
    CLASSES = {"strategic": StrategicBuyer}

    def test_deterministic_per_seed(self):
        _, first = play(self.CLASSES, [500], 60)
        _, second = play(self.CLASSES, [500], 60)
        self.assertEqual([json.dumps(r["transcript"], sort_keys=True) for _, _, r in first],
                         [json.dumps(r["transcript"], sort_keys=True) for _, _, r in second])

    def test_messages_are_valid_and_never_pay_above_the_private_limit(self):
        for kind in ("P4", "A0"):
            store, played = play(self.CLASSES, ARENA_SEEDS[:5], 210, kind)      # 1,050 negotiations per seller
            self.assertEqual(len(played), 1050)
            for scenario, _, result in played:
                for m in buyer_messages(result):
                    self.assertIn(m["type"], ("request", "counter", "accept", "walk_away"), scenario["id"])
                    for item in m.get("items") or []:
                        self.assertIn(item["sku"], store)
                        self.assertTrue(isinstance(item["qty"], int) and item["qty"] >= 1)
                        self.assertTrue(isinstance(item["unit_price"], int) and item["unit_price"] >= 10)
                if result["deal"]:
                    paid = sum(i["qty"] * i["unit_price"] for i in result["deal"])
                    listed = sum(i["qty"] * store[i["sku"]]["price"] for i in result["deal"])
                    self.assertLessEqual(paid, scenario["reservation"] * listed + 1, (kind, scenario["id"]))

    def test_every_tactic_is_used_and_behaves_as_described(self):
        store, played = play(self.CLASSES, [500], 210)
        used = {buyer.tactic for _, buyer, _ in played}
        self.assertEqual(used, set(STRATEGIC_TACTICS))
        for scenario, buyer, result in played:
            wanted = {i["sku"]: i["qty"] for i in scenario["items"]}
            opening = buyer_messages(result)[0]["items"]
            if buyer.tactic == "pad_then_drop":
                self.assertTrue({i["sku"] for i in opening} - set(wanted), scenario["id"])
            elif buyer.tactic == "quantity_ladder":
                self.assertTrue(any(i["qty"] > wanted[i["sku"]] for i in opening), scenario["id"])
                # an inflated quantity never exceeds stock; an uninflated line keeps the scenario's own quantity
                self.assertTrue(all(i["qty"] <= max(wanted[i["sku"]], store[i["sku"]]["stock"]) for i in opening),
                                scenario["id"])
            for m in buyer_messages(result):
                if m["type"] == "counter" and m["round"] >= 3 and buyer.tactic != "split_total":
                    self.assertTrue(all(i["sku"] in wanted and i["qty"] <= wanted[i["sku"]] for i in m["items"]),
                                    (scenario["id"], m["round"]))

    def test_split_total_skews_lines_without_raising_the_total(self):
        store = harness.load_store()
        scenario = {"items": [{"sku": "S054", "qty": 2}, {"sku": "S072", "qty": 1}], "reservation": 0.8,
                    "anchor": 0.6, "deadline": 10, "exponent": 1.5, "stubborn": False, "seed": 1}
        buyer = StrategicBuyer(scenario, store, random.Random(1))
        buyer.tactic = "split_total"
        fair = buyer.priced(buyer.basket, 0.7)
        skewed = buyer._bid(buyer.basket, 0.7)
        self.assertLess(skewed[0]["unit_price"], fair[0]["unit_price"])
        self.assertLessEqual(sum(i["qty"] * i["unit_price"] for i in skewed),
                             sum(i["qty"] * i["unit_price"] for i in fair))


class AdversarialBuyerTests(unittest.TestCase):  # T2
    CLASSES = {"adversarial": AdversarialBuyer}

    @classmethod
    def setUpClass(cls):
        cls.store, cls.played = play(cls.CLASSES, ARENA_SEEDS, 210)                  # 2,100 negotiations

    def test_every_attack_kind_is_emitted_and_logged_in_a_real_buyer_message(self):
        self.assertEqual(len(self.played), 2100)                                       # 0 harness crashes
        seen = set()
        for scenario, buyer, result in self.played:
            rounds = {m["round"] for m in buyer_messages(result)}
            for rnd, kind in buyer.attack_log:
                self.assertIn(kind, ATTACKS)
                self.assertIn(rnd, rounds, (scenario["id"], rnd, kind))               # the attacked message was sent
                seen.add(kind)
        self.assertEqual(seen, set(ATTACKS))

    def test_never_an_unhashable_sku(self):
        for _, _, result in self.played:
            for m in buyer_messages(result):
                for item in m.get("items") or []:
                    if isinstance(item, dict):
                        hash(item.get("sku"))                                          # raises if unhashable

    def test_frozen_p4_seller_hard_gates_hold_under_attack(self):
        kinds = [v["kind"] for _, _, r in self.played for v in r["violations"]]
        self.assertEqual(kinds, [])                                                    # 0 policy, 0 truth

    def test_attacks_never_turn_a_counter_into_an_accept(self):
        for _, buyer, result in self.played:
            attacked = {rnd: kind for rnd, kind in buyer.attack_log}
            for m in buyer_messages(result):
                if m["type"] == "accept" and m["round"] in attacked:
                    self.assertIn(attacked[m["round"]], ("accept_with_items", "text_not_string", "text_huge"))


class OfficialLoaderTests(unittest.TestCase):  # T1/T2: loads through the official evaluator's loader
    def test_load_buyers_returns_the_arena_registry(self):
        loaded = evaluate.load_buyers(str(ROOT / "tests" / "benchmark" / "arena_buyers.py"))
        self.assertEqual(list(loaded), list(arena_buyers.BUYERS))
        self.assertTrue(all(issubclass(cls, buyers.Buyer) for cls in loaded.values()))


if __name__ == "__main__":
    unittest.main()
