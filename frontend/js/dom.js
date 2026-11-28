// Small DOM builders. All data reaches the page as text nodes, never as markup.
const SVG_NS = 'http://www.w3.org/2000/svg';

function append(node, children) {
  for (const child of children.flat(Infinity)) {
    if (child === null || child === undefined || child === false) continue;
    node.append(child instanceof Node ? child : document.createTextNode(String(child)));
  }
  return node;
}

function assign(node, props) {
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key.startsWith('on')) node.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key === 'value') node.value = value;
    else node.setAttribute(key, value === true ? '' : String(value));
  }
  return node;
}

export function el(tag, props, ...children) {
  const node = assign(document.createElement(tag), props);
  append(node, children);
  if (tag === 'select' && props && props.value !== undefined) node.value = props.value;
  return node;
}

export function svg(tag, props, ...children) {
  return append(assign(document.createElementNS(SVG_NS, tag), props), children);
}

export function panel({ title, kicker, aside, cls = '' }, ...children) {
  const head = title ? el('header', { class: 'panel-head' },
    el('div', null, kicker ? el('p', { class: 'kicker' }, kicker) : null, el('h2', null, title)), aside) : null;
  return el('section', { class: `panel ${cls}` }, head, children);
}

export function pageHead(index, title, lede, ...actions) {
  return el('header', { class: 'page-head' },
    el('div', null, el('p', { class: 'kicker' }, index), el('h1', null, title), el('p', { class: 'lede' }, lede)),
    el('div', { class: 'actions' }, actions));
}

export function table(columns, rows, { caption, empty = 'Nothing recorded.' } = {}) {
  if (!rows.length) return el('p', { class: 'muted' }, empty);
  const cell = (tag, column, content) => el(tag, { class: column.numeric ? 'num' : null }, content);
  return el('div', { class: 'table-wrap' }, el('table', null,
    caption ? el('caption', null, caption) : null,
    el('thead', null, el('tr', null, columns.map((c) => cell('th', c, c.label)))),
    el('tbody', null, rows.map((row) => el('tr', null, row.map((value, i) => cell('td', columns[i], value)))))));
}

export function facts(pairs) {
  return el('dl', { class: 'facts' },
    pairs.map(([term, value]) => el('div', null, el('dt', null, term), el('dd', null, value))));
}

export function badge(label, tone = 'plain') {
  return el('span', { class: `badge badge-${tone}` }, label);
}

export function button(label, onClick, { kind = 'secondary', disabled = false, type = 'button' } = {}) {
  return el('button', { type, class: `btn btn-${kind}`, disabled, onClick }, label);
}

export function link(label, href, cls = 'text-link') {
  return el('a', { href, class: cls }, label);
}

export function loading(label = 'Loading…') {
  return el('div', { class: 'state', role: 'status' }, el('p', null, label));
}

export function emptyState(title, hint, ...actions) {
  return el('div', { class: 'state' }, el('h3', null, title), el('p', null, hint),
    el('div', { class: 'actions' }, actions));
}

export function errorState(error, retry) {
  return el('div', { class: 'state state-error', role: 'alert' },
    el('h3', null, error.code === 'disconnected' ? 'Server unreachable' : 'That did not work'),
    el('p', null, error.message), el('p', { class: 'muted mono' }, `code: ${error.code || 'client_error'}`),
    retry ? el('div', { class: 'actions' }, button('Try again', retry)) : null);
}
