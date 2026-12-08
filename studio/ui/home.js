// Home: today's posts first (the thing that has to happen), then how long the queue lasts, what is ready,
// money, views for the week and the newest clips. Everything comes from the app's /api/dashboard.
import { api, fmtNum, go, h, icon } from './app.js';

const STATE = { live: 'posted', check: 'posted', scheduled: 'sched', waiting: 'wait', test: 'wait', failed: 'fail' };
const DAY = ['อา.', 'จ.', 'อ.', 'พ.', 'พฤ.', 'ศ.', 'ส.'];
const MONTH = ['ม.ค.', 'ก.พ.', 'มี.ค.', 'เม.ย.', 'พ.ค.', 'มิ.ย.', 'ก.ค.', 'ส.ค.', 'ก.ย.', 'ต.ค.', 'พ.ย.', 'ธ.ค.'];

function day(s) { // '2026-12-08' or '2026-12-08 12:00' -> Date (local)
  const [y, m, d] = String(s || '').slice(0, 10).split('-').map(Number);
  return y ? new Date(y, m - 1, d) : null;
}
const short = s => { const d = day(s); return d ? `${d.getDate()} ${MONTH[d.getMonth()]}` : ''; };
const baht = n => '฿' + Number(n || 0).toLocaleString('th-TH', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function postId(p) {
  if (/^\d{8}-\d{6}$/.test(p.batch || '')) return `b.${p.batch}.${p.idx || 0}`;
  if (/^[A-Za-z0-9-]{1,80}$/.test(p.batch || '')) return `d.${p.batch}`;
  return null;
}

export default {
  title: 'หน้าแรก',
  async render(view) {
    const top = h('section', { class: 'home-today', 'aria-busy': 'true' },
      h('div', { class: 'home-strip' }, [0, 1, 2].map(() => h('div', { class: 'home-slot skel' }))));
    view.append(top);
    let d;
    try {
      d = await api('/api/dashboard?days=7');
    } catch (e) {
      top.replaceWith(h('p', { class: 'err' }, 'โหลดหน้าแรกไม่ได้: ' + e.message));
      return;
    }
    top.removeAttribute('aria-busy');
    top.replaceChildren(...today(d));
    view.append(facts(d), views(d));
    const latest = h('section', { class: 'home-sec' });
    view.append(latest);
    newest(latest);
  },
};

// ---------- today's posts ----------
function today(d) {
  const posts = d.today || [];
  const now = day(d.now) || new Date();
  const head = h('div', { class: 'home-head' },
    h('h2', null, `วันนี้ ${DAY[now.getDay()]} ${now.getDate()} ${MONTH[now.getMonth()]}`),
    h('span', { class: 'muted' }, posts.length ? `${posts.length} โพสต์` : ''),
    h('span', { class: 'grow' }),
    h('button', { type: 'button', class: 'btn primary', onclick: () => go('create') }, icon('i-plus'), 'สร้างคลิป'));
  if (!posts.length) {
    return [head, h('div', { class: 'home-none' },
      h('p', null, 'วันนี้ยังไม่มีคลิปตั้งเวลาโพสต์'),
      h('button', { type: 'button', class: 'btn', onclick: () => go('posts') }, 'ตั้งเวลาโพสต์'))];
  }
  const strip = h('div', { class: 'home-strip' }, posts.map(p => {
    const id = postId(p);
    const st = STATE[p.state] || '';
    return h('button', { type: 'button', class: 'home-slot', 'aria-label': `${p.time} ${p.name || p.title} ${p.status}`,
      onclick: () => (id ? go('library', { open: id }) : go('posts')) },
    h('span', { class: 'home-time' }, p.time || ''),
    h('span', { class: 'cover' },
      h('img', { src: id ? `/api/studio/library/thumb/${id}.jpg` : p.cover, alt: '', loading: 'lazy',
        onerror: e => { if (p.cover && !e.target.dataset.fb) { e.target.dataset.fb = '1'; e.target.src = p.cover; } } }),
      h('span', { class: 'st ' + st }, p.status || '')),
    h('span', { class: 't' }, p.name || p.title || ''),
    h('span', { class: 'who' }, p.page || ''),
    p.error ? h('span', { class: 'home-err' }, p.error) : null);
  }));
  return [head, strip];
}

// ---------- the numbers that need action ----------
function facts(d) {
  const q = d.queue || {}, st = d.stock || {}, m = d.money || {}, held = d.held || {};
  const cell = (label, value, sub, page, params) => h('button', { type: 'button', class: 'home-fact', onclick: () => go(page, params || {}) },
    h('span', { class: 'lab' }, label), h('b', null, value), h('span', { class: 'sub' }, sub));
  const left = q.days_left;
  return h('section', { class: 'home-facts', 'aria-label': 'สรุป' },
    cell('คิวโพสต์เหลือ', left || left === 0 ? `${fmtNum(left)} วัน` : '–',
      q.scheduled ? `ตั้งเวลาไว้ ${fmtNum(q.scheduled)} คลิป ถึง ${short(q.until)}` : 'ยังไม่มีคลิปตั้งเวลา', 'posts'),
    cell('คลิปพร้อมโพสต์', fmtNum(held.ready || 0),
      held.decide ? `${fmtNum(held.decide)} คลิปรอคุณตัดสินใจ` : 'ยังไม่ได้ตั้งเวลา', 'library', { f: 'wait' }),
    cell('สินค้าพร้อมทำคลิป', fmtNum(st.ready || 0),
      st.fetching ? `กำลังดึงข้อมูลอีก ${fmtNum(st.fetching)}` : (st.failed ? `ดึงไม่สำเร็จ ${fmtNum(st.failed)}` : 'จากสต็อกสินค้า'), 'products'),
    cell('ค่าคอมที่ได้แล้ว', baht(m.paid),
      `${fmtNum(m.orders || 0)} ออเดอร์จาก ${fmtNum(m.clicks || 0)} คลิก${m.pending ? `, รอยืนยัน ${baht(m.pending)}` : ''}`, 'shop'));
}

// ---------- views, last 7 days: one series, one bar per day ----------
function views(d) {
  const rows = (d.daily || []).map(r => ({ ...r, views: Number(r.views) || 0, posts: Number(r.posts) || 0 }));
  const sec = h('section', { class: 'home-sec' }, h('div', { class: 'home-head' }, h('h2', null, 'ยอดวิว 7 วัน'),
    d.views && d.views.total ? h('span', { class: 'muted' }, `รวม ${fmtNum(d.views.total)} วิว`) : null));
  const max = Math.max(0, ...rows.map(r => r.views));
  if (!rows.length || !max) {
    sec.append(h('div', { class: 'home-none' }, h('p', null, 'ยังไม่มียอดวิวในสัปดาห์นี้ ยอดวิวจะขึ้นเมื่อระบบอ่านสถิติจากเพจ'),
      h('button', { type: 'button', class: 'btn', onclick: () => go('shop') }, 'ดูสถิติร้าน')));
    return sec;
  }
  const peak = rows.reduce((a, b) => (b.views > a.views ? b : a));
  const tip = h('div', { class: 'chart-tip', hidden: true, role: 'status' });
  const show = (r, el) => {
    tip.replaceChildren(h('b', null, `${fmtNum(r.views)} วิว`),
      h('span', null, `${DAY[day(r.date).getDay()]} ${short(r.date)}`), h('span', null, `โพสต์ ${fmtNum(r.posts)} คลิป`));
    tip.hidden = false;
    const b = el.getBoundingClientRect(), p = plot.getBoundingClientRect();
    tip.style.left = `${b.left - p.left + b.width / 2}px`;
  };
  const plot = h('div', { class: 'chart-plot' }, rows.map(r => {
    const el = h('button', { type: 'button', class: 'chart-col', 'aria-label': `${short(r.date)} ${fmtNum(r.views)} วิว`,
      onpointerenter: () => show(r, el), onfocus: () => show(r, el), onpointerleave: () => { tip.hidden = true; }, onblur: () => { tip.hidden = true; } },
    r === peak ? h('span', { class: 'chart-val' }, fmtNum(r.views)) : null,
    r.views ? h('span', { class: 'chart-bar', style: { height: `${Math.max(2, (r.views / max) * 100)}%` } }) : null);
    return el;
  }), tip);
  const axis = h('div', { class: 'chart-axis', 'aria-hidden': 'true' }, rows.map(r => h('span', null, DAY[day(r.date).getDay()])));
  const table = h('table', { class: 'sr-only' }, h('caption', null, 'ยอดวิวรายวัน'),
    h('tr', null, h('th', null, 'วัน'), h('th', null, 'วิว'), h('th', null, 'โพสต์')),
    rows.map(r => h('tr', null, h('td', null, short(r.date)), h('td', null, fmtNum(r.views)), h('td', null, fmtNum(r.posts)))));
  sec.append(h('div', { class: 'chart' }, plot, axis), table);
  return sec;
}

// ---------- newest clips ----------
async function newest(sec) {
  sec.append(h('div', { class: 'home-head' }, h('h2', null, 'ล่าสุดในคลัง'), h('span', { class: 'grow' }),
    h('button', { type: 'button', class: 'btn', onclick: () => go('library') }, 'ดูทั้งหมด')));
  let r;
  try {
    r = await api('/api/studio/library?tab=works&limit=7');
  } catch (e) {
    sec.append(h('p', { class: 'err' }, e.message));
    return;
  }
  if (!r.items.length) {
    sec.append(h('div', { class: 'home-none' }, h('p', null, 'ยังไม่มีคลิปในคลัง')));
    return;
  }
  sec.append(h('div', { class: 'grid home-row' }, r.items.map(it => h('button', { type: 'button', class: 'tile',
    onclick: () => go('library', { open: it.id }) },
  h('div', { class: 'cover' }, h('img', { src: it.thumb, alt: '', loading: 'lazy' }),
    h('span', { class: 'play' }, icon('i-play')), it.look ? h('span', { class: 'look' }, 'ลุคใหม่') : null),
  h('span', { class: 't' }, it.title), h('span', { class: 'who' }, it.creator)))));
}
