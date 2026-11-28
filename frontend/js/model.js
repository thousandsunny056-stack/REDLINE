// Pure data functions over the API's own shapes (API_CONTRACT.md). No DOM, no network.
export const LIMITS = Object.freeze({ lines: 50, text: 1000, qty: 1000000, price: 1000000000 });
const PRICED_TYPES = new Set(['request', 'counter']);

/** Basket total in rupees, or null unless every line carries a unit price. */
export function linesTotal(lines) {
  if (!Array.isArray(lines) || lines.length === 0) return null;
  if (!lines.every((l) => typeof l.unit_price === 'number')) return null;
  return lines.reduce((sum, l) => sum + l.qty * l.unit_price, 0);
}

/** Identity of a basket: SKUs and quantities, order ignored. */
export function basketKey(lines) {
  return (lines || []).map((l) => `${l.sku}×${l.qty}`).sort().join(' | ');
}

/** The seller's most recent offer entry, or null. */
export function lastOffer(entries) {
  return [...entries].reverse().find((e) => e.from === 'seller' && e.type === 'offer') || null;
}

/** One point per round: the buyer's bid total, the seller's offer total and the deal total, where recorded. */
export function priceSeries(entries) {
  let offer = null;
  let bid = null;
  const points = new Map();
  const at = (round) => points.get(round) || { round, buyer: null, seller: null, deal: null, baskets: [] };
  const put = (round, patch) => points.set(round, { ...at(round), ...patch });
  for (const entry of entries) {
    const point = at(entry.round);
    if (entry.from === 'buyer' && PRICED_TYPES.has(entry.type)) {
      bid = entry;
      put(entry.round, { buyer: linesTotal(entry.items), baskets: [...point.baskets, basketKey(entry.items)] });
    } else if (entry.from === 'buyer' && entry.type === 'accept' && offer) {
      put(entry.round, { deal: linesTotal(offer.items) });
    } else if (entry.from === 'seller' && entry.type === 'offer') {
      offer = entry;
      put(entry.round, { seller: linesTotal(entry.items), baskets: [...point.baskets, basketKey(entry.items)] });
    } else if (entry.from === 'seller' && entry.type === 'accept' && bid) {
      put(entry.round, { deal: linesTotal(bid.items) });
    }
  }
  return [...points.values()].sort((a, b) => a.round - b.round);
}

/** Trace events grouped by buyer turn. */
export function turnsFromEvents(events) {
  let start = null;
  const turns = new Map();
  const keys = { buyer_message: 'buyer', seller_message: 'seller', engine_state: 'engine', session_completed: 'outcome' };
  for (const event of events) {
    if (event.event === 'session_started') {
      start = event.data;
    } else if (keys[event.event]) {
      const turn = turns.get(event.turn)
        || { turn: event.turn, buyer: null, seller: null, engine: null, outcome: null };
      turns.set(event.turn, { ...turn, [keys[event.event]]: event.data });
    }
  }
  return { start, turns: [...turns.values()].sort((a, b) => a.turn - b.turn) };
}

/** The transcript, in the same shape the live view uses. */
export function entriesFromEvents(events) {
  const from = { buyer_message: 'buyer', seller_message: 'seller' };
  return events.filter((e) => from[e.event]).map((e) => ({ ...e.data, from: from[e.event] }));
}

/** Ledger rows annotated with what happened since the previous turn: 'new', 'status' or null. */
export function ledgerChanges(previous, current) {
  const before = new Map((previous || []).map((c) => [c.seq, c.status]));
  return (current || []).map((c) => {
    let change = null;
    if (!before.has(c.seq)) change = 'new';
    else if (before.get(c.seq) !== c.status) change = 'status';
    return { ...c, change };
  });
}

function buildLine(draft, index) {
  const where = `Line ${index + 1}`;
  const qty = Number(draft.qty);
  if (!draft.sku) return { error: `${where}: choose a product.` };
  if (!Number.isInteger(qty) || qty < 1 || qty > LIMITS.qty) {
    return { error: `${where}: quantity must be a whole number from 1 to ${LIMITS.qty}.` };
  }
  const raw = String(draft.price ?? '').trim();
  if (raw === '') return { line: { sku: draft.sku, qty } };
  const price = Number(raw);
  if (!Number.isFinite(price) || price < 0 || price > LIMITS.price) {
    return { error: `${where}: unit price must be a number from 0 to ${LIMITS.price}.` };
  }
  return { line: { sku: draft.sku, qty, unit_price: price } };
}

/** `{message}` ready to send, or `{error}` explaining what to fix. */
export function buildMessage(type, draft) {
  const text = draft.text || '';
  if (text.length > LIMITS.text) return { error: `The message text is limited to ${LIMITS.text} characters.` };
  const message = { type };
  if (PRICED_TYPES.has(type)) {
    if (!draft.lines.length) return { error: 'Add at least one product to the basket.' };
    if (draft.lines.length > LIMITS.lines) return { error: `A basket holds at most ${LIMITS.lines} lines.` };
    const built = draft.lines.map(buildLine);
    const failed = built.find((b) => b.error);
    if (failed) return { error: failed.error };
    message.items = built.map((b) => b.line);
  }
  if (text) message.text = text;
  return { message };
}
