// Unit tests for frontend/js/model.js and format.js. Run through tests/test_frontend.py, or:
//   node --test tests/frontend/model.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import {
  basketKey, buildMessage, entriesFromEvents, lastOffer, ledgerChanges, linesTotal, priceSeries, turnsFromEvents,
} from '../../frontend/js/model.js';
import { rupees, shortHash, signed } from '../../frontend/js/format.js';

const line = (sku, qty, unit_price) => (unit_price === undefined ? { sku, qty } : { sku, qty, unit_price });

test('linesTotal needs a price on every line', () => {
  assert.equal(linesTotal([line('A', 2, 10), line('B', 1, 5)]), 25);
  assert.equal(linesTotal([line('A', 2, 10), line('B', 1)]), null);
  assert.equal(linesTotal([]), null);
  assert.equal(linesTotal(undefined), null);
});

test('basketKey ignores line order and prices', () => {
  assert.equal(basketKey([line('B', 1, 3), line('A', 2)]), basketKey([line('A', 2, 9), line('B', 1)]));
  assert.notEqual(basketKey([line('A', 2)]), basketKey([line('A', 3)]));
});

test('priceSeries records bids, offers and the deal point', () => {
  const entries = [
    { from: 'buyer', type: 'request', round: 1, items: [line('A', 1, 50)] },
    { from: 'seller', type: 'offer', round: 1, items: [line('A', 1, 90)] },
    { from: 'buyer', type: 'counter', round: 2, items: [line('A', 1, 80)] },
    { from: 'seller', type: 'accept', round: 2 },
  ];
  assert.deepEqual(priceSeries(entries).map((p) => [p.round, p.buyer, p.seller, p.deal]),
    [[1, 50, 90, null], [2, 80, null, 80]]);
});

test('a buyer accept makes the last offer the deal point', () => {
  const entries = [
    { from: 'buyer', type: 'request', round: 1, items: [line('A', 1)] },
    { from: 'seller', type: 'offer', round: 1, items: [line('A', 1, 90)] },
    { from: 'buyer', type: 'accept', round: 2 },
  ];
  assert.deepEqual(priceSeries(entries).map((p) => [p.round, p.buyer, p.seller, p.deal]),
    [[1, null, 90, null], [2, null, null, 90]]);
  assert.equal(lastOffer(entries).items[0].unit_price, 90);
  assert.equal(lastOffer(entries.slice(0, 1)), null);
});

test('ledgerChanges marks new and changed commitments', () => {
  const before = [{ seq: 1, status: 'active' }];
  const after = [{ seq: 1, status: 'superseded' }, { seq: 2, status: 'active' }];
  assert.deepEqual(ledgerChanges(before, after).map((c) => [c.seq, c.change]), [[1, 'status'], [2, 'new']]);
  assert.deepEqual(ledgerChanges(after, after).map((c) => c.change), [null, null]);
});

test('buildMessage validates the draft against the API limits', () => {
  const ok = buildMessage('request', { lines: [{ sku: 'A', qty: '2', price: '' }], text: 'hi' });
  assert.deepEqual(ok.message, { type: 'request', items: [{ sku: 'A', qty: 2 }], text: 'hi' });
  const priced = buildMessage('counter', { lines: [{ sku: 'A', qty: '1', price: '99.5' }], text: '' });
  assert.deepEqual(priced.message, { type: 'counter', items: [{ sku: 'A', qty: 1, unit_price: 99.5 }] });
  assert.deepEqual(buildMessage('accept', { lines: [], text: '' }).message, { type: 'accept' });
  for (const draft of [
    { lines: [], text: '' },
    { lines: [{ sku: 'A', qty: '0', price: '' }], text: '' },
    { lines: [{ sku: 'A', qty: '1.5', price: '' }], text: '' },
    { lines: [{ sku: 'A', qty: '1', price: '-1' }], text: '' },
    { lines: [{ sku: 'A', qty: '1', price: 'abc' }], text: '' },
    { lines: [{ sku: 'A', qty: '1000001', price: '' }], text: '' },
    { lines: [{ sku: 'A', qty: '1', price: '' }], text: 'x'.repeat(1001) },
  ]) {
    const result = buildMessage('request', draft);
    assert.equal(result.message, undefined, JSON.stringify(draft).slice(0, 80));
    assert.ok(result.error);
  }
});

test('format helpers', () => {
  assert.equal(rupees(193400), '₹1,93,400');
  assert.equal(rupees(null), '—');
  assert.equal(signed(2.3138), '+2.31');
  assert.equal(signed(-0.5), '−0.50');
  assert.equal(shortHash('abcdef0123456789'), 'abcdef012345');
});

const fixturePath = process.env.REDLINE_FIXTURE;

test('real backend events rebuild the transcript and turns', { skip: !fixturePath }, () => {
  const fixture = JSON.parse(readFileSync(fixturePath, 'utf8'));
  const { start, turns } = turnsFromEvents(fixture.events);
  assert.equal(start.params.eps_bp, 4000);
  assert.deepEqual(turns.map((t) => t.turn), [1, 2, 3]);
  assert.equal(turns[0].seller.type, 'offer');
  assert.ok(turns[0].engine.ledger.length >= 2);
  assert.equal(turns[2].seller, null);
  assert.equal(turns[2].outcome.ended, 'deal');
  const entries = entriesFromEvents(fixture.events);
  assert.deepEqual(entries.map((e) => [e.from, e.type, e.round]),
    fixture.transcript.map((e) => [e.from, e.type, e.round]));
  const series = priceSeries(entries);
  assert.equal(series[series.length - 1].deal, fixture.outcome.deal_total);
});
