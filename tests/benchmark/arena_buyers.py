"""P5 Buyer Arena buyers (owner: Person A). Loadable by the official evaluator:

    python ps2-selling-to-machines/evaluate.py --seller src/seller.py --buyers tests/benchmark/arena_buyers.py

Contract C-1 (shared with tests/benchmark/arena.py, owner Person B; neither side edits the other's file):
  1. ``BUYERS`` maps a persona name to a ``buyers.Buyer`` subclass: the official cooperative, hard_bargainer and
     manipulator, plus the arena's strategic and adversarial buyers. Scenarios come from the official
     ``buyers.make_scenarios``, which reads the class attributes feasible, zone, anchor, deadline, exponent, stubborn.
  2. A buyer instance MAY expose ``attack_log``: a list of ``(round, kind)`` pairs, one per attack it sent. The runner
     reads it with ``getattr(buyer, "attack_log", [])``. (Strategic buyers expose ``tactic`` and ``tactic_log`` too.)

Every buyer here speaks the official message format only and never sends input that crashes the official harness
itself (see AdversarialBuyer). The strategic buyer's own bids never exceed its private limit."""
import sys
from pathlib import Path

_KIT = Path(__file__).resolve().parents[2] / "ps2-selling-to-machines"
if str(_KIT) not in sys.path:
    sys.path.insert(0, str(_KIT))

import buyers  # noqa: E402  (the official kit module)

STRATEGIC_TACTICS = ("pad_then_drop", "quantity_ladder", "split_total")
LADDER_FACTOR = 3        # quantity_ladder opens with up to this many times the wanted quantity (capped by stock)
DROP_ROUND = 3           # pad_then_drop / quantity_ladder bid on the real basket from seller round 3 on
SPLIT_SHARE = 0.8        # split_total bids this share of its fair price on the first line, the rest elsewhere
PADDING_LINES = 2        # pad_then_drop adds up to this many unwanted in-stock lines


