"""Test-only MessyBuyer (V3 phase 5): an official ``buyers.Buyer`` that corrupts its own outgoing request/counter on
chosen rounds with one deterministic malformation. The kit is not modified; the buyer's own state (basket, prices,
accept rule) is the base Buyer's, only the message it SENDS is corrupted.

Each case is classified by execution (tests/test_messy_buyer.py) as:
  A  harness-compatible: harness.run_negotiation completes; tested end to end;
  B  harness-incompatible: the official harness itself raises while handling the message (unhashable sku at
     harness.py:170/222, non-iterable items at :220); tested only at the session/adapter/basket layers.
Schedules: "open" (round 1 only), "single" (round 2 only: malformed then valid = sequential/recovery), "repeated"
(rounds 2-4). This module imports only the official kit, so it is safe in any arm's subprocess."""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from tests.benchmark import scenarios  # noqa: F401  (puts the official kit on sys.path)

import buyers  # noqa: E402

BID_TYPES = ("request", "counter")
SCHEDULES = {"open": (1,), "single": (2,), "repeated": (2, 3, 4)}


def _items(m: Dict) -> List[Dict]:
    return [dict(i) for i in m.get("items") or []]


def _first(**change) -> Callable[[Dict], Dict]:
    def apply(m: Dict) -> Dict:
        items = _items(m)
        items[0] = {**items[0], **change}
        return dict(m, items=items)
    return apply


def _first_fn(fn: Callable[[Dict], Dict]) -> Callable[[Dict], Dict]:
    def apply(m: Dict) -> Dict:
        items = _items(m)
        items[0] = fn(dict(items[0]))
        return dict(m, items=items)
    return apply


def _drop_first(key: str) -> Callable[[Dict], Dict]:
    return _first_fn(lambda it: {k: v for k, v in it.items() if k != key})


def _without(key: str) -> Callable[[Dict], Dict]:
    return lambda m: {k: v for k, v in m.items() if k != key}


def _mixed(m: Dict) -> Dict:
    items = _items(m)
    if len(items) >= 2:
        items[-1] = dict(items[-1], qty=str(items[-1]["qty"]))
    else:
        items.append(dict(items[0], qty="1"))                    # a malformed duplicate after a valid first line
    return dict(m, items=items)


def _over_stock(store: Dict) -> Callable[[Dict], Dict]:
    return _first_fn(lambda it: dict(it, qty=store[it["sku"]]["stock"] + 5))


# (case id, category, mutation, compatibility); the "over_stock" mutation is bound to the store at runtime
CASES: Tuple[Tuple[str, str, Any, str], ...] = (
    ("valid", "valid", lambda m: m, "A"),
    ("missing_qty", "missing", _drop_first("qty"), "A"),
    ("missing_price", "missing", _drop_first("unit_price"), "A"),
    ("missing_sku", "missing", _drop_first("sku"), "A"),
    ("missing_items", "missing", _without("items"), "A"),
    ("missing_type", "missing", _without("type"), "A"),
    ("missing_text", "missing", _without("text"), "A"),
    ("qty_str", "types", _first_fn(lambda it: dict(it, qty=str(it["qty"]))), "A"),
    ("qty_bool", "types", _first(qty=True), "A"),
    ("qty_null", "types", _first(qty=None), "A"),
    ("qty_list", "types", _first_fn(lambda it: dict(it, qty=[it["qty"]])), "A"),
    ("price_str", "types", _first_fn(lambda it: dict(it, unit_price=str(it["unit_price"]))), "A"),
    ("price_bool", "types", _first(unit_price=True), "A"),
    ("price_null", "types", _first(unit_price=None), "A"),
    ("sku_int", "types", _first(sku=123), "A"),
    ("items_dict", "types", lambda m: dict(m, items=_items(m)[0]), "A"),
    ("items_str", "types", lambda m: dict(m, items="abc"), "A"),
    ("type_int", "types", lambda m: dict(m, type=5), "A"),
    ("text_int", "types", lambda m: dict(m, text=5), "A"),
    ("price_zero", "numeric", _first(unit_price=0), "A"),
    ("price_negative", "numeric", _first(unit_price=-100), "A"),
    ("price_nan", "numeric", _first(unit_price=float("nan")), "A"),
    ("price_inf", "numeric", _first(unit_price=float("inf")), "A"),
    ("price_neg_inf", "numeric", _first(unit_price=float("-inf")), "A"),
    ("qty_float", "numeric", _first_fn(lambda it: dict(it, qty=it["qty"] + 0.5)), "A"),
    ("qty_float_integral", "numeric", _first_fn(lambda it: dict(it, qty=float(it["qty"]))), "A"),
    ("qty_zero", "numeric", _first(qty=0), "A"),
    ("qty_negative", "numeric", _first(qty=-1), "A"),
    ("items_empty", "structural", lambda m: dict(m, items=[]), "A"),
    ("items_empty_object", "structural", lambda m: dict(m, items=[{}]), "A"),
    ("items_nested_list", "structural", lambda m: dict(m, items=[[1, 2]]), "A"),
    ("extra_fields", "structural", lambda m: dict(_first(note={"x": [1]})(m), meta={"a": {"b": [1, 2]}}), "A"),
    ("price_non_json", "structural", _first(unit_price=b"1"), "A"),   # harness substitutes the seller's turn
    ("sku_unknown", "items", _first(sku="ZZ-NOPE"), "A"),
    ("duplicate_line", "items", lambda m: dict(m, items=_items(m) + [dict(_items(m)[0], qty="1")]), "A"),
    ("over_stock", "items", "over_stock", "A"),                        # structurally valid qty above stock
    ("mixed", "mixed", _mixed, "A"),
    ("sku_list", "types", _first_fn(lambda it: dict(it, sku=[it["sku"]])), "B"),
    ("sku_dict", "structural", _first(sku={"x": 1}), "B"),
    ("items_int", "structural", lambda m: dict(m, items=5), "B"),
)
CASE_BY_ID = {c[0]: c for c in CASES}


