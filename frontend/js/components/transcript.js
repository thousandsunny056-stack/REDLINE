// The negotiation as a ledger: one row per recorded message, in order.
import { badge, el, table } from '../dom.js';
import { number, rupees, words } from '../format.js';
import { linesTotal } from '../model.js';
import { store } from '../store.js';

export const SELLER_NAME = 'TrustSeller V1 engine';
export const BUYER_NAME = 'Buyer (operator-entered)';

export function basketTable(items) {
  const priced = items.some((i) => typeof i.unit_price === 'number');
  const columns = [{ label: 'Product' }, { label: 'Qty', numeric: true },
    { label: 'Unit price', numeric: true }, { label: 'Line total', numeric: true }];
  const rows = items.map((i) => [
    el('span', null, el('span', { class: 'mono' }, i.sku), ' ', el('span', { class: 'muted' }, store.productName(i.sku))),
    number(i.qty), rupees(i.unit_price),
    rupees(typeof i.unit_price === 'number' ? i.qty * i.unit_price : null),
  ]);
  const total = linesTotal(items);
  return el('div', { class: 'basket' }, table(columns, rows),
    el('p', { class: 'basket-total' }, priced ? 'Basket total ' : 'No prices stated',
      priced ? el('strong', null, total === null ? 'not stated for every line' : rupees(total)) : null));
}

export function violationList(violations) {
  if (!violations || !violations.length) return badge('No referee violations', 'good');
  return el('ul', { class: 'violations' },
    violations.map((v) => el('li', null, badge(v.kind, 'bad'), ' ', v.detail)));
}

export function messageRow(entry, { current = false } = {}) {
  const seller = entry.from === 'seller';
  return el('article', { class: `message message-${entry.from}${current ? ' is-current' : ''}` },
    el('header', null,
      el('span', { class: 'round' }, `Round ${entry.round}`),
      el('strong', null, seller ? SELLER_NAME : BUYER_NAME),
      badge(words(entry.type), seller ? 'seller' : 'buyer')),
    entry.items ? basketTable(entry.items) : null,
    entry.text ? el('blockquote', null, entry.text) : el('p', { class: 'muted' }, 'No message text.'),
    seller && entry.violations && entry.violations.length ? violationList(entry.violations) : null);
}

export function transcript(entries, currentRound) {
  if (!entries.length) return el('p', { class: 'muted' }, 'No messages yet.');
  return el('div', { class: 'transcript' },
    entries.map((e) => messageRow(e, { current: e.round === currentRound })));
}
