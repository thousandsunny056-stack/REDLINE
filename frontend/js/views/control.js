// 01 · Agent Control Centre: server health, session launch, this browser's activity, a benchmark snapshot.
import { api } from '../api.js';
import { badge, button, el, emptyState, errorState, facts, link, loading, pageHead, panel, table } from '../dom.js';
import { clock, fixed, number, rupees, shortHash, words } from '../format.js';
import { startSession, OPEN } from '../session.js';
import { store } from '../store.js';
import { outcomeBadge } from '../components/outcome.js';

function launcher(ctx, health) {
  const error = el('div');
  const start = button('Start a negotiation', async () => {
    start.disabled = true;
    try {
      await startSession();
      ctx.navigate('#/live');
    } catch (failure) {
      error.replaceChildren(errorState(failure));
      start.disabled = false;
    }
  }, { kind: 'primary', disabled: !health });
  const open = store.current() && store.current().status === OPEN;
  return el('section', { class: 'hero' },
    el('p', { class: 'kicker kicker-light' }, 'Every deal has a boundary.'),
    el('h2', null, 'Put the seller to work.'),
    el('p', null, 'Open a session and negotiate against the frozen V1 seller. You enter the buyer’s moves; the official referee records every outcome.'),
    el('div', { class: 'actions' }, start, open ? link('Resume the open session', '#/live', 'btn btn-ghost') : null),
    error);
}

function healthPanel(health, failure) {
  if (!health) return panel({ title: 'Seller health', kicker: 'Backend' }, failure ? errorState(failure) : loading('Checking the server…'));
  const p = health.params;
  return panel({ title: 'Seller health', kicker: 'Backend', aside: badge('online', 'good') },
    facts([
      ['Engine', `${health.engine} (frozen)`],
      ['Parameters', `κ ${p.kappa} · ε ${p.eps_bp} bp · θ ${p.theta_bp} bp`],
      ['Source hash', el('span', { class: 'mono' }, shortHash(health.engine_source_sha256))],
      ['Sessions held by server', number(health.sessions)],
      ['Tracing', health.trace_enabled ? badge('on', 'good') : badge('off', 'bad')],
    ]),
    health.trace_enabled ? null
      : el('p', { class: 'note' }, 'Decision records need tracing. Restart with: python3 -B -m backend --trace'));
}

function tiles() {
  const rows = store.sessions();
  const count = (test) => number(rows.filter(test).length);
  const items = [
    ['Open', count((r) => r.status === OPEN)], ['Completed', count((r) => r.status === 'completed')],
    ['Deals', count((r) => r.ended === 'deal')], ['Deadlocks', count((r) => r.ended === 'deadlock')],
  ];
  return el('section', { class: 'tiles', 'aria-label': 'Sessions started from this browser' },
    items.map(([label, value]) => el('div', { class: 'tile' }, el('p', { class: 'tile-value' }, value),
      el('p', { class: 'tile-label' }, `${label} · this browser`))));
}

function activity(ctx) {
  const rows = store.sessions().slice(0, 12).map((r) => [
    el('span', { class: 'mono' }, r.id), clock(r.startedAt),
    r.ended ? outcomeBadge(r.ended) : badge(words(r.status), r.status === OPEN ? 'open' : 'plain'),
    number(r.sellerTurns), rupees(r.dealTotal),
    el('span', { class: 'row-links' },
      store.current() && store.current().id === r.id ? link('Open', '#/live') : null,
      link('Decisions', `#/decisions?id=${r.id}`), link('Replay', `#/replay?id=${r.id}`)),
  ]);
  const clear = button('Clear this list', () => { store.forgetAll(); ctx.refresh(); }, { kind: 'quiet' });
  return panel({ title: 'Recent activity', kicker: 'This browser only', aside: rows.length ? clear : null },
    rows.length
      ? table([{ label: 'Session' }, { label: 'Started' }, { label: 'State' }, { label: 'Seller turns', numeric: true },
        { label: 'Deal total', numeric: true }, { label: 'Go to' }], rows)
      : emptyState('No negotiations yet', 'Sessions you start here are listed. The server offers no list of past sessions.'));
}

function snapshot(box) {
  box.replaceChildren(loading('Reading benchmark evidence…'));
  api.metrics().then((metrics) => {
    const run = metrics.default_run;
    const dev = metrics.benchmarks.filter((b) => b.id.startsWith('dev_'));
    box.replaceChildren(
      run ? facts([
        ['Default run score', el('strong', { class: 'big' }, fixed(run.score))],
        ['Deals', `${number(run.deals)} of ${number(run.n)}`], ['Deadlocks', number(run.deadlocks)],
        ['Policy / truth violations', `${number(run.policy)} / ${number(run.truth)}`],
      ]) : el('p', { class: 'note' }, 'The default-run evidence is not verified, so it is not shown.'),
      table([{ label: 'Development set' }, { label: 'Seller score', numeric: true }, { label: 'Baseline score', numeric: true }],
        dev.map((b) => [words(b.family), fixed(b.seller.score), fixed(b.baseline.score)])),
      el('p', { class: 'muted' }, 'Historical benchmark evidence. Live sessions are never mixed into these figures.'),
      link('Open performance analytics', '#/analytics'));
  }).catch((failure) => box.replaceChildren(errorState(failure, () => snapshot(box))));
}

export function render(root, ctx) {
  const health = el('div', { class: 'slot' });
  const hero = el('div', { class: 'slot' });
  const bench = el('div');
  const paint = (state) => {
    health.replaceChildren(healthPanel(state.health, state.error));
    hero.replaceChildren(launcher(ctx, state.health));
  };
  root.replaceChildren(
    pageHead('01', 'Agent Control Centre', 'The seller, its health and its recent work.'),
    el('div', { class: 'grid grid-hero' }, hero, health), tiles(),
    el('div', { class: 'grid grid-wide' }, activity(ctx),
      panel({ title: 'Performance snapshot', kicker: 'Verified evidence' }, bench)));
  snapshot(bench);
  return ctx.onHealth(paint);
}
