// Choose a recorded negotiation: one this browser knows, or any session id typed in.
import { button, el } from '../dom.js';
import { clock, words } from '../format.js';
import { store } from '../store.js';

const VALID = /^[A-Za-z0-9_-]{1,64}$/;

export function sessionPicker(selected, open) {
  const error = el('p', { class: 'form-error', role: 'alert' });
  const known = store.sessions();
  const select = el('select', { id: 'known', onChange: (e) => { if (e.target.value) open(e.target.value); } },
    el('option', { value: '' }, known.length ? 'Choose a session from this browser' : 'No sessions from this browser yet'),
    known.map((r) => el('option', { value: r.id }, `${r.id} · ${clock(r.startedAt)} · ${words(r.ended || r.status)}`)));
  select.value = known.some((r) => r.id === selected) ? selected : '';
  const input = el('input', { id: 'session-id', type: 'text', placeholder: 's-…', value: selected || '', autocomplete: 'off' });
  const submit = (event) => {
    event.preventDefault();
    const id = input.value.trim();
    if (VALID.test(id)) open(id);
    else error.textContent = 'Enter a session id: letters, digits, “-” and “_”.';
  };
  return el('form', { class: 'session-picker', onSubmit: submit },
    el('label', { for: 'known' }, 'Recorded sessions'), select,
    el('label', { for: 'session-id' }, 'Or enter a session id'),
    el('div', { class: 'inline' }, input, button('Load', null, { kind: 'primary', type: 'submit' })), error);
}
