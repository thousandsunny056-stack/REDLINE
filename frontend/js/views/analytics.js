// 04 · Performance Analytics: verified benchmark evidence only, official and perturbed families kept apart.
import { api } from '../api.js';
import { badge, button, el, emptyState, errorState, facts, loading, pageHead, panel, table } from '../dom.js';
import { fixed, number, percent, shortHash, signed, words } from '../format.js';
import { pairedBars } from '../components/bars.js';

const SETS = [['dev_', 'Development'], ['holdout_p3_', 'Hold-out (P3)'], ['holdout_p4_', 'Hold-out (P4)']];
const ARMS = { A0: 'official example seller', A3: 'shipped seller', P4: 'shipped seller with its text gate' };
const METRICS = [['Score (points)', 'score', fixed], ['Negotiations', 'n', number], ['Deals', 'deals', number],
  ['Deal rate', 'deal_rate', percent], ['Feasible deals closed (rate)', 'feasible_deal_rate', percent],
  ['List-price profit kept', 'margin_kept', percent], ['Deadlocks', 'deadlocks', number],
  ['Policy violations', 'policy', number], ['Truthfulness violations', 'truth', number],
  ['Seller walk-aways', 'seller_walked', number], ['Buyer walk-aways', 'buyer_walked', number]];
const armName = (arm) => `${arm}: ${ARMS[arm] || 'recorded arm'}`;
let choice = { family: 'official', set: 'dev_' };

function defaultRun(run) {
  if (!run) return panel({ title: 'Default run', kicker: 'Official evaluator' }, el('p', { class: 'note' }, 'Not verified, so not shown.'));
  const items = [['Score', fixed(run.score)], ['Deals', `${run.deals}/${run.n}`], ['Deadlocks', number(run.deadlocks)],
    ['Policy violations', number(run.policy)], ['Truth violations', number(run.truth)]];
  return panel({ title: 'Official default run', kicker: 'Seed 0 · V1 reproduced in this build' },
    el('div', { class: 'tiles' }, items.map(([label, value]) => el('div', { class: 'tile' },
      el('p', { class: 'tile-value' }, value), el('p', { class: 'tile-label' }, label)))));
}

function comparison(b) {
  const diff = b.seller_vs_baseline;
  return panel({ title: `${words(b.family)} family · seller against baseline`, kicker: `Seeds ${b.seeds[0]}–${b.seeds[b.seeds.length - 1]} · ${number(b.n_per_seed)} per seed` },
    el('p', { class: 'headline' }, el('strong', null, signed(diff.mean)), ' points paired difference ',
      el('span', { class: 'muted' }, `95% interval ${signed(diff.ci_low)} to ${signed(diff.ci_high)}, n = ${number(diff.n)}`)),
    table([{ label: 'Measure' }, { label: armName(b.seller_arm), numeric: true }, { label: armName(b.baseline_arm), numeric: true }],
      METRICS.map(([label, key, show]) => [label, show(b.seller[key]), show(b.baseline[key])])),
    el('p', { class: 'note' }, b.id.startsWith('dev_')
      ? 'Development seeds were used to choose the parameters, so these figures are optimistic.'
      : `Hold-out recorded once on an earlier source hash (${shortHash(b.frozen_hash)}), not on the current files.`));
}

function archetypes(b) {
  const rows = Object.entries(b.by_archetype).map(([name, v]) => ({
    name, seller: v.seller.score, baseline: v.baseline.score, difference: v.mean_difference, full: v.seller,
  }));
  return panel({ title: 'Buyer archetypes', kicker: 'Score in points' },
    pairedBars(rows, armName(b.seller_arm), armName(b.baseline_arm)),
    table(['Archetype', 'Score', 'Baseline', 'Paired diff.', 'Deal rate', 'Deadlocks', 'Policy', 'Truth']
      .map((label, i) => ({ label, numeric: i > 0 })),
    rows.map((r) => [words(r.name), fixed(r.seller), fixed(r.baseline), signed(r.difference), percent(r.full.deal_rate),
      number(r.full.deadlocks), number(r.full.policy), number(r.full.truth)])));
}

function provenance(metrics) {
  return panel({ title: 'Where these numbers come from', kicker: 'Evidence files' },
    table([{ label: 'Source' }, { label: 'File' }, { label: 'SHA-256' }, { label: 'Check' }],
      metrics.sources.map((s) => [words(s.id), el('span', { class: 'mono path' }, s.path),
        el('span', { class: 'mono' }, shortHash(s.sha256)), badge(words(s.status), s.status === 'verified' ? 'good' : 'bad')])),
    el('h4', null, 'Not available'),
    el('ul', { class: 'plain-list' }, metrics.unavailable.map((u) => el('li', null, el('strong', null, words(u.id)), ': ', u.reason))));
}

function toggle(label, options, active, pick) {
  return el('div', { class: 'toggle', role: 'group', 'aria-label': label },
    options.map(([value, name]) => {
      const node = button(name, () => pick(value), { kind: value === active ? 'primary' : 'secondary' });
      node.setAttribute('aria-pressed', String(value === active));
      return node;
    }));
}

function dashboard(metrics, repaint) {
  const found = metrics.benchmarks.find((b) => b.family === choice.family && b.id.startsWith(choice.set));
  const pick = (key) => (value) => { choice = { ...choice, [key]: value }; repaint(); };
  return el('div', { class: 'stack' },
    el('div', { class: 'filters' },
      toggle('Buyer family', [['official', 'Official buyers'], ['perturbed', 'Perturbed buyers']], choice.family, pick('family')),
      toggle('Evidence set', SETS, choice.set, pick('set'))),
    choice.family === 'official' ? defaultRun(metrics.default_run) : null,
    found ? [comparison(found), archetypes(found)]
      : emptyState('No verified figures for this selection', 'The source file is missing or failed its hash check.'),
    provenance(metrics));
}

export function render(root) {
  const body = el('div');
  root.replaceChildren(pageHead('04', 'Performance Analytics', 'Historical benchmarks. Live sessions are not included.'), body);
  let stale = false;
  const load = () => {
    body.replaceChildren(loading('Reading verified evidence…'));
    api.metrics().then((metrics) => {
      const repaint = () => { if (!stale) body.replaceChildren(dashboard(metrics, repaint)); };
      repaint();
    }).catch((failure) => { if (!stale) body.replaceChildren(errorState(failure, load)); });
  };
  load();
  return () => { stale = true; };
}
