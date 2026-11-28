// 02 · Live Agent Negotiation: the operator is the buyer, V1 is the seller.
import { badge, button, el, emptyState, errorState, facts, link, loading, pageHead, panel } from '../dom.js';
import { number, words } from '../format.js';
import { LOST, OPEN, sendTurn, startSession } from '../session.js';
import { store } from '../store.js';
import { composer } from '../components/composer.js';
import { outcomePanel } from '../components/outcome.js';
import { priceChart } from '../components/priceChart.js';
import { BUYER_NAME, SELLER_NAME, transcript } from '../components/transcript.js';

function parties(session) {
  const round = session.entries.length ? session.entries[session.entries.length - 1].round : 0;
  return el('section', { class: 'parties' },
    el('div', { class: 'party party-buyer' }, el('p', { class: 'kicker' }, 'Buyer'), el('h2', null, BUYER_NAME),
      el('p', null, 'A person at this screen. No autonomous buyer agent is running.')),
    el('div', { class: 'party party-seller' }, el('p', { class: 'kicker kicker-light' }, 'Seller'), el('h2', null, SELLER_NAME),
      el('p', null, 'Deterministic, unmodified, refereed by the official harness.')),
    facts([
      ['Session', el('span', { class: 'mono' }, session.id)],
      ['Status', badge(words(session.status), session.status === OPEN ? 'open' : 'plain')],
      ['Round', `${number(round)} · seller turns limited to ${number(session.maxRounds)}`],
      ['Tracing', session.traceEnabled ? 'on' : 'off'],
    ]));
}

function followUps(session) {
  return [link('Decision record', `#/decisions?id=${session.id}`, 'btn btn-secondary'),
    link('Replay', `#/replay?id=${session.id}`, 'btn btn-secondary')];
}

export function render(root, ctx) {
  let busy = false;
  const alert = el('div');
  const body = el('div');
  const begin = async () => {
    alert.replaceChildren(loading('Opening a session…'));
    try {
      await startSession();
      alert.replaceChildren();
      paint();
    } catch (failure) {
      alert.replaceChildren(errorState(failure, begin));
    }
  };
  const submit = async (message) => {
    if (busy) return;
    busy = true;
    body.setAttribute('aria-busy', 'true');
    alert.replaceChildren(loading('The seller is replying…'));
    try {
      await sendTurn(store.current(), message);
      alert.replaceChildren();
    } catch (failure) {
      alert.replaceChildren(errorState(failure));
    } finally {
      busy = false;
      body.removeAttribute('aria-busy');
      paint();
    }
  };
  function side(session) {
    if (session.status === OPEN) return composer(session, submit);
    if (session.status === LOST) {
      return panel({ title: 'Session no longer available', kicker: 'Server' },
        el('p', null, 'The server does not hold this session any more (it restarted or made room). Saved traces can still be replayed.'),
        el('div', { class: 'actions' }, button('Start a new negotiation', begin, { kind: 'primary' }), followUps(session)));
    }
    return outcomePanel(session.outcome, button('Start a new negotiation', begin, { kind: 'primary' }), ...followUps(session));
  }
  function paint() {
    const session = store.current();
    if (!session) {
      body.replaceChildren(emptyState('No negotiation open', 'Start a session to negotiate with the seller as the buyer.',
        button('Start a negotiation', begin, { kind: 'primary' })));
      return;
    }
    body.replaceChildren(parties(session),
      el('div', { class: 'grid grid-live' }, side(session),
        el('div', { class: 'stack' },
          panel({ title: 'Price progression', kicker: 'Recorded totals' }, priceChart(session.entries)),
          panel({ title: 'Negotiation ledger', kicker: 'Newest round highlighted' },
            transcript(session.entries, (session.entries[session.entries.length - 1] || {}).round)))));
  }
  const fresh = button('New negotiation', begin);
  root.replaceChildren(pageHead('02', 'Live Negotiation', 'Execution mode: manual buyer against the V1 seller.', fresh), alert, body);
  paint();
  return ctx.onHealth((state) => { fresh.disabled = !state.health; });
}
