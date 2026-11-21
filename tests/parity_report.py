"""Print a floor-parity report against the official harness for every SKU (read-only).

    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src:ps2-selling-to-machines python3 -B tests/parity_report.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "ps2-selling-to-machines")]

import harness  # noqa: E402
from trustseller import floor_breakdown, load_catalogue  # noqa: E402


def main() -> int:
    cat, h_store, h_policy = load_catalogue(), harness.load_store(), harness.load_policy()
    versus_harness, exact_vs_float = [], []
    for sku, product in cat.products.items():
        b, theirs = floor_breakdown(product, cat.policy), harness.floor_price(h_store[sku], h_policy)
        if b.effective != theirs:
            versus_harness.append((sku, b.effective, theirs))
        if b.margin_exact != b.margin_float or b.discount_exact != b.discount_float:
            raw = product.cost / (1 - h_policy["min_margin"][product.category])
            exact_vs_float.append((sku, product, b, raw))

    print(f"SKUs compared: {len(cat.products)}")
    print(f"effective floor != harness.floor_price: {len(versus_harness)}")
    for sku, ours, theirs in versus_harness:
        print(f"  {sku}: ours {ours}, harness {theirs}")
    print(f"SKUs where exact ceiling != harness-style float ceiling: {len(exact_vs_float)}")
    for sku, p, b, raw in exact_vs_float:
        print(f"  {sku} ({p.category}, cost {p.cost}): exact margin floor {b.margin_exact}, "
              f"float cost/(1-m) = {raw!r} -> ceil {b.margin_float}; effective floor {b.effective} "
              f"(harness {harness.floor_price(h_store[sku], h_policy)})")
    return 1 if versus_harness else 0


if __name__ == "__main__":
    sys.exit(main())
