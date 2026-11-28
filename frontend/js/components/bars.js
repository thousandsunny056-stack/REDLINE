// Paired horizontal bars: the seller against the baseline for each buyer archetype.
import { el, svg } from '../dom.js';
import { fixed, signed, words } from '../format.js';

const W = 640;
const LABEL = 130;
const VALUE = 56;
const BAR = 13;
const GAP = 2;
const ROW = 2 * BAR + GAP + 18;

function bar(cls, y, value, max, text, show) {
  const width = Math.max(1, (Math.max(0, value) / max) * (W - LABEL - VALUE));
  const node = svg('g', { class: `point ${cls}`, tabindex: '0', 'aria-label': text },
    svg('rect', { class: 'hit', x: LABEL, y: y - 1, width: W - LABEL, height: BAR + 2 }),
    svg('path', {
      class: 'bar',
      d: `M${LABEL} ${y}h${Math.max(0, width - 4)}q4 0 4 4v${BAR - 8}q0 4 -4 4H${LABEL}Z`,
    }),
    svg('text', { x: LABEL + width + 8, y: y + BAR - 2 }, fixed(value, 1)), svg('title', null, text));
  node.addEventListener('pointerenter', () => show(text));
  node.addEventListener('focus', () => show(text));
  return node;
}

/** `rows`: [{name, seller, baseline, difference}] in score points. */
export function pairedBars(rows, sellerLabel, baselineLabel) {
  const max = Math.max(1, ...rows.flatMap((r) => [r.seller, r.baseline]));
  const readout = el('p', { class: 'chart-readout', 'aria-live': 'polite' }, 'Hover or focus a bar to read it.');
  const show = (text) => { readout.textContent = text; };
  const groups = rows.map((r, i) => {
    const y = i * ROW + 6;
    const note = `${words(r.name)}: paired difference ${signed(r.difference)} points`;
    return svg('g', null,
      svg('text', { class: 'row-label', x: 0, y: y + BAR + 4 }, words(r.name)),
      bar('series-seller', y, r.seller, max, `${sellerLabel} · ${note} · score ${fixed(r.seller)}`, show),
      bar('series-buyer', y + BAR + GAP, r.baseline, max, `${baselineLabel} · ${words(r.name)}: score ${fixed(r.baseline)}`, show));
  });
  return el('figure', { class: 'chart' },
    el('ul', { class: 'legend' },
      el('li', { class: 'series-seller' }, el('span', { class: 'swatch' }), sellerLabel),
      el('li', { class: 'series-buyer' }, el('span', { class: 'swatch' }), baselineLabel)),
    svg('svg', { viewBox: `0 0 ${W} ${rows.length * ROW}`, role: 'img', 'aria-label': 'Score by buyer archetype' }, groups),
    readout);
}
