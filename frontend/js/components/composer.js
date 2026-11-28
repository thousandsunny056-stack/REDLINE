// The operator's buyer desk: build a basket, state bids, and send one of the four protocol messages.
import { button, el, panel } from '../dom.js';
import { number, rupees } from '../format.js';
import { buildMessage, lastOffer, LIMITS, linesTotal } from '../model.js';
import { store } from '../store.js';

const emptyDraft = () => ({ lines: [], text: '', search: '', pick: '' });
let draft = emptyDraft();
let draftFor = null;

function matches(product, query) {
  return !query || `${product.sku} ${product.name} ${product.brand} ${product.category}`.toLowerCase().includes(query);
}

function productPicker(redraw) {
  const select = el('select', { id: 'product', onChange: (e) => { draft = { ...draft, pick: e.target.value }; } });
  const fill = () => {
    const found = store.catalogue().filter((p) => matches(p, draft.search.trim().toLowerCase()));
    select.replaceChildren(...found.map((p) => el('option', { value: p.sku },
      `${p.sku} · ${p.name} · list ${rupees(p.price)}${p.stock ? ` · stock ${p.stock}` : ' · out of stock'}`)));
    const keep = found.some((p) => p.sku === draft.pick) ? draft.pick : (found[0] || {}).sku || '';
    select.value = keep;
    draft = { ...draft, pick: keep };
  };
  fill();
  const search = el('input', {
    id: 'search', type: 'search', placeholder: 'Search SKU, name, brand or category', value: draft.search,
    onInput: (e) => { draft = { ...draft, search: e.target.value }; fill(); },
  });
  const add = () => {
    if (!draft.pick || draft.lines.some((l) => l.sku === draft.pick) || draft.lines.length >= LIMITS.lines) return;
    draft = { ...draft, lines: [...draft.lines, { sku: draft.pick, qty: '1', price: '' }] };
    redraw();
  };
  return el('div', { class: 'picker' },
    el('label', { for: 'search' }, 'Find a product'), search,
    el('label', { for: 'product' }, 'Product'), select, button('Add to basket', add));
}

function lineEditor(line, index, redraw) {
  const product = store.catalogue().find((p) => p.sku === line.sku);
  const change = (key) => (e) => {
    draft = { ...draft, lines: draft.lines.map((l, i) => (i === index ? { ...l, [key]: e.target.value } : l)) };
  };
  const remove = () => { draft = { ...draft, lines: draft.lines.filter((_, i) => i !== index) }; redraw(); };
  return el('li', { class: 'draft-line' },
    el('div', null, el('strong', { class: 'mono' }, line.sku), ' ', product ? product.name : '',
      el('p', { class: 'muted' }, product ? `List ${rupees(product.price)} · stock ${number(product.stock)}` : '')),
    el('label', null, 'Qty', el('input', { type: 'number', min: '1', step: '1', value: line.qty, name: `qty-${line.sku}`, onInput: change('qty') })),
    el('label', null, 'Your unit price (₹)', el('input', {
      type: 'number', min: '0', step: 'any', placeholder: 'optional', value: line.price, name: `price-${line.sku}`, onInput: change('price'),
    })),
    button('Remove', remove, { kind: 'quiet' }));
}

function copyOffer(offer, redraw) {
  const lines = offer.items.map((i) => ({ sku: i.sku, qty: String(i.qty), price: String(i.unit_price) }));
  draft = { ...draft, lines };
  redraw();
}

function actionBar(session, submit, fail) {
  const first = !session.entries.length;
  const offer = lastOffer(session.entries);
  const send = (type) => () => {
    const built = buildMessage(type, draft);
    if (built.error) fail(built.error);
    else submit(built.message);
  };
  return el('div', { class: 'action-bar' },
    button(first ? 'Send opening request' : 'Send counter-offer', send(first ? 'request' : 'counter'), { kind: 'primary' }),
    button(offer ? `Accept seller offer ${rupees(linesTotal(offer.items))}` : 'Accept seller offer',
      send('accept'), { disabled: !offer }),
    button('Walk away', send('walk_away'), { kind: 'danger', disabled: first }));
}

/** `submit(message)` sends it; the draft is kept while the same session stays open. */
export function composer(session, submit) {
  if (draftFor !== session.id) { draft = emptyDraft(); draftFor = session.id; }
  const error = el('p', { class: 'form-error', role: 'alert' });
  const body = el('div', { class: 'composer' });
  const redraw = () => {
    const offer = lastOffer(session.entries);
    const count = el('span', { class: 'muted' }, `${draft.text.length}/${LIMITS.text}`);
    const text = el('textarea', {
      id: 'text', rows: '3', maxlength: String(LIMITS.text),
      onInput: (e) => { draft = { ...draft, text: e.target.value }; count.textContent = `${draft.text.length}/${LIMITS.text}`; },
    });
    text.value = draft.text;
    body.replaceChildren(
      productPicker(redraw),
      draft.lines.length
        ? el('ul', { class: 'draft' }, draft.lines.map((l, i) => lineEditor(l, i, redraw)))
        : el('p', { class: 'muted' }, 'The basket is empty.'),
      offer ? button('Copy the seller’s offer into my basket', () => copyOffer(offer, redraw), { kind: 'quiet' }) : '',
      el('label', { for: 'text' }, 'Message text (does not move V1’s price) ', count), text,
      error, actionBar(session, submit, (message) => { error.textContent = message; }));
  };
  redraw();
  return panel({ title: 'Your move', kicker: 'Manual buyer' }, body);
}
