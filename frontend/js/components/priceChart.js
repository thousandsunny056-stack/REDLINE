// Basket totals by round: seller offers against buyer bids. One axis, two series, a legend, hover and a table.
import { el, svg, table } from '../dom.js';
import { rupees } from '../format.js';
import { priceSeries } from '../model.js';

const W = 640;
const H = 260;
const PAD = { top: 16, right: 18, bottom: 34, left: 76 };
const SERIES = [
  { key: 'seller', label: 'Seller offer total', mark: 'circle' },
  { key: 'buyer', label: 'Buyer bid total', mark: 'square' },
  { key: 'deal', label: 'Deal', mark: 'diamond' },
];

function marker(kind, x, y) {
  if (kind === 'square') return svg('rect', { x: x - 4.5, y: y - 4.5, width: 9, height: 9 });
  if (kind === 'diamond') return svg('path', { d: `M${x} ${y - 8}L${x + 8} ${y}L${x} ${y + 8}L${x - 8} ${y}Z` });
  return svg('circle', { cx: x, cy: y, r: 5 });
}

function scales(points) {
  const values = points.flatMap((p) => SERIES.map((s) => p[s.key])).filter((v) => v !== null);
  const low = Math.min(...values);
  const high = Math.max(...values);
  const margin = (high - low) * 0.12 || Math.max(1, high * 0.05);
  const [min, max] = [Math.max(0, low - margin), high + margin];
  const first = points[0].round;
  const span = Math.max(1, points[points.length - 1].round - first);
  return {
    x: (round) => PAD.left + ((round - first) / span) * (W - PAD.left - PAD.right),
    y: (value) => PAD.top + (1 - (value - min) / (max - min)) * (H - PAD.top - PAD.bottom),
    ticks: [0, 1, 2, 3].map((i) => min + ((max - min) * i) / 3),
  };
}

function grid({ x, y, ticks }, points) {
  return svg('g', { class: 'chart-grid' },
    ticks.map((t) => [svg('line', { x1: PAD.left, x2: W - PAD.right, y1: y(t), y2: y(t) }),
      svg('text', { x: PAD.left - 10, y: y(t) + 4, 'text-anchor': 'end' }, rupees(Math.round(t)))]),
    points.map((p) => svg('text', { x: x(p.round), y: H - 12, 'text-anchor': 'middle' }, `R${p.round}`)));
}

function seriesLayer(series, points, { x, y }, show) {
  const values = points.filter((p) => p[series.key] !== null);
  const path = values.map((p, i) => `${i ? 'L' : 'M'}${x(p.round)} ${y(p[series.key])}`).join('');
  return svg('g', { class: `series series-${series.key}` },
    series.key !== 'deal' && values.length > 1 ? svg('path', { class: 'series-line', d: path }) : null,
    values.map((p) => {
      const text = `Round ${p.round} · ${series.label}: ${rupees(p[series.key])}`;
      const target = svg('g', { class: 'point', tabindex: '0', 'aria-label': text },
        svg('circle', { class: 'hit', cx: x(p.round), cy: y(p[series.key]), r: 13 }),
        marker(series.mark, x(p.round), y(p[series.key])), svg('title', null, text));
      target.addEventListener('pointerenter', () => show(text));
      target.addEventListener('focus', () => show(text));
      return target;
    }));
}

export function priceChart(entries) {
  const points = priceSeries(entries).filter((p) => SERIES.some((s) => p[s.key] !== null));
  if (!points.length) return el('p', { class: 'muted' }, 'No priced bid or offer yet.');
  const scale = scales(points);
  const readout = el('p', { class: 'chart-readout', 'aria-live': 'polite' }, 'Hover or focus a point to read it.');
  const show = (text) => { readout.textContent = text; };
  const changed = new Set(points.flatMap((p) => p.baskets)).size > 1;
  return el('figure', { class: 'chart' },
    el('ul', { class: 'legend' }, SERIES.map((s) => el('li', { class: `series-${s.key}` },
      svg('svg', { viewBox: '0 0 18 18', width: 14, height: 14, 'aria-hidden': 'true' }, marker(s.mark, 9, 9)),
      s.label))),
    svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': 'Basket totals by round' },
      grid(scale, points), SERIES.map((s) => seriesLayer(s, points, scale, show))),
    readout,
    changed ? el('p', { class: 'note' }, 'The basket changed during this negotiation: totals of different baskets are not comparable.') : null,
    el('details', null, el('summary', null, 'Table view'),
      table([{ label: 'Round', numeric: true }, ...SERIES.map((s) => ({ label: s.label, numeric: true }))],
        points.map((p) => [p.round, ...SERIES.map((s) => rupees(p[s.key]))]))));
}
