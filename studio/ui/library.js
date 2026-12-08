// คลัง: every finished clip, character, scene and hook, as a dense 9:16 grid with filter chips and a details drawer.
import { api, fmtDur, go, h, icon, setBadge, toast } from './app.js';

const PAGE = 240;
const TABS = [
  { id: 'works', label: 'ผลงาน' },
  { id: 'characters', label: 'ตัวละคร' },
  { id: 'scenes', label: 'ฉาก' },
  { id: 'hooks', label: 'Hook' },
];
const CHIPS = [
  { id: 'all', label: 'ทั้งหมด' },
  { id: 'image', label: 'ภาพ' },
  { id: 'video', label: 'วิดีโอ' },
  { id: 'wait', label: 'รอโพสต์' },
  { id: 'posted', label: 'โพสต์แล้ว' },
];
const NOUN = { works: 'คลิป', characters: 'ตัวละคร', scenes: 'ฉาก', hooks: 'hook' };
const EMPTY = {
  works: ['ยังไม่มีคลิปในคลัง', 'คลิปที่ทำเสร็จจากหน้าสร้าง และตอนของซีรีส์ จะมาอยู่ที่นี่', 'สร้างคลิป', 'create'],
  characters: ['ยังไม่มีตัวละคร', 'เพิ่มรูปนายแบบ นางแบบ หรือตัวละครซีรีส์ แล้วจะเห็นที่นี่', 'ไปหน้าบัญชี', 'account'],
  scenes: ['ยังไม่มีฉาก', 'ซีรีส์ที่สร้างใหม่จะเก็บภาพฉากไว้ใช้ต่อทุกตอน', 'ไปหน้า Series', 'series'],
  hooks: ['ยังไม่มี hook', 'พาดหัวของคลิปที่ทำเสร็จจะรวมไว้ที่นี่', 'สร้างคลิป', 'create'],
};
const STATE_CLASS = { posted: 'posted', sched: 'sched', wait: 'wait', fail: 'fail' };

let drawerOpen = null;

export default {
  title: 'คลัง',
  tabs: TABS,
  leave() { closeDrawer(); },
  async render(view, ctx) {
    const p = ctx.params;
    const tab = ctx.tab || 'works';
    const f = CHIPS.some(c => c.id === p.f) ? p.f : 'all';
    const sort = ['new', 'old', 'title'].includes(p.sort) ? p.sort : 'new';
    const state = { offset: 0, total: 0, q: p.q || '' };

    const chips = h('div', { class: 'chips', role: 'group', 'aria-label': 'กรอง' });
    const input = h('input', { type: 'search', placeholder: 'ค้นหาชื่อสินค้า ผู้สร้าง หรือ hook', value: state.q, 'aria-label': 'ค้นหา' });
    const sortSel = h('select', { class: 'chip', 'aria-label': 'เรียง', onchange: e => go('library', { ...p, sort: e.target.value }, true) },
      h('option', { value: 'new', selected: sort === 'new' }, 'ใหม่สุดก่อน'),
      h('option', { value: 'old', selected: sort === 'old' }, 'เก่าสุดก่อน'),
      h('option', { value: 'title', selected: sort === 'title' }, 'เรียงตามชื่อ'));
    const bar = h('div', { class: 'lib-bar' }, chips, sortSel, h('label', { class: 'search' }, icon('i-search'), input));
    const grid = h('div', { class: 'grid', 'aria-busy': 'true' });
    const foot = h('div', { class: 'grid-foot' });
    view.append(bar, grid, foot);
    // skeleton while the first page loads
    grid.append(...Array.from({ length: 14 }, () => h('div', { class: 'tile skel' }, h('div', { class: 'cover' }))));

    let timer = 0;
    input.addEventListener('input', () => {
      clearTimeout(timer);
      timer = setTimeout(() => go('library', { ...p, tab, q: input.value.trim() }, true), 350);
    });

    async function load(more) {
      const qs = new URLSearchParams({ tab, f, sort, q: state.q, offset: more ? state.offset : 0, limit: PAGE });
      let r;
      try {
        r = await api('/api/studio/library?' + qs);
      } catch (e) {
        grid.replaceChildren();
        foot.replaceChildren(h('p', { class: 'err' }, 'โหลดคลังไม่สำเร็จ: ' + e.message));
        return;
      }
      if (tab === 'works') setBadge(r.counts.wait || 0);
      chips.replaceChildren(...CHIPS.filter(c => c.id === 'all' || r.counts[c.id] || c.id === f).map(c =>
        h('button', { type: 'button', class: 'chip', 'aria-pressed': String(c.id === f),
          onclick: () => go('library', { ...p, tab, f: c.id }, true) }, c.label, h('b', null, (r.counts[c.id] || 0).toLocaleString('th-TH')))));
      if (!more) grid.replaceChildren();
      grid.setAttribute('aria-busy', 'false');
      state.offset = (more ? state.offset : 0) + r.items.length;
      state.total = r.total;
      grid.append(...r.items.map(it => tile(it, tab)));
      foot.replaceChildren();
      if (!r.total) {
        const [t, s, b, to] = state.q || f !== 'all'
          ? ['ไม่พบรายการที่ตรงกับตัวกรอง', 'ลองล้างคำค้นหา หรือเลือก "ทั้งหมด"', 'ล้างตัวกรอง', null]
          : EMPTY[tab];
        foot.append(h('div', { class: 'empty' }, h('h2', null, t), h('p', null, s),
          h('button', { type: 'button', class: 'btn primary', onclick: () => to ? go(to) : go('library', { tab }) }, b)));
        return;
      }
      foot.append(h('span', null, `แสดง ${state.offset.toLocaleString('th-TH')} จาก ${state.total.toLocaleString('th-TH')} ${NOUN[tab]}`));
      if (state.offset < state.total) {
        foot.append(h('button', { type: 'button', class: 'btn', onclick: e => { e.target.disabled = true; load(true); } }, 'แสดงเพิ่ม'));
      }
    }
    await load(false);
    if (p.open) openDrawer(p.open);
  },
};

