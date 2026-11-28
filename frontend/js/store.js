// What this browser remembers. The server has no list endpoint, so the session registry lives here.
// Storage may be unavailable (private windows); every access is guarded and the app still works.
const REGISTRY = 'redline.sessions.v1';
const CURRENT = 'redline.current.v1';
const CATALOGUE = 'redline.catalogue.v1';
const KEEP = 50;

function read(area, key, fallback) {
  try {
    const raw = window[area].getItem(key);
    return raw === null ? fallback : JSON.parse(raw);
  } catch {
    return fallback;
  }
}

function write(area, key, value) {
  try {
    if (value === null) window[area].removeItem(key);
    else window[area].setItem(key, JSON.stringify(value));
  } catch {
    /* storage full or blocked: the in-memory copy below still serves this page */
  }
}

let sessions = read('localStorage', REGISTRY, []);
let current = read('sessionStorage', CURRENT, null);
let catalogue = read('localStorage', CATALOGUE, []);

export const store = Object.freeze({
  sessions: () => (Array.isArray(sessions) ? sessions : []),
  current: () => current,
  catalogue: () => catalogue,
  productName: (sku) => (catalogue.find((p) => p.sku === sku) || {}).name || '',

  saveCatalogue(products) {
    catalogue = products;
    write('localStorage', CATALOGUE, catalogue);
  },

  /** Replace the live session and keep its registry row in step. */
  saveCurrent(session) {
    current = session;
    write('sessionStorage', CURRENT, current);
    if (session === null) return;
    const rounds = session.entries.filter((e) => e.from === 'seller').length;
    const outcome = session.outcome || {};
    const row = {
      id: session.id, startedAt: session.startedAt, status: session.status, sellerTurns: rounds,
      ended: outcome.ended || null, dealTotal: outcome.deal_total ?? null, traced: session.traceEnabled,
    };
    const others = this.sessions().filter((s) => s.id !== session.id);
    sessions = [row, ...others].sort((a, b) => b.startedAt.localeCompare(a.startedAt)).slice(0, KEEP);
    write('localStorage', REGISTRY, sessions);
  },

  forgetAll() {
    sessions = [];
    current = null;
    write('localStorage', REGISTRY, null);
    write('sessionStorage', CURRENT, null);
  },
});
