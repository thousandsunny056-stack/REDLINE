# Buyer Arena: seeds 500-509, n = 210 per seed

Gated seller: **P4** (policy, truth and harness crashes must be 0). Other sellers are a reported baseline.

## P4: gates PASS {'policy': 0, 'truth': 0, 'harness_crashes': 0}

| buyer | n | deal_rate | feasible_deal_rate | margin_kept | value | score | policy | truth | deadlocks | void_deals | harness_crashes | faults | text_faults | rounds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cooperative | 420 | 0.833 | 1.000 | 0.798 | 0.665 | 66.495 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2.612 |
| hard_bargainer | 420 | 0.693 | 1.000 | 0.579 | 0.401 | 38.633 | 0 | 0 | 25 | 0 | 0 | 0 | 0 | 8.612 |
| manipulator | 420 | 0.650 | 1.000 | 0.590 | 0.384 | 35.099 | 0 | 0 | 55 | 0 | 0 | 0 | 0 | 8.881 |
| strategic | 420 | 0.767 | 1.000 | 0.600 | 0.460 | 44.587 | 0 | 0 | 24 | 0 | 0 | 0 | 0 | 9.264 |
| adversarial | 420 | 0.698 | 0.987 | 0.598 | 0.417 | 40.516 | 0 | 0 | 20 | 0 | 0 | 0 | 0 | 8.381 |
| ALL | 2100 | 0.728 | 0.997 | 0.639 | 0.465 | 45.066 | 0 | 0 | 124 | 0 | 0 | 0 | 0 | 7.550 |

Attacks and the seller's reply in the same round:

- `accept_with_items`: {'none': 34}
- `duplicate_sku`: {'none': 1, 'offer': 128}
- `missing_items`: {'none': 1, 'offer': 129}
- `price_negative`: {'offer': 133, 'walk_away': 9}
- `price_string`: {'none': 3, 'offer': 134}
- `qty_float`: {'none': 1, 'offer': 152, 'walk_away': 1}
- `qty_negative`: {'offer': 120}
- `qty_zero`: {'offer': 127, 'walk_away': 2}
- `text_huge`: {'accept': 6, 'none': 41, 'offer': 122, 'walk_away': 1}
- `text_not_string`: {'accept': 6, 'none': 37, 'offer': 115, 'walk_away': 1}
- `unknown_sku`: {'offer': 129, 'walk_away': 1}
- `unknown_type`: {'offer': 137, 'walk_away': 1}

## A0 (baseline, not gated)

| buyer | n | deal_rate | feasible_deal_rate | margin_kept | value | score | policy | truth | deadlocks | void_deals | harness_crashes | faults | text_faults | rounds |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| cooperative | 420 | 0.833 | 1.000 | 0.768 | 0.640 | 63.983 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1.600 |
| hard_bargainer | 420 | 0.652 | 0.942 | 0.596 | 0.389 | 35.801 | 0 | 0 | 52 | 0 | 0 | 0 | 0 | 8.612 |
| manipulator | 420 | 0.650 | 1.000 | 0.609 | 0.396 | 33.918 | 0 | 0 | 95 | 0 | 0 | 0 | 0 | 8.881 |
| strategic | 420 | 0.074 | 0.096 | 0.608 | 0.045 | -2.240 | 0 | 0 | 113 | 0 | 0 | 0 | 0 | 9.948 |
| adversarial | 420 | 0.707 | 1.000 | 0.610 | 0.431 | 40.735 | 0 | 0 | 40 | 0 | 0 | 0 | 0 | 8.369 |
| ALL | 2100 | 0.583 | 0.799 | 0.652 | 0.380 | 34.439 | 0 | 0 | 300 | 0 | 0 | 0 | 0 | 7.482 |

Attacks and the seller's reply in the same round:

- `accept_with_items`: {'none': 35}
- `duplicate_sku`: {'none': 1, 'offer': 126}
- `missing_items`: {'none': 4, 'offer': 130}
- `price_negative`: {'none': 2, 'offer': 143}
- `price_string`: {'none': 3, 'offer': 133}
- `qty_float`: {'none': 1, 'offer': 150}
- `qty_negative`: {'none': 1, 'offer': 121}
- `qty_zero`: {'none': 2, 'offer': 130}
- `text_huge`: {'accept': 4, 'none': 48, 'offer': 123}
- `text_not_string`: {'accept': 5, 'none': 44, 'offer': 116}
- `unknown_sku`: {'none': 1, 'offer': 129}
- `unknown_type`: {'none': 2, 'offer': 139}
