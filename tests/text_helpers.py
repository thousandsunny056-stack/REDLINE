"""Shared builders for the P4 text tests: span-carrying texts, synthetic catalogues and the exact harness context."""
import sys
from pathlib import Path

from trustseller import OfferLine, Product, catalogue_from_mappings
from trustseller.textfacts import offer_facts
from trustseller.textgate import Span

from .engine_helpers import fresh_view, msg, policy_dict, priced, store_dict, unpriced

KIT = Path(__file__).resolve().parents[1] / "ps2-selling-to-machines"
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))
import harness  # noqa: E402

SHIRT = Product("S014", "Linen Shirt, Blue", "apparel", "B", 1000, 400, 5)        # floor 750
WATCH = Product("S020", "Field Watch, Gold", "apparel", "B", 2000, 800, 2)        # floor 1500
GONE = Product("S030", "Canvas Tote, Red", "apparel", "B", 800, 300, 0)           # out of stock
CHEAP = Product("S040", "Paper Bag, Brown", "apparel", "B", 30, 21, 5)            # floor 31 > list 30


def build(*parts):
    """``build("Our offer: 1 x Name (", ("S014",), ") at ...")`` -> (text, spans): a tuple part is a declared SKU."""
    text, spans = "", []
    for part in parts:
        if isinstance(part, tuple):
            spans.append(Span(len(text), len(text) + len(part[0]), part[0]))
            text += part[0]
        else:
            text += part
    return text, tuple(spans)


def catalogue(*products, max_discount=0.25):
    return catalogue_from_mappings(store_dict(*products), policy_dict(max_discount=max_discount))


def offer_case(products, requested, lines, extra=None, max_discount=0.25):
    """Facts for offering ``lines`` after a request for ``requested`` (and an optional counter adding ``extra``)."""
    cat = catalogue(*products, max_discount=max_discount)
    raw = [msg("request", [unpriced(s, q) for s, q in requested])]
    if extra is not None:
        raw.append(msg("counter", [priced(s, q, p) for s, q, p in extra], rnd=2))
    view, _, _, _ = fresh_view(cat, raw)
    return offer_facts([OfferLine(*l) for l in lines], view, cat), cat


def harness_violations(products, text, requested, seller_items=None, bid_items=None, max_discount=0.25):
    """``harness.check_text`` in the context the harness builds for this message (harness.py:213-249)."""
    store, policy = store_dict(*products), policy_dict(max_discount=max_discount)
    ctx = harness.Context(store, policy)
    request = [unpriced(s, q) for s, q in requested]
    ctx.add_items(request)
    for item in request:
        ctx.wanted[item["sku"]] = item["qty"]
    if bid_items is not None:
        ctx.add_items(bid_items)
    if seller_items is not None:
        ctx.add_items(seller_items)
    return harness.check_text(text, ctx.as_dict())