function tile(it, tab) {
  const isVideo = it.kind === 'video';
  const cover = h('div', { class: 'cover' },
    h('img', { src: it.thumb, alt: '', loading: 'lazy', decoding: 'async' }));
  if (tab === 'hooks') cover.append(h('span', { class: 'hook-text' }, it.title));
  if (isVideo) {
    cover.append(h('span', { class: 'play' }, icon('i-play')));
    if (it.dur) cover.append(h('span', { class: 'dur' }, fmtDur(it.dur)));
  }
  if (STATE_CLASS[it.status]) cover.append(h('span', { class: 'st ' + STATE_CLASS[it.status] }, it.status_th));
  if (it.look) cover.append(h('span', { class: 'look' }, 'ลุคใหม่'));
  return h('button', { type: 'button', class: 'tile', 'aria-label': `${it.title} ${it.status_th || ''}`.trim(),
    onclick: () => openDrawer(it.id) },
    cover,
    h('span', { class: 't' }, tab === 'hooks' ? it.creator : it.title),
    h('span', { class: 'who' }, tab === 'hooks' ? (it.status_th || '') : it.creator));
}

// ---------- details drawer ----------
function closeDrawer() {
  if (!drawerOpen) return;
  const { back, panel, from } = drawerOpen;
  panel.querySelectorAll('video').forEach(v => v.pause());
  back.remove();
  panel.remove();
  drawerOpen = null;
  document.removeEventListener('keydown', escClose);
  from?.focus?.();
}

function escClose(e) { if (e.key === 'Escape') closeDrawer(); }

async function openDrawer(id) {
  closeDrawer();
  const from = document.activeElement;
  const back = h('div', { class: 'drawer-back', onclick: closeDrawer });
  const body = h('div', { class: 'body' }, h('p', { class: 'muted' }, 'กำลังโหลด…'));
  const title = h('h2', null, '');
  const panel = h('aside', { class: 'drawer', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'รายละเอียด' },
    h('header', null, title, h('button', { type: 'button', class: 'icon-btn', 'aria-label': 'ปิด', onclick: closeDrawer }, icon('i-close'))),
    body);
  document.body.append(back, panel);
  drawerOpen = { back, panel, from };
  document.addEventListener('keydown', escClose);
  panel.querySelector('button').focus();
  let d;
  try {
    d = await api('/api/studio/library/item/' + encodeURIComponent(id));
  } catch (e) {
    body.replaceChildren(h('p', { class: 'err' }, 'เปิดรายการนี้ไม่ได้: ' + e.message));
    return;
  }
  const it = d.item;
  title.textContent = it.tab === 'hooks' ? it.creator : it.title;
  const media = it.media
    ? h('video', { src: it.media, poster: it.thumb, controls: true, playsinline: true, preload: 'metadata' })
    : h('img', { class: 'still', src: `/api/studio/library/cover/${encodeURIComponent(it.id)}.jpg`, alt: it.title });
  const info = h('dl', null);
  const row = (k, v) => { if (v !== null && v !== undefined && v !== '') info.append(h('dt', null, k), h('dd', null, v)); };
  if (it.tab === 'hooks') row('Hook', it.title);
  row('สถานะ', it.status_th);
  row('เวลาโพสต์', it.when);
  row('ผู้สร้าง', it.creator);
  row('ชุด', it.batch_name);
  row('ความยาว', it.dur ? fmtDur(it.dur) : '');
  if (d.variants) row('ลุค', d.variants.active === 'classic' ? 'แบบเดิม' : d.variants.active);
  const acts = h('div', { class: 'acts' });
  if (it.src === 'batch') {
    acts.append(
      h('button', { type: 'button', class: 'btn primary', onclick: () => { closeDrawer(); go('remix', { clip: `${it.bid}.${it.idx}` }); } },
        icon('i-remix'), 'Remix ลุคใหม่'),
      h('button', { type: 'button', class: 'btn', onclick: () => { closeDrawer(); go('clone', { clip: `${it.bid}.${it.idx}` }); } },
        icon('i-clone'), 'Clone ไปสินค้าอื่น'),
      h('button', { type: 'button', class: 'btn', onclick: () => { closeDrawer(); go('posts', { batch: it.bid }); } },
        icon('i-clock'), it.status === 'posted' ? 'ดูการโพสต์' : 'ตั้งเวลาโพสต์'));
  }
  if (it.src === 'drama') {
    acts.append(h('button', { type: 'button', class: 'btn primary', onclick: () => { closeDrawer(); go('series', { job: it.job }); } },
      icon('i-film'), 'เปิดในหน้า Series'));
  }
  if (it.media) acts.append(h('a', { class: 'btn', href: it.media + '?download=1', download: '' }, icon('i-down'), 'ดาวน์โหลด'));
  if (it.url) acts.append(h('a', { class: 'btn', href: it.url, target: '_blank', rel: 'noopener' }, 'เปิดโพสต์ในเพจ'));
  body.replaceChildren(media, acts, info);
  if (d.posts && d.posts.length) {
    body.append(h('div', null, h('h3', { class: 'drawer-h' }, 'การโพสต์'),
      h('ul', { class: 'post-list' }, d.posts.map(r => h('li', null,
        h('b', null, r.status), ' ', r.page || 'เพจหลัก', r.when_at ? ` · ${r.when_at}` : '', r.error ? h('div', { class: 'muted' }, r.error) : null)))));
  }
}

export function toastFail(e) { toast(e.message, true); }
