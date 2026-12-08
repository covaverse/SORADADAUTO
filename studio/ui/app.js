// SORADADAUTO Studio shell: menu, top bar, hash router (#/page?key=value), theme, task pill, toasts.
// Each page is a module ./<page>.js exporting default {title, tabs?, render(view, ctx)}.

export const PAGES = [
  { id: 'home', label: 'หน้าแรก', icon: 'i-home' },
  { id: 'products', label: 'สินค้า', icon: 'i-bag', mod: 'frame' },
  { id: 'create', label: 'สร้าง', icon: 'i-plus' },
  { id: 'library', label: 'คลัง', icon: 'i-grid' },
  { id: 'posts', label: 'โพสต์', icon: 'i-send', mod: 'frame' },
  { id: 'shop', label: 'ร้าน', icon: 'i-store' },
  { id: 'series', label: 'Series', icon: 'i-film' },
  { id: 'remix', label: 'Remix', icon: 'i-remix' },
  { id: 'voice', label: 'Voice', icon: 'i-mic' },
  { id: 'clone', label: 'Clone', icon: 'i-clone' },
  { id: 'hub', label: 'Creator Hub', icon: 'i-hub' },
  { id: 'assets', label: 'Library', icon: 'i-assets' },
];
export const FOOT = [
  { id: 'help', label: 'ช่วยเหลือ', icon: 'i-help' },
  { id: 'account', label: 'บัญชี', icon: 'i-user' },
];
const DOCK = ['home', 'create', 'library', 'posts'];
const ALL = [...PAGES, ...FOOT];

// ---------- small helpers ----------
export function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') el.className = v;
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v);
    else if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2), v);
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

export function icon(id, cls) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  if (cls) s.setAttribute('class', cls);
  s.setAttribute('aria-hidden', 'true');
  const u = document.createElementNS('http://www.w3.org/2000/svg', 'use');
  u.setAttribute('href', '#' + id);
  s.append(u);
  return s;
}

export async function api(path, opts = {}) {
  const o = { ...opts, headers: { ...(opts.headers || {}) } };
  if (o.json !== undefined) {
    o.method = o.method || 'POST';
    o.body = JSON.stringify(o.json);
    o.headers['Content-Type'] = 'application/json';
    delete o.json;
  }
  const r = await fetch(path, o);
  let data = null;
  try { data = await r.json(); } catch (e) { /* not JSON */ }
  if (!r.ok) throw new Error((data && (data.error || data.message)) || `เซิร์ฟเวอร์ตอบ ${r.status}`);
  return data;
}

let toastTimer = 0;
export function toast(msg, bad = false) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.className = 'toast' + (bad ? ' bad' : '');
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, bad ? 6000 : 3200);
}

export function fmtDur(s) {
  if (!s && s !== 0) return '';
  s = Math.round(s);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

export function fmtNum(n) {
  if (n === null || n === undefined || n === '') return '–';
  return Number(n).toLocaleString('th-TH');
}

// ---------- routing ----------
function parse() {
  const raw = location.hash.replace(/^#\/?/, '');
  const [path, query] = raw.split('?');
  const page = ALL.find(p => p.id === path) ? path : 'home';
  return { page, params: Object.fromEntries(new URLSearchParams(query || '')) };
}

export function go(page, params = {}, replace = false) {
  const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v !== null && v !== undefined)).toString();
  const url = `#/${page}${q ? '?' + q : ''}`;
  if (replace) {
    history.replaceState(history.state, '', url);
    route();
  } else {
    location.hash = url;
  }
}

// back/forward buttons: each history entry carries its position, so the buttons know when there is nowhere to go
function stamp() {
  const st = history.state || {};
  if (typeof st.n !== 'number') {   // a new entry: one step after the one we came from, and nothing ahead of it
    const prev = sessionStorage.getItem('studio.navpos');
    const n = prev === null ? 0 : Number(prev) + 1;
    history.replaceState({ ...st, n }, '');
    sessionStorage.setItem('studio.navmax', String(n));
  }
  const n = history.state.n;
  sessionStorage.setItem('studio.navpos', String(n));
  document.getElementById('go-back').disabled = n <= 0;
  document.getElementById('go-fwd').disabled = n >= Number(sessionStorage.getItem('studio.navmax') || 0);
}

const cache = {};
async function load(p) {
  const name = p.mod || p.id;
  if (!cache[name]) cache[name] = import(`./${name}.js`).then(m => m.default).catch(e => {
    console.error(`page module ${name}.js failed to load`, e);  // the page shows "can't open"; the reason goes here
    delete cache[name];  // a later visit tries again (e.g. after an update)
    return null;
  });
  return cache[name];
}

