// Boot: hash routing between the five sections and one shared health poll.
import { api } from './api.js';
import * as control from './views/control.js';
import * as live from './views/live.js';
import * as decisions from './views/decisions.js';
import * as analytics from './views/analytics.js';
import * as replay from './views/replay.js';

const ROUTES = { control, live, decisions, analytics, replay };
const POLL_MS = 8000;

const view = document.getElementById('view');
const banner = document.getElementById('banner');
const status = document.getElementById('connection');
const listeners = new Set();
let health = { health: null, error: null };
let leave = null;

function publish(next) {
  const changed = JSON.stringify(next.health) !== JSON.stringify(health.health) || Boolean(next.error) !== Boolean(health.error);
  health = next;
  status.textContent = next.health ? 'Server online' : next.error ? 'Server unreachable' : 'Connecting…';
  status.dataset.state = next.health ? 'online' : next.error ? 'offline' : 'connecting';
  banner.hidden = !next.error;
  if (changed) listeners.forEach((listener) => listener(health));
}

async function poll() {
  try {
    publish({ health: await api.health(), error: null });
  } catch (error) {
    publish({ health: null, error });
  }
}

const context = {
  navigate(hash) {
    if (window.location.hash === hash) route();
    else window.location.hash = hash;
  },
  refresh: () => route(),
  onHealth(listener) {
    listeners.add(listener);
    listener(health);
    return () => listeners.delete(listener);
  },
};

/** On narrow screens the navigation scrolls sideways: keep the current section visible. */
function reveal(current) {
  const list = current.closest('ul');
  list.scrollLeft += current.getBoundingClientRect().left - list.getBoundingClientRect().left - 16;
}

function route() {
  const [path, query = ''] = window.location.hash.replace(/^#\/?/, '').split('?');
  const name = ROUTES[path] ? path : 'control';
  if (leave) leave();
  document.querySelectorAll('[data-route]').forEach((a) => {
    if (a.dataset.route === name) a.setAttribute('aria-current', 'page');
    else a.removeAttribute('aria-current');
  });
  reveal(document.querySelector(`[data-route="${name}"]`));
  view.replaceChildren();
  leave = ROUTES[name].render(view, context, new URLSearchParams(query)) || null;
  document.title = `REDLINE · ${view.querySelector('h1').textContent}`;
  window.scrollTo(0, 0);
}

document.getElementById('retry').addEventListener('click', poll);
document.getElementById('skip').addEventListener('click', () => view.focus());
window.addEventListener('hashchange', route);
publish(health);
route();
poll();
window.setInterval(poll, POLL_MS);
