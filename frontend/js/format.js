// Display formatting only. No value here is computed from anything but the number passed in.
const GROUPED = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });
export const NONE = '—';

export function number(value) {
  return typeof value === 'number' && Number.isFinite(value) ? GROUPED.format(value) : NONE;
}

export function rupees(value) {
  return typeof value === 'number' && Number.isFinite(value) ? `₹${GROUPED.format(value)}` : NONE;
}

export function fixed(value, places = 2) {
  return typeof value === 'number' && Number.isFinite(value) ? value.toFixed(places) : NONE;
}

export function signed(value, places = 2) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return NONE;
  const sign = value > 0 ? '+' : value < 0 ? '−' : '';
  return `${sign}${Math.abs(value).toFixed(places)}`;
}

export function percent(share) {
  return typeof share === 'number' && Number.isFinite(share) ? `${(100 * share).toFixed(1)}%` : NONE;
}

export function shortHash(hash) {
  return typeof hash === 'string' ? hash.slice(0, 12) : NONE;
}

export function clock(iso) {
  const when = new Date(iso);
  return Number.isNaN(when.getTime()) ? NONE
    : when.toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' });
}

export function words(value) {
  return typeof value === 'string' && value ? value.replace(/_/g, ' ') : NONE;
}
