import dataclasses
import unittest

from trustseller import (CommitmentKind, CommitmentStatus, Ledger, OfferLine, ValidationResult, Violation)

OK = ValidationResult()
BAD = ValidationResult((Violation("policy:below_min_margin", "x"),))
OFFER, BID = CommitmentKind.SELLER_OFFER, CommitmentKind.BUYER_BID
ACTIVE, SUPERSEDED = CommitmentStatus.ACTIVE, CommitmentStatus.SUPERSEDED


def lines(price, qty=1):
    return (OfferLine("A", qty, price),)


class LedgerTests(unittest.TestCase):
    def test_empty_ledger(self):
        ledger = Ledger()
        self.assertEqual((ledger.offers, ledger.bids, ledger.binding_offer, ledger.latest_bid), ((), (), None, None))

    def test_add_records_terms_and_integer_total(self):
        ledger = Ledger().add(OFFER, 1, lines(750, 2), OK, ACTIVE)
        record = ledger.binding_offer
        self.assertEqual((record.seq, record.round, record.total, record.status), (1, 1, 1500, ACTIVE))
        self.assertIsInstance(record.total, int)

    def test_unparseable_lines_have_no_total(self):
        record = Ledger().add(BID, 1, None, BAD, ACTIVE).latest_bid
        self.assertEqual((record.lines, record.total), (None, None))

    def test_new_active_offer_supersedes_previous_active_offer(self):
        ledger = Ledger().add(OFFER, 1, lines(900), OK, ACTIVE).add(OFFER, 2, lines(800), OK, ACTIVE)
        self.assertEqual([c.status for c in ledger.offers], [SUPERSEDED, ACTIVE])
        self.assertEqual(ledger.binding_offer.seq, 2)

    def test_bids_and_offers_supersede_independently(self):
        ledger = (Ledger().add(OFFER, 1, lines(900), OK, ACTIVE).add(BID, 1, lines(500), BAD, ACTIVE)
                  .add(BID, 2, lines(600), OK, ACTIVE))
        self.assertEqual(ledger.binding_offer.seq, 1)
        self.assertEqual(ledger.latest_bid.seq, 3)
        self.assertEqual([c.status for c in ledger.bids], [SUPERSEDED, ACTIVE])

    def test_rejected_offer_never_supersedes_or_binds(self):
        ledger = (Ledger().add(OFFER, 1, lines(900), OK, ACTIVE)
                  .add(OFFER, 2, lines(1), BAD, CommitmentStatus.REJECTED))
        self.assertEqual(ledger.binding_offer.seq, 1)
        self.assertEqual(ledger.offers[1].status, CommitmentStatus.REJECTED)

    def test_accept_and_withdraw(self):
        ledger = Ledger().add(OFFER, 1, lines(900), OK, ACTIVE).add(BID, 1, lines(900), OK, ACTIVE)
        self.assertEqual(ledger.accept(2).bids[0].status, CommitmentStatus.ACCEPTED)
        self.assertIsNone(ledger.accept(2).latest_bid)
        withdrawn = ledger.withdraw_active_offers()
        self.assertEqual(withdrawn.offers[0].status, CommitmentStatus.WITHDRAWN)
        self.assertIsNone(withdrawn.binding_offer)
        self.assertEqual(withdrawn.bids[0].status, ACTIVE)  # bids untouched

    def test_transitions_return_new_ledgers_and_leave_the_original_unchanged(self):
        base = Ledger().add(OFFER, 1, lines(900), OK, ACTIVE)
        base.add(OFFER, 2, lines(800), OK, ACTIVE)
        base.withdraw_active_offers()
        base.accept(1)
        self.assertEqual(base.binding_offer.lines, lines(900))
        self.assertEqual(len(base.commitments), 1)

    def test_records_are_immutable(self):
        record = Ledger().add(OFFER, 1, lines(900), OK, ACTIVE).commitments[0]
        with self.assertRaises(dataclasses.FrozenInstanceError):
            record.status = SUPERSEDED


if __name__ == "__main__":
    unittest.main()
