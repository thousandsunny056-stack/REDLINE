"""Allocation tests (A-series, Z12). The guarantee rests on the proof in the specification (5.4); these tests
compare against exhaustive oracles over every target and guard regressions."""
import bisect
import itertools
import random
import time
import unittest

from trustseller import floor_price, load_catalogue, validate_offer
from trustseller.allocation import AllocLine, allocate_total, allocate_total_stats


def L(sku, qty, floor, top):
    return AllocLine(sku, qty, floor, top)


def totals(lines):
    return sum(line.qty * line.unit_price for line in lines)


def bounds_ok(alloc, spec):
    by = {s.sku: s for s in spec}
    return all(by[a.sku].floor <= a.unit_price <= by[a.sku].list_price and a.qty == by[a.sku].qty for a in alloc)


def representable_totals(spec):
    """Every total F + sum(q_i e_i), 0 <= e_i <= R_i, by full enumeration (small rooms only)."""
    floor_total = sum(s.qty * s.floor for s in spec)
    out = {floor_total + sum(s.qty * e for s, e in zip(spec, es))
           for es in itertools.product(*[range(s.list_price - s.floor + 1) for s in spec])}
    return sorted(out)


def best_below(sorted_totals, x):
    return sorted_totals[bisect.bisect_right(sorted_totals, x) - 1]