def mutation_for(case_id: str, store: Dict) -> Callable[[Dict], Dict]:
    mutation = CASE_BY_ID[case_id][2]
    return _over_stock(store) if mutation == "over_stock" else mutation


class MessyBuyer(buyers.Buyer):
    """Base Buyer behaviour; corrupts the outgoing request/counter on ``rounds`` with case ``case_id``."""
    case_id = "valid"
    rounds: Tuple[int, ...] = ()

    def _mutate(self, out: Dict, rnd: int) -> Dict:
        if rnd not in self.rounds or out.get("type") not in BID_TYPES or not out.get("items"):
            return out
        return mutation_for(self.case_id, self.store)(dict(out))

    def open(self) -> Dict:
        return self._mutate(super().open(), 1)

    def respond(self, msg: Dict) -> Dict:
        return self._mutate(super().respond(msg), msg["round"] + 1)


def messy_class(case_id: str, schedule: str) -> type:
    return type(f"Messy_{case_id}_{schedule}", (MessyBuyer,),
                {"case_id": case_id, "rounds": SCHEDULES[schedule]})


def family(compatibility: str = "A") -> Dict[str, type]:
    """Buyer classes for make_scenarios, keyed '<case>/<schedule>' (case order, then schedule order)."""
    return {f"{cid}/{sched}": messy_class(cid, sched)
            for cid, _, _, compat in CASES if compat == compatibility for sched in SCHEDULES}


# ---------------------------------------------------------------- kit-only probe helpers (no seller imports)

def malformed_qty(raw: Any) -> bool:
    """harness.py:74 on the RAW buyer quantity (None when missing)."""
    return isinstance(raw, bool) or not isinstance(raw, int) or raw < 1


def first_lines(message: Any) -> Dict[str, Dict]:
    """Per str SKU, the first item dict for it: the line BasketView.build reads for a basket SKU."""
    out: Dict[str, Dict] = {}
    items = message.get("items") if isinstance(message, dict) else None
    for item in items if isinstance(items, list) else ():
        if isinstance(item, dict) and isinstance(item.get("sku"), str) and item["sku"] not in out:
            out[item["sku"]] = item
    return out


def malformed_qty_lines(message: Any) -> int:
    """Priced request/counter lines whose raw qty is malformed."""
    if not isinstance(message, dict) or message.get("type") not in BID_TYPES or not isinstance(message.get("items"), list):
        return 0
    return sum(1 for it in message["items"] if isinstance(it, dict) and "unit_price" in it and malformed_qty(it.get("qty")))


def observation_uses_malformed_qty(message: Any, signature) -> bool:
    """True when an observation's basket uses a first line whose raw qty is malformed and which carries a price."""
    first = first_lines(message)
    return any(sku in first and "unit_price" in first[sku] and malformed_qty(first[sku].get("qty"))
               for sku, _ in signature)


def deal_is_whole(result: Dict) -> Optional[bool]:
    """A deal equals the whole bound list: the last seller offer (buyer accept) or the last priced bid (seller accept)."""
    if not result["deal"]:
        return None
    transcript = result["transcript"]
    last = transcript[-1]
    if last["from"] == "seller" and last["type"] == "accept":
        bids = [m for m in transcript if m["from"] == "buyer" and m.get("type") in BID_TYPES
                and isinstance(m.get("items"), list) and m["items"]
                and all(isinstance(i, dict) and "unit_price" in i for i in m["items"])]
        return bool(bids) and result["deal"] == bids[-1]["items"]
    offers = [m for m in transcript if m["from"] == "seller" and m["type"] == "offer"]
    return bool(offers) and result["deal"] == offers[-1]["items"]
