// 05 · Negotiation Replay: reads the saved trace file. Nothing is executed again.
import { api } from '../api.js';
import { badge, button, el, emptyState, errorState, facts, link, loading, pageHead, panel } from '../dom.js';
import { clock, number, words } from '../format.js';
import { entriesFromEvents, turnsFromEvents } from '../model.js';
import { sessionPicker } from '../components/picker.js';
import { outcomePanel } from '../components/outcome.js';
import { priceChart } from '../components/priceChart.js';
import { transcript } from '../components/transcript.js';

function player(data, keys) {
  const { turns } = turnsFromEvents(data.events);
  const entries = entriesFromEvents(data.events);
  if (!turns.length) return emptyState('Nothing to replay yet', 'The saved trace holds the session start only.');
  let at = 0;
  const stage = el('div', { class: 'stack' });
  const label = el('p', { class: 'turn-label', 'aria-live': 'polite' });
  const slider = el('input', {
    type: 'range', min: '1', max: String(turns.length), value: '1', 'aria-label': 'Turn',
    onInput: (e) => show(Number(e.target.value) - 1),
  });
  const first = button('First', () => show(0));
  const back = button('Previous', () => show(at - 1));
  const forward = button('Next', () => show(at + 1), { kind: 'primary' });
  const end = button('Last', () => show(turns.length - 1));
  function show(index) {
    at = Math.min(turns.length - 1, Math.max(0, index));
    const turn = turns[at];
    const upTo = entries.filter((e) => e.round <= turn.turn);
    slider.value = String(at + 1);
    label.textContent = `Turn ${turn.turn} of ${turns.length}`;
    first.disabled = back.disabled = at === 0;
    forward.disabled = end.disabled = at === turns.length - 1;
    stage.replaceChildren(
      turn.outcome ? outcomePanel(turn.outcome) : '',
      panel({ title: 'Price progression', kicker: `Up to turn ${turn.turn}` }, priceChart(upTo)),
      panel({ title: 'Original messages', kicker: 'As recorded' }, transcript(upTo, turn.turn)));
  }
  keys.handler = (event) => {
    if (event.target instanceof Element && event.target.matches('input, select, textarea')) return;
    if (event.key === 'ArrowRight') show(at + 1);
    if (event.key === 'ArrowLeft') show(at - 1);
  };
  show(0);
  return el('div', null,
    el('div', { class: 'controls' }, first, back, forward, end, slider, label), stage);
}

function summary(data) {
  const started = data.events[0];
  return panel({ title: 'Recorded negotiation', kicker: 'Saved trace file', aside: badge(data.summary.status, data.summary.status === 'completed' ? 'good' : 'open') },
    facts([
      ['Session', el('span', { class: 'mono' }, data.session_id)], ['Recorded', clock(started.ts)],
      ['Buyer turns', number(data.summary.turns)], ['Events', number(data.events.length)],
      ['Outcome', data.summary.outcome ? words(data.summary.outcome.ended) : 'not reached in this record'],
    ]),
    el('div', { class: 'actions' }, link('Decision record', `#/decisions?id=${data.session_id}`, 'btn btn-secondary'),
      el('a', { class: 'btn btn-secondary', href: `/api/replay/${encodeURIComponent(data.session_id)}`, target: '_blank', rel: 'noopener' }, 'Open the original trace')),
    el('details', { class: 'raw' }, el('summary', null, 'Raw trace events'),
      el('pre', null, data.events.map((e) => JSON.stringify(e)).join('\n'))));
}

export function render(root, ctx, params) {
  const body = el('div');
  const id = params.get('id');
  const keys = { handler: null };
  const onKey = (event) => { if (keys.handler) keys.handler(event); };
  document.addEventListener('keydown', onKey);
  root.replaceChildren(pageHead('05', 'Negotiation Replay', 'Step through a recorded negotiation. The seller is not run again.'),
    sessionPicker(id, (next) => ctx.navigate(`#/replay?id=${next}`)), body);
  let stale = false;
  const load = () => {
    body.replaceChildren(loading('Reading the saved trace…'));
    api.replay(id).then((data) => { if (!stale) body.replaceChildren(summary(data), player(data, keys)); })
      .catch((failure) => {
        if (stale) return;
        body.replaceChildren(failure.code === 'replay_not_found'
          ? emptyState('No saved trace', 'Only negotiations recorded while the server ran with --trace can be replayed.')
          : errorState(failure, load));
      });
  };
  if (id) load();
  else body.replaceChildren(emptyState('Choose a recorded negotiation', 'Replay needs a session that was traced.'));
  return () => { stale = true; document.removeEventListener('keydown', onKey); };
}