let current = null;
async function route() {
  stamp();
  const { page, params } = parse();
  const p = ALL.find(x => x.id === page);
  document.querySelectorAll('[data-page]').forEach(a => {
    if (a.dataset.page === page) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  document.getElementById('more-sheet').hidden = true;
  const view = document.getElementById('view');
  if (current && current.leave) try { current.leave(); } catch (e) { /* page cleanup */ }
  const mod = await load(p);
  current = mod;
  const title = (mod && (typeof mod.title === 'function' ? mod.title(p) : mod.title)) || p.label;
  document.getElementById('page-title').textContent = title;
  document.title = `${title} · SORADADAUTO Studio`;
  const tabs = (mod && (typeof mod.tabs === 'function' ? mod.tabs(params, p) : mod.tabs)) || [];
  const tab = params.tab && tabs.some(t => t.id === params.tab) ? params.tab : (tabs[0] && tabs[0].id);
  const bar = document.getElementById('page-tabs');
  bar.replaceChildren(...tabs.map(t => h('button', {
    type: 'button', role: 'tab', 'aria-selected': String(t.id === tab),
    onclick: () => go(page, { ...(t.keep ? params : {}), tab: t.id }),
  }, t.label)));
  view.replaceChildren();
  view.scrollTo?.(0, 0);
  window.scrollTo(0, 0);
  if (!mod) {
    view.append(h('div', { class: 'empty' }, h('h2', null, 'เปิดหน้านี้ไม่ได้'),
      h('p', null, 'ไฟล์ของหน้านี้ยังไม่อยู่ในเครื่อง ลองรีเฟรชหน้า หรืออัปเดตโปรแกรม')));
    return;
  }
  try {
    await mod.render(view, { page: p, params, tab, go, api, toast, h, icon });
  } catch (e) {
    console.error(e);
    view.append(h('p', { class: 'err' }, 'หน้านี้โหลดไม่สำเร็จ: ' + e.message));
  }
}

// ---------- menu ----------
function railItem(p) {
  return h('a', { class: 'item', href: `#/${p.id}`, 'data-page': p.id, title: p.label },
    icon(p.icon), h('span', null, p.label), p.id === 'library' ? h('i', { class: 'badge', id: 'lib-badge', hidden: true }) : null);
}

function buildMenu() {
  document.getElementById('rail').replaceChildren(...PAGES.map(railItem));
  document.getElementById('rail-foot').replaceChildren(...FOOT.map(railItem));
  const dock = document.getElementById('dock');
  dock.replaceChildren(
    ...DOCK.map(id => ALL.find(p => p.id === id)).map(p => h('a', { href: `#/${p.id}`, 'data-page': p.id }, icon(p.icon), p.label,
      p.id === 'library' ? h('i', { class: 'badge', id: 'dock-badge', hidden: true }) : null)),
    h('button', { type: 'button', 'aria-label': 'เมนูอื่น', onclick: () => {
      const s = document.getElementById('more-sheet');
      s.hidden = !s.hidden;
    } }, icon('i-more'), 'เพิ่มเติม'));
  document.getElementById('more-sheet').replaceChildren(
    ...ALL.filter(p => !DOCK.includes(p.id)).map(p => h('a', { href: `#/${p.id}`, 'data-page': p.id }, icon(p.icon), p.label)));
}

export function setBadge(n) {
  for (const id of ['lib-badge', 'dock-badge']) {
    const b = document.getElementById(id);
    if (!b) continue;
    b.hidden = !n;
    b.textContent = n > 99 ? '99+' : String(n);
  }
}

// ---------- theme ----------
function applyTheme(t) {
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem('studio.theme', t); } catch (e) { /* private mode */ }
  const b = document.getElementById('theme-btn');
  b.replaceChildren(icon(t === 'dark' ? 'i-sun' : 'i-moon'));
  b.setAttribute('aria-label', t === 'dark' ? 'ใช้ธีมสว่าง' : 'ใช้ธีมมืด');
  // embedded classic pages follow the theme (same origin: set it on their page, and where they read it at start)
  try { localStorage.setItem('ui:theme', t); } catch (e) { /* private mode */ }
  document.querySelectorAll('iframe[data-classic]').forEach(f => {
    try { f.contentDocument.documentElement.dataset.theme = t; } catch (e) { /* still loading */ }
  });
}

// ---------- background task pill ----------
async function pollLane() {
  if (document.hidden) return;
  try {
    const s = await api('/api/studio/status');
    const pill = document.getElementById('lane-pill');
    const run = (s.lane || []).find(t => t.status === 'running') || (s.lane || [])[0];
    pill.hidden = !run;
    if (run) {
      const last = (run.log || []).slice(-1)[0] || (run.status === 'queued' ? 'รอคิว' : 'กำลังทำ');
      pill.textContent = `${KIND[run.kind] || run.kind}: ${last}`;
      pill.title = pill.textContent;
    }
  } catch (e) { /* server busy or restarting */ }
}
const KIND = { restyle: 'เปลี่ยนลุคคลิป', recut: 'ตัดต่อใหม่', thumbs: 'ทำรูปย่อ', lookprev: 'ตัวอย่างลุค', studio: 'สตูดิโอ' };

async function refreshBadge() {
  try {
    const r = await api('/api/studio/library?limit=0');
    setBadge((r.counts && r.counts.wait) || 0);
  } catch (e) { /* the library API may not be ready yet */ }
}

// ---------- start ----------
buildMenu();
applyTheme(document.documentElement.dataset.theme || 'light');
document.getElementById('theme-btn').addEventListener('click', () =>
  applyTheme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'));
document.getElementById('go-back').addEventListener('click', () => history.back());
document.getElementById('go-fwd').addEventListener('click', () => history.forward());
document.addEventListener('keydown', e => {
  if (e.key === 'Escape') document.getElementById('more-sheet').hidden = true;
});
window.addEventListener('hashchange', route);
route();
pollLane();
setInterval(pollLane, 5000);
refreshBadge();
setInterval(refreshBadge, 60000);