def enumeration_oracle(spec, x):
    """Largest representable total <= x: enumerate all but the last line, closed form for the last."""
    spec = sorted(spec, key=lambda s: s.sku)
    floor_total = sum(s.qty * s.floor for s in spec)
    need = x - floor_total
    last = spec[-1]
    best = 0
    for es in itertools.product(*[range(s.list_price - s.floor + 1) for s in spec[:-1]]):
        part = sum(s.qty * e for s, e in zip(spec[:-1], es))
        if part > need:
            continue
        best = max(best, part + last.qty * min(last.list_price - last.floor, (need - part) // last.qty))
    return floor_total + best


def check_every_target(testcase, spec):
    reps = representable_totals(spec)
    floor_total, list_total = reps[0], reps[-1]
    for x in range(floor_total, list_total + 1):
        alloc, stats = allocate_total_stats(spec, x)
        testcase.assertEqual(totals(alloc), best_below(reps, x), (spec, x))
        testcase.assertTrue(bounds_ok(alloc, spec), (spec, x))
        testcase.assertEqual(stats.exact, totals(alloc) == x)


class ExhaustiveOracleTests(unittest.TestCase):
    def test_a1_adversarial_families_every_integer_total(self):
        families = [
            [L("A", 39, 0, 9), L("B", 37, 0, 9), L("C", 38, 0, 9)],
            [L("A", 1, 0, 12), L("B", 50, 0, 12), L("C", 49, 0, 12)],
            [L("A", 2, 0, 10), L("B", 4, 0, 10), L("C", 6, 0, 10)],
            [L("A", 25, 0, 11), L("B", 11, 0, 11)],
            [L("A", 39, 0, 10), L("B", 1, 0, 10)],
            [L("A", 39, 0, 7), L("B", 38, 0, 7), L("C", 37, 0, 7), L("D", 36, 0, 7)],
        ]
        rng = random.Random(11)
        quantities = [1, 2, 3, 4, 5, 7, 11, 13, 25, 31, 36, 37, 38, 39, 40, 50]
        for _ in range(300):
            n = rng.randint(2, 4)
            spec = []
            for i in range(n):
                floor = rng.randint(0, 5)
                spec.append(L(f"S{i}", rng.choice(quantities), floor, floor + rng.randint(0, 9 if n < 4 else 6)))
            families.append(spec)
        for spec in families:
            check_every_target(self, spec)

    def test_a2_highly_unequal_quantities(self):
        for qs in ([1, 50], [2, 38], [39, 1], [25, 24], [31, 14, 1], [7, 39]):
            spec = [L(f"S{i}", q, 3 + i, 3 + i + 9) for i, q in enumerate(qs)]
            check_every_target(self, spec)


class RegressionTests(unittest.TestCase):
    def test_a3_the_39_37_counterexample_is_exact(self):
        spec = [L("A", 39, 1000, 1100), L("B", 37, 1000, 1100)]
        target = 39 * 1000 + 37 * 1000 + 3041
        alloc, stats = allocate_total_stats(spec, target)
        self.assertEqual((totals(alloc), stats.exact, stats.rem), (79041, True, 1))
        self.assertTrue(bounds_ok(alloc, spec))
        self.assertEqual(stats.window, 75)
        # the superseded window of 12 misses by one rupee (this is the regression)
        short, short_stats = allocate_total_stats(spec, target, q_limit=13)
        self.assertEqual((totals(short), short_stats.window, short_stats.exact), (79040, 12, False))

    def test_a3_variants_with_remainder_one(self):
        for q1, q2 in ((50, 37), (39, 38), (37, 36), (31, 14), (39, 37), (41, 40)):
            spec = [L("A", q1, 1000, 1100), L("B", q2, 1000, 1100)]
            target = (q1 + q2) * 1000 + (q1 + q2) * 40 + 1       # equal rooms: rem = D mod (q1 + q2) = 1
            alloc, stats = allocate_total_stats(spec, target)
            self.assertEqual(stats.rem, 1, (q1, q2))
            self.assertEqual(totals(alloc), target, (q1, q2))

    def test_a9_worked_examples(self):
        neg006 = [L("S086", 1, 3645, 3849), L("S081", 1, 1800, 2399)]
        alloc, stats = allocate_total_stats(neg006, 5620)
        self.assertEqual({a.sku: a.unit_price for a in alloc}, {"S086": 3689, "S081": 1931})
        self.assertEqual((totals(alloc), stats.exact), (5620, True))
        mixed = [L("A", 3, 100, 130), L("B", 2, 100, 130)]
        alloc, stats = allocate_total_stats(mixed, 506)
        self.assertEqual({a.sku: a.unit_price for a in alloc}, {"A": 102, "B": 100})
        self.assertEqual((totals(alloc), stats.rem), (506, 1))


class LargeQuantityTests(unittest.TestCase):
    def test_a4_two_lines_large_rooms_vs_enumeration(self):
        rng = random.Random(5)
        for q1, q2 in ((39, 37), (39, 38), (50, 37), (31, 14), (1, 39), (2, 38), (39, 39), (7, 39), (25, 24), (37, 36)):
            spec = [L("A", q1, 1000, 1000 + rng.randint(60, 400)), L("B", q2, 500, 500 + rng.randint(60, 400))]
            floor_total = q1 * 1000 + q2 * 500
            list_total = sum(s.qty * s.list_price for s in spec)
            targets = (list(range(floor_total, floor_total + 120)) + list(range(list_total - 120, list_total + 1))
                       + [rng.randint(floor_total, list_total) for _ in range(120)])
            for x in targets:
                alloc = allocate_total(spec, x)
                self.assertEqual(totals(alloc), enumeration_oracle(spec, x), (q1, q2, x))
                self.assertTrue(bounds_ok(alloc, spec))

    def test_a4_three_lines_vs_two_line_enumeration(self):
        rng = random.Random(9)
        for qs in ((39, 37, 38), (50, 37, 11), (31, 14, 39)):
            spec = [L(f"S{i}", q, 600 + 50 * i, 600 + 50 * i + rng.randint(40, 200)) for i, q in enumerate(qs)]
            floor_total = sum(s.qty * s.floor for s in spec)
            list_total = sum(s.qty * s.list_price for s in spec)
            targets = [floor_total + d for d in (1, 2, 36, 37, 38, 39)] + [list_total - d for d in (0, 1, 37, 39)] \
                + [rng.randint(floor_total, list_total) for _ in range(8)]
            for x in targets:
                self.assertEqual(totals(allocate_total(spec, x)), enumeration_oracle(spec, x), (qs, x))


class BoundaryTests(unittest.TestCase):
    def test_a5_targets_near_the_boundaries(self):
        spec = [L("A", 7, 100, 112), L("B", 5, 200, 209), L("C", 3, 50, 58)]
        reps = representable_totals(spec)
        floor_total, list_total = reps[0], reps[-1]
        width = list_total - floor_total
        targets = [floor_total + d for d in (0, 1, 2, 3, 4)] + [list_total - d for d in (0, 1, 2)] \
            + [reps[1] - 1, reps[1], reps[1] + 1, reps[-2] - 1, reps[-2], reps[-2] + 1] \
            + [floor_total - 5, floor_total - 1, list_total + 1, list_total + 500, width]
        for x in targets:
            alloc = allocate_total(spec, x)
            clamped = max(floor_total, min(list_total, x))
            self.assertEqual(totals(alloc), best_below(reps, clamped), x)

    def test_a6_gcd_and_parity(self):
        for qs, odd in (((2, 4, 6), 1), ((4, 8), 3), ((3, 6, 9), 1), ((3, 6, 9), 2)):
            spec = [L(f"S{i}", q, 10, 10 + 9) for i, q in enumerate(qs)]
            reps = representable_totals(spec)
            floor_total = reps[0]
            for x in range(floor_total + odd, reps[-1], 7):
                alloc, stats = allocate_total_stats(spec, x)
                self.assertEqual(totals(alloc), best_below(reps, x))
                self.assertLessEqual(x - totals(alloc), stats.rem)
                self.assertLessEqual(stats.rem, sum(qs) - 1)

    def test_a7_zero_room_lines(self):
        spec = [L("A", 3, 500, 500), L("B", 2, 100, 112), L("C", 4, 70, 70), L("D", 1, 10, 15)]
        reps = representable_totals(spec)
        for x in range(reps[0], reps[-1] + 1):
            alloc = allocate_total(spec, x)
            by = {a.sku: a.unit_price for a in alloc}
            self.assertEqual((by["A"], by["C"]), (500, 70))
            self.assertEqual(totals(alloc), best_below(reps, x))
        flat = [L("A", 3, 500, 500), L("B", 2, 70, 70)]
        for x in (0, 1000, 10 ** 9):
            self.assertEqual([a.unit_price for a in allocate_total(flat, x)], [500, 70])


class PropertyTests(unittest.TestCase):
    def test_a8_lemma_window_and_completeness(self):
        rng = random.Random(21)
        for _ in range(1500):
            n = rng.randint(1, 4)
            spec = []
            for i in range(n):
                floor = rng.randint(0, 20)
                spec.append(L(f"S{i}", rng.choice([1, 2, 3, 5, 7, 12, 25, 39]), floor, floor + rng.randint(0, 25)))
            floor_total = sum(s.qty * s.floor for s in spec)
            list_total = sum(s.qty * s.list_price for s in spec)
            x = rng.randint(floor_total, list_total)
            alloc, stats = allocate_total_stats(spec, x)
            adjustable = [s for s in spec if s.list_price > s.floor]
            total_q = sum(s.qty for s in adjustable)
            self.assertTrue(0 <= stats.rem <= max(0, total_q - 1))            # Stage A lemma
            span, need = list_total - floor_total, x - floor_total
            for s, a in zip(sorted(spec, key=lambda z: z.sku), alloc):
                if span > 0 and s.list_price > s.floor:
                    delta = a.unit_price - s.floor - (need * (s.list_price - s.floor)) // span
                    self.assertLessEqual(abs(delta), stats.window)
            if total_q > 0:                                                    # a larger window changes nothing
                bigger, _ = allocate_total_stats(spec, x, window=stats.window + 7)
                self.assertEqual(totals(bigger), totals(alloc))

    def test_a10_determinism_and_purity(self):
        spec = [L("S3", 3, 100, 160), L("S1", 2, 50, 140), L("S2", 5, 20, 99)]
        first = allocate_total(spec, 1000)
        for order in itertools.permutations(spec):
            self.assertEqual(allocate_total(list(order), 1000), first)
        self.assertEqual([s.sku for s in spec], ["S3", "S1", "S2"])           # input order untouched
        self.assertEqual([a.sku for a in first], ["S1", "S2", "S3"])

    def test_a11_p1_validity_on_the_official_catalogue(self):
        catalogue = load_catalogue()
        rng = random.Random(4)
        in_stock = sorted(sku for sku, p in catalogue.products.items() if p.stock >= 1)
        for _ in range(300):
            skus = rng.sample(in_stock, rng.randint(1, 3))
            spec = [L(s, rng.randint(1, catalogue.products[s].stock), floor_price(catalogue.products[s], catalogue.policy),
                      catalogue.products[s].price) for s in skus]
            floor_total = sum(s.qty * s.floor for s in spec)
            list_total = sum(s.qty * s.list_price for s in spec)
            x = rng.randint(floor_total, list_total)
            alloc = allocate_total(spec, x)
            items = [{"sku": a.sku, "qty": a.qty, "unit_price": a.unit_price} for a in alloc]
            self.assertTrue(validate_offer(items, catalogue).ok, (items, x))
            self.assertLessEqual(totals(alloc), x)
            self.assertGreaterEqual(totals(alloc), floor_total)


class EffortTests(unittest.TestCase):
    def big_spec(self, count, qty=40):
        return [L(f"S{i:02d}", qty, 1000 + 10 * i, 1300 + 10 * i) for i in range(count)]

    def representable_target(self, spec, seed):
        rng = random.Random(seed)
        return sum(s.qty * (s.floor + rng.randint(0, s.list_price - s.floor)) for s in spec)

    def test_a12_cap_exact_at_400_and_narrower_guarantee_beyond(self):
        exact = self.big_spec(10)                                              # Q = 400
        for seed in range(3):
            x = self.representable_target(exact, seed)
            alloc, stats = allocate_total_stats(exact, x)
            self.assertEqual((totals(alloc), stats.exact, stats.window), (x, True, 399))
        for spec in (self.big_spec(9, qty=40) + [L("S99", 41, 1000, 1300)], self.big_spec(11, qty=39)):   # Q = 401, 429
            q = sum(s.qty for s in spec)
            self.assertGreater(q, 400)
            for seed in range(3):
                x = self.representable_target(spec, seed) - seed
                alloc, stats = allocate_total_stats(spec, x)
                self.assertEqual(alloc, allocate_total(spec, x))               # deterministic
                self.assertEqual(stats.window, 399)
                self.assertLessEqual(totals(alloc), x)
                self.assertLessEqual(x - totals(alloc), q - 1)
                self.assertTrue(bounds_ok(alloc, spec))

    def test_a13_effort_bound(self):
        for spec in (self.big_spec(3, qty=39), self.big_spec(5, qty=39)):
            floor_total = sum(s.qty * s.floor for s in spec)
            list_total = sum(s.qty * s.list_price for s in spec)
            started = time.perf_counter()
            for x in range(floor_total + 37, list_total, max(1, (list_total - floor_total) // 25)):
                alloc, stats = allocate_total_stats(spec, x)
                need, span = x - floor_total, list_total - floor_total
                self.assertLessEqual(stats.shifts, len(spec) * (2 * stats.window + 1))
                if stats.rem != 0:                                             # deterministic operation count
                    rooms = [s.list_price - s.floor for s in sorted(spec, key=lambda z: z.sku)]
                    base = [(need * r) // span for r in rooms]
                    expected = sum(min(stats.window, r - e) - max(-stats.window, -e) + 1 for r, e in zip(rooms, base))
                    self.assertEqual(stats.shifts, expected)
            self.assertLess(time.perf_counter() - started, 25.0)               # generous wall-clock bound


class InvalidInputTests(unittest.TestCase):
    def test_a15_invalid_input(self):
        good = L("A", 1, 10, 20)
        for bad in ([], [good, good], [L("A", 0, 10, 20)], [L("A", -1, 10, 20)], [L("A", True, 10, 20)],
                    [L("A", 1.5, 10, 20)], [L("A", 1, 30, 20)], [L("A", 1, -1, 20)], [L("A", 1, "10", 20)]):
            with self.assertRaises(ValueError, msg=bad):
                allocate_total(bad, 15)
        for bad_target in (1.5, True, None, "15"):
            with self.assertRaises(ValueError):
                allocate_total([good], bad_target)
        with self.assertRaises(ValueError):
            allocate_total([good], 15, q_limit=0)


class ZeroValueTests(unittest.TestCase):
    def test_z12_zero_valued_internals_use_explicit_comparisons(self):
        spec = [L("A", 3, 100, 130), L("B", 2, 100, 130)]
        alloc, stats = allocate_total_stats(spec, 500)                         # D == 0
        self.assertEqual((totals(alloc), stats.rem, stats.shifts, stats.exact), (500, 0, 0, True))
        alloc, stats = allocate_total_stats(spec, 500 + 150)                   # D == W
        self.assertEqual((totals(alloc), stats.exact), (650, True))
        alloc, stats = allocate_total_stats(spec, 500 + 75)                    # rem == 0 exactly
        self.assertEqual((stats.rem, stats.exact, totals(alloc)), (0, True, 575))
        alloc, stats = allocate_total_stats([L("A", 3, 100, 100)], 100)        # W == 0, no adjustable line
        self.assertEqual((totals(alloc), stats.window, stats.exact), (300, 0, True))
        small = [L("A", 2, 0, 1), L("B", 4, 0, 1)]                             # s* == 0: nothing representable below the target
        alloc, stats = allocate_total_stats(small, 1)
        self.assertEqual((totals(alloc), stats.exact), (0, False))
        self.assertEqual(representable_totals(small), [0, 2, 4, 6])


if __name__ == "__main__":
    unittest.main()
