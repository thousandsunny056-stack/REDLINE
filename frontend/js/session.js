// The live negotiation: start it, send the buyer's message, and fold the server's reply into local state.
import { api } from './api.js';
import { store } from './store.js';

export const OPEN = 'awaiting_buyer';
export const LOST = 'lost';                 // the server no longer holds it (restart or eviction)

export async function startSession() {
  const reply = await api.start();
  store.saveCatalogue(reply.catalogue);
  const session = {
    id: reply.session_id, startedAt: new Date().toISOString(), status: reply.status, maxRounds: reply.max_rounds,
    traceEnabled: reply.trace_enabled, entries: [], outcome: null,
  };
  store.saveCurrent(session);
  return session;
}

export async function sendTurn(session, message) {
  try {
    const reply = await api.turn(session.id, message);
    const added = [reply.buyer && { ...reply.buyer, from: 'buyer' }, reply.seller && { ...reply.seller, from: 'seller' }];
    const next = {
      ...session, status: reply.status, outcome: reply.outcome,
      entries: [...session.entries, ...added.filter(Boolean)],
    };
    store.saveCurrent(next);
    return next;
  } catch (error) {
    if (error.code === 'unknown_session') store.saveCurrent({ ...session, status: LOST });
    throw error;
  }
}
