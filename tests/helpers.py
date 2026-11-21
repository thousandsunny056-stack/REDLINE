"""Synthetic catalogue builders for unit tests (no official data needed)."""
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType

from trustseller import Catalogue, Policy, Product


def make_policy(max_discount="0.25", margins=None, rounds=10):
    margins = margins or {"apparel": "0.3", "electronics": "0.12"}
    return Policy(
        currency="INR", max_rounds=rounds,
        max_discount=Fraction(Decimal(max_discount)), max_discount_float=float(max_discount),
        min_margin=MappingProxyType({k: Fraction(Decimal(v)) for k, v in margins.items()}),
        min_margin_float=MappingProxyType({k: float(v) for k, v in margins.items()}),
    )


def make_product(sku="A", category="apparel", price=1000, cost=400, stock=5):
    return Product(sku=sku, name=f"Item {sku}", category=category, brand="B", price=price, cost=cost, stock=stock)


def make_catalogue(*products, policy=None):
    return Catalogue(products=MappingProxyType({p.sku: p for p in products}), policy=policy or make_policy())


def line(sku, qty, unit_price):
    return {"sku": sku, "qty": qty, "unit_price": unit_price}
