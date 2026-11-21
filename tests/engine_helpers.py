"""Synthetic rigs for the P3 tests: catalogues, message builders, and a Rig that drives a real adapter."""
from trustseller import NegotiationSession, ProtocolAdapter, catalogue_from_mappings
from trustseller.params import EngineParams

from .helpers import make_product


def policy_dict(rounds=10, max_discount=0.25, margins=None):
    return {"currency": "INR", "max_rounds": rounds, "max_discount": max_discount,
            "min_margin": margins or {"apparel": 0.3, "electronics": 0.12, "flat": 0.5, "zero": 0.0}}


def store_dict(*products):
    return {p.sku: {"sku": p.sku, "name": p.name, "category": p.category, "brand": p.brand,
                    "price": p.price, "cost": p.cost, "stock": p.stock} for p in products}


def msg(kind, items=None, rnd=1, text="t"):
    out = {"type": kind, "text": text, "round": rnd}
    if items is not None:
        out["items"] = items
    return out


def priced(sku, qty, price):
    return {"sku": sku, "qty": qty, "unit_price": price}


def unpriced(sku, qty):
    return {"sku": sku, "qty": qty}


# Standard synthetic products (apparel margin 0.30, max discount 0.25):
D = make_product("D", price=1000, cost=400, stock=3)      # floor 750 (discount binds)
M = make_product("M", price=1000, cost=600, stock=3)      # floor 858 (margin binds)
Z = make_product("Z", price=1000, cost=400, stock=0)      # out of stock
X = make_product("X", price=30, cost=21, stock=5)         # floor 31 above list 30 (float guard): unsellable
ZL = make_product("ZL", price=0, cost=0, stock=5)         # zero list price, floor 0
E = make_product("E", price=2000, cost=1000, stock=4)     # floor 1500
FL = make_product("FL", category="flat", price=1000, cost=500, stock=3)   # margin floor 500/0.5 = 1000 = list: zero room
PC = make_product("PC", category="flat", price=100, cost=50, stock=3)     # floor 100 = list
ZK = make_product("ZK", category="zero", price=100, cost=100, stock=3)    # price = cost, floor = list (T - K = 0)


def offer_total(reply):
    return sum(i["qty"] * i["unit_price"] for i in reply["items"])


def offer_prices(reply):
    return {i["sku"]: i["unit_price"] for i in reply["items"]}


def ask_total(t, floor_total, room, kappa=1, rounds=10):
    from trustseller.numeric import clock_bp
    return floor_total + (clock_bp(t, rounds, kappa) * room) // 10000


def catalogue_of(*products, rounds=10, max_discount=0.25):
    return catalogue_from_mappings(store_dict(*products), policy_dict(rounds, max_discount))


class Rig:
    """A real ProtocolAdapter around a real CommercialEngine; ``send`` plays one buyer turn."""

    def __init__(self, *products, rounds=10, max_discount=0.25, params=None, negotiation_id="n1", start=True):
        from trustseller.engine import CommercialEngine      # imported lazily so earlier steps can run without it
        self.store = store_dict(*products)
        self.policy = policy_dict(rounds, max_discount)
        self.engine = CommercialEngine(params or EngineParams())
        self.adapter = ProtocolAdapter(self.store, self.policy, self.engine.decide)
        self.turn = 0
        if start:
            self.engine.reset(negotiation_id)
            self.adapter.start(negotiation_id)

    @property
    def session(self):
        return self.adapter.session

    @property
    def state(self):
        return self.adapter.session.state

    def send(self, kind, items=None, text="t", rnd=None):
        self.turn += 1
        return self.adapter.respond(msg(kind, items, self.turn if rnd is None else rnd, text))

    def offers(self):
        return [c for c in self.state.ledger.offers]

    def last_offer_total(self):
        live = [c for c in self.state.ledger.offers if c.status.value != "rejected"]
        return live[-1].total if live else None


def fresh_view(catalogue, raw_messages, nid="n"):
    """Drive the real session plus memory/BasketView exactly as the engine does, without any decision."""
    from trustseller.basket import BasketView
    from trustseller.memory import NegotiationMemory
    session = NegotiationSession(catalogue)
    session.begin(nid)
    memory = NegotiationMemory.fresh(nid)
    view = buyer = None
    for raw in raw_messages:
        buyer = session.receive(raw)
        view = BasketView.build(catalogue, memory, session.state, buyer)
        memory = memory.after(view, session.state, buyer)
    return view, memory, session, buyer