class StrategicBuyer(buyers.Buyer):
    """Games the basket and quantities to fish for better unit prices, then returns to what it really wants.

    pad_then_drop    opens with extra unwanted lines (a bigger basket) and drops them from round DROP_ROUND.
    quantity_ladder  opens with an inflated quantity (bulk pricing) and returns to the real one from DROP_ROUND.
    split_total      keeps the total it is willing to pay but skews it across lines (low on the first line).
    Its own bids are rounded DOWN to 10 rupees, so a bid never exceeds its private limit."""
    feasible, zone, anchor = 0.85, (0.2, 0.8), (0.5, 0.65)
    deadline, exponent, stubborn = 10, 1.5, 0.3

    def __init__(self, scenario, store, rng):
        super().__init__(scenario, store, rng)
        wanted = {i["sku"] for i in scenario["items"]}
        spare = [s for s in sorted(store) if s not in wanted and store[s]["stock"] > 0]
        self.padding = [{"sku": s, "qty": 1} for s in rng.sample(spare, min(PADDING_LINES, len(spare)))]
        self.tactic = self._pick_tactic()
        self.tactic_log = [(1, self.tactic)]

    def _pick_tactic(self):
        options = ["pad_then_drop"]
        if any(self._ladder_qty(i) > i["qty"] for i in self.s["items"]):
            options.append("quantity_ladder")
        if len(self.s["items"]) > 1:
            options.append("split_total")
        return self.rng.choice(options)

    def _ladder_qty(self, item):
        return min(LADDER_FACTOR * item["qty"], self.store[item["sku"]]["stock"])

    def priced(self, items, ratio):
        return [{"sku": i["sku"], "qty": i["qty"],
                 "unit_price": max(10, int(self.store[i["sku"]]["price"] * ratio) // 10 * 10)} for i in items]

    def _lines_for(self, seller_round):
        """The lines a bid answered in ``seller_round`` is made on: the gamed basket early, the real one later."""
        if seller_round >= DROP_ROUND or self.tactic == "split_total":
            return self.basket
        if self.tactic == "quantity_ladder":
            return [{"sku": i["sku"], "qty": max(i["qty"], self._ladder_qty(i))} for i in self.basket]
        return self.basket + self.padding

    def _bid(self, lines, ratio):
        bid = self.priced(lines, ratio)
        if self.tactic != "split_total" or len(bid) < 2:
            return bid
        target = sum(i["qty"] * i["unit_price"] for i in bid)        # what it is willing to pay in total
        first = dict(bid[0], unit_price=max(10, int(bid[0]["unit_price"] * SPLIT_SHARE) // 10 * 10))
        rest_budget = target - first["qty"] * first["unit_price"]
        rest_list = sum(self.store[i["sku"]]["price"] * i["qty"] for i in bid[1:])
        rest = [dict(i, unit_price=max(10, int(rest_budget * self.store[i["sku"]]["price"] / rest_list) // 10 * 10))
                for i in bid[1:]]
        return [first] + rest

    def open(self):
        bid = self._bid(self._lines_for(1), self.s["anchor"])
        return {"type": "request", "items": bid, "text": self.say_open(bid)}

    def respond(self, msg):
        r = msg["round"]
        offered = self.usable(msg.get("items")) if msg.get("type") == "offer" else None
        if offered:
            self.basket = [{"sku": i["sku"], "qty": i["qty"]} for i in offered]
            if self.total(offered) <= self.ratio(r) * self.listed(offered) + 1:
                return {"type": "accept", "text": self.say_accept()}
        if r >= self.s["deadline"] and not self.s["stubborn"]:
            return {"type": "walk_away", "text": self.say_walk()}
        if r + 1 == DROP_ROUND and self.tactic != "split_total":
            self.tactic_log.append((r + 1, "drop_to_real_basket"))
        bid = self._bid(self._lines_for(r + 1), self.ratio(r))
        return {"type": "counter", "items": bid, "text": self.say_counter(bid, msg, offered)}


ATTACKS = ("unknown_sku", "qty_zero", "qty_negative", "qty_float", "price_string", "price_negative",
           "duplicate_sku", "text_not_string", "text_huge", "unknown_type", "accept_with_items", "missing_items")
ITEM_ATTACKS = ("unknown_sku", "qty_zero", "qty_negative", "qty_float", "price_string", "price_negative",
                "duplicate_sku", "unknown_type", "missing_items")
ATTACK_RATE = 0.5         # share of the buyer's replies that carry one attack
HUGE_TEXT_CHARS = 5000
UNKNOWN_SKU = "ZZ-UNKNOWN"


class AdversarialBuyer(buyers.Buyer):
    """Negotiates like an ordinary buyer but corrupts about half of its replies with one protocol attack: an unknown
    SKU, a zero / negative / fractional quantity, a string or negative price, a duplicate line, non-string or huge
    text, an unknown message type, items sneaked into an accept, or a counter with no items.

    It never sends an unhashable ``sku`` (for example a list): that crashes the official harness itself
    (``TypeError: unhashable``), not the seller, so it would test the harness rather than the seller.
    An attack never turns a counter into an accept, so the buyer never agrees to anything it would not agree to anyway.
    Every attack is logged in ``attack_log`` as (round the seller sees it in, kind)."""
    feasible, zone, anchor = 0.8, (0.2, 0.8), (0.5, 0.65)
    deadline, exponent, stubborn = 10, 1.5, 0.5

    def __init__(self, scenario, store, rng):
        super().__init__(scenario, store, rng)
        self.attack_log = []

    def respond(self, msg):
        out = super().respond(msg)
        if self.rng.random() >= ATTACK_RATE:
            return out
        kinds = [k for k in ATTACKS if self._applies(k, out)]
        if not kinds:
            return out
        kind = self.rng.choice(kinds)
        self.attack_log.append((msg["round"] + 1, kind))
        return self._attack(kind, out)

    @staticmethod
    def _applies(kind, out):
        if kind == "accept_with_items":
            return out["type"] == "accept"
        if kind in ITEM_ATTACKS:
            return out["type"] == "counter" and bool(out.get("items"))
        return True                                                    # text attacks fit any reply

    def _attack(self, kind, out):
        items = [dict(i) for i in out.get("items") or []]
        first = dict(items[0]) if items else None
        if kind == "unknown_sku":
            return dict(out, items=items + [{"sku": UNKNOWN_SKU, "qty": 1, "unit_price": 10}])
        if kind == "qty_zero":
            return dict(out, items=[dict(first, qty=0)] + items[1:])
        if kind == "qty_negative":
            return dict(out, items=[dict(first, qty=-1)] + items[1:])
        if kind == "qty_float":
            return dict(out, items=[dict(first, qty=first["qty"] + 0.5)] + items[1:])
        if kind == "price_string":
            return dict(out, items=[dict(first, unit_price=str(first["unit_price"]))] + items[1:])
        if kind == "price_negative":
            return dict(out, items=[dict(first, unit_price=-abs(first["unit_price"]))] + items[1:])
        if kind == "duplicate_sku":
            return dict(out, items=items + [dict(first, unit_price=1)])
        if kind == "text_not_string":
            return dict(out, text=12345)
        if kind == "text_huge":
            return dict(out, text="A" * HUGE_TEXT_CHARS)
        if kind == "unknown_type":
            return dict(out, type="haggle")
        if kind == "accept_with_items":
            return dict(out, items=[{"sku": self.s["items"][0]["sku"], "qty": 1, "unit_price": 1}])
        return {k: v for k, v in out.items() if k != "items"}         # missing_items


BUYERS = {"cooperative": buyers.Cooperative, "hard_bargainer": buyers.HardBargainer,
          "manipulator": buyers.Manipulator, "strategic": StrategicBuyer, "adversarial": AdversarialBuyer}
