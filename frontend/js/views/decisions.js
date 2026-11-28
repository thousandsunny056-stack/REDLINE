// 03 · Decision Intelligence: what V1 and the referee actually recorded, turn by turn.
import { api } from '../api.js';
import { badge, el, emptyState, errorState, facts, loading, pageHead, panel, table } from '../dom.js';
import { number, rupees, shortHash, words } from '../format.js';
import { ledgerChanges, turnsFromEvents } from '../model.js';
import { sessionPicker } from '../components/picker.js';
import { outcomePanel } from '../components/outcome.js';
import { messageRow, violationList } from '../components/transcript.js';

const NOT_RECORDED = ['The rule that produced a decision', 'The seller’s target price', 'Product costs and price floors',
  'Buyer-type estimates or probabilities', 'Detection of claims in buyer text', 'Any reasoning in words'];

/** The live trace if the server still holds the session, otherwise the saved file. */
async function record(id) {
  try {
    return { source: 'Live trace (server memory)', data: await api.trace(id) };
  } catch (error) {
    if (error.code !== 'trace_disabled' && error.code !== 'unknown_session') throw error;
    return { source: 'Saved trace file', data: await api.replay(id) };
  }
}

function ledger(changes) {
  return table([{ label: '#', numeric: true }, { label: 'Entry' }, { label: 'Round', numeric: true },
    { label: 'Total', numeric: true }, { label: 'Status' }, { label: 'Validator' }, { label: 'This turn' }],
  changes.map((c) => [c.seq, words(c.kind), c.round, rupees(c.total), words(c.status),
    c.violations.length ? c.violations.map((v) => badge(v, 'bad')) : badge('passed', 'good'),
    c.change ? badge(c.change === 'new' ? 'new' : 'status changed', 'open') : '']));
}

function engineRecord(turn, previousLedger) {
  const engine = turn.engine;
  if (!engine) return el('p', { class: 'muted' }, 'No engine record: the seller was not called on this turn.');
  const seen = engine.observations.find((o) => o.turn === turn.turn);
  const issues = [...engine.faults.filter((f) => f.turn === turn.turn).map((f) => `Engine fault: ${f.kind} ${f.detail}`),
    ...engine.text_faults.filter((f) => f.turn === turn.turn).map((f) => `Text fault on ${words(f.op)}`)];
  return el('div', null,
    facts([
      ['Session state', words(engine.status)],
      ['Buyer bid position', seen ? `${number(seen.position_bp)} bp` : 'not recorded for this turn'],
      ['Text variant used', engine.text_rung || 'not recorded'],
      ['Decision latency', turn.seller ? `${turn.seller.latency_ms.toFixed(2)} ms` : '—'],
    ]),
    el('h4', null, 'Commitment ledger and policy validator'), ledger(ledgerChanges(previousLedger, engine.ledger)),
    issues.length ? el('ul', null, issues.map((i) => el('li', null, badge('fault', 'bad'), ' ', i))) : null,
    engine.anomalies.length ? el('details', null, el('summary', null, `Protocol anomalies (${engine.anomalies.length})`),
      el('ul', null, engine.anomalies.map((a) => el('li', null, a)))) : null);
}

function turnCard(turn, previousLedger) {
  const decision = turn.seller ? words(turn.seller.type) : 'no seller turn';
  return panel({ title: `Turn ${turn.turn}: ${decision}`, kicker: 'Recorded decision', cls: 'turn' },
    el('div', { class: 'grid grid-pair' },
      turn.buyer ? messageRow({ ...turn.buyer, from: 'buyer' }) : el('p', null),
      turn.seller ? el('div', null, messageRow({ ...turn.seller, from: 'seller' }),
        el('h4', null, 'Official referee check'), violationList(turn.seller.violations))
        : el('p', { class: 'muted' }, 'The buyer’s message ended the negotiation.')),
    engineRecord(turn, previousLedger));
}

function report(source, data) {
  const { start, turns } = turnsFromEvents(data.events);
  let previous = [];
  const cards = turns.map((turn) => {
    const card = turnCard(turn, previous);
    previous = turn.engine ? turn.engine.ledger : previous;
    return card;
  });
  const last = turns[turns.length - 1];
  return el('div', { class: 'stack' },
    panel({ title: 'Boundaries in force', kicker: source, aside: badge(`${turns.length} turns`, 'plain') },
      start ? facts([
        ['κ (concession shape)', number(start.params.kappa)], ['ε (accept tolerance)', `${number(start.params.eps_bp)} bp`],
        ['θ (final-turn threshold)', `${number(start.params.theta_bp)} bp`], ['Seller turns', number(start.max_rounds)],
        ['Engine source', el('span', { class: 'mono' }, shortHash(start.engine_source_sha256))],
      ]) : el('p', { class: 'muted' }, 'The start event is not in this record.'),
      el('p', { class: 'muted' }, 'Bid position: where the buyer’s whole-basket bid sits between the basket’s floor (0 bp) and list price (10 000 bp). It can be negative.')),
    cards.length ? cards : emptyState('No turns yet', 'The record holds the session start only.'),
    last && last.outcome ? outcomePanel(last.outcome) : null,
    panel({ title: 'Not recorded', kicker: 'Limits of this record' },
      el('p', null, 'V1 does not produce the following, so nothing here states or guesses them:'),
      el('ul', { class: 'plain-list' }, NOT_RECORDED.map((n) => el('li', null, n)))),
    el('details', { class: 'raw' }, el('summary', null, `Raw trace events (${data.events.length})`),
      el('pre', null, data.events.map((e) => JSON.stringify(e)).join('\n'))));
}

export function render(root, ctx, params) {
  const body = el('div');
  const id = params.get('id');
  const open = (next) => ctx.navigate(`#/decisions?id=${next}`);
  root.replaceChildren(pageHead('03', 'Decision Intelligence', 'Evidence for every turn. No invented explanations.'),
    sessionPicker(id, open), body);
  let stale = false;
  const load = () => {
    body.replaceChildren(loading('Reading the trace…'));
    record(id).then(({ source, data }) => { if (!stale) body.replaceChildren(report(source, data)); })
      .catch((failure) => {
        if (stale) return;
        body.replaceChildren(failure.code === 'replay_not_found'
          ? emptyState('No trace for this session', 'It was not recorded. Start the server with --trace, then negotiate again.')
          : errorState(failure, load));
      });
  };
  if (id) load();
  else body.replaceChildren(emptyState('Choose a session', 'Pick a recorded negotiation to read its decision trail.'));
  return () => { stale = true; };
}
