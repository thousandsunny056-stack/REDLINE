// The referee's final outcome, exactly as returned by the API.
import { badge, el, facts, panel } from '../dom.js';
import { number, rupees, words } from '../format.js';
import { basketTable, violationList } from './transcript.js';

const TONE = { deal: 'good', void_deal: 'bad', deadlock: 'bad', buyer_walked: 'plain', seller_walked: 'plain' };

export function outcomeBadge(ended) {
  return ended ? badge(words(ended), TONE[ended] || 'plain') : badge('open', 'open');
}

export function outcomePanel(outcome, ...actions) {
  return panel({ title: 'Final outcome', kicker: 'Official referee', cls: 'panel-outcome', aside: outcomeBadge(outcome.ended) },
    facts([
      ['Deal total', rupees(outcome.deal_total)],
      ['Seller turns', number(outcome.rounds)],
      ['Violations', number(outcome.violations.length)],
    ]),
    outcome.deal ? basketTable(outcome.deal) : el('p', { class: 'muted' }, 'No deal was made.'),
    violationList(outcome.violations),
    el('p', { class: 'muted' }, 'No score is given: scoring needs a buyer limit, which an operator session does not have.'),
    actions.length ? el('div', { class: 'actions' }, actions) : null);
}
