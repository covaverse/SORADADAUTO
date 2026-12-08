// Remix: a finished clip in another look. Product clips: render a look, compare it with the original, choose the
// version that gets posted. Drama episodes: re-edit in a drama look and compare (final.mp4 is never replaced).
import { api, fmtDur, go, h, icon, toast } from './app.js';
import { lookCard } from './create.js';

let poll = 0;

export default {
  title: 'Remix',
  leave() { clearTimeout(poll); },
  async render(view, ctx) {
    clearTimeout(poll);
    const p = ctx.params;
    if (p.clip && /^\d{8}-\d{6}\.\d+$/.test(p.clip)) return product(view, ...p.clip.split('.'));
    if (p.job && /^[A-Za-z0-9-]{1,80}$/.test(p.job)) return drama(view, p.job);
    return picker(view);
  },
};

// ---------- no clip chosen: pick one ----------
async function picker(view) {
  view.append(h('p', { class: 'lead' }, 'เลือกคลิปที่ทำเสร็จแล้ว เพื่อตัดต่อใหม่ในลุคอื่น เสียงพูดและภาพเดิมทั้งหมด ไม่ใช้โควตา meta.ai'));
  const grid = h('div', { class: 'grid' });
  view.append(grid);
  let r;
  try {
    r = await api('/api/studio/library?tab=works&limit=120');
  } catch (e) {
    view.append(h('p', { class: 'err' }, e.message));
    return;
  }
  const items = r.items.filter(it => it.src === 'batch' || it.src === 'drama');
  if (!items.length) {
    grid.replaceWith(h('div', { class: 'empty' }, h('h2', null, 'ยังไม่มีคลิปที่ทำเสร็จ'),
      h('p', null, 'สร้างคลิปก่อน แล้วกลับมาเปลี่ยนลุคได้ทุกเมื่อ'),
      h('button', { type: 'button', class: 'btn primary', onclick: () => go('create') }, 'สร้างคลิป')));
    return;
  }
  grid.append(...items.map(it => h('button', { type: 'button', class: 'tile',
    onclick: () => go('remix', it.src === 'batch' ? { clip: `${it.bid}.${it.idx}` } : { job: it.job }) },
  h('div', { class: 'cover' }, h('img', { src: it.thumb, alt: '', loading: 'lazy' }),
    it.dur ? h('span', { class: 'dur' }, fmtDur(it.dur)) : null, it.look ? h('span', { class: 'look' }, 'ลุคใหม่') : null),
  h('span', { class: 't' }, it.title), h('span', { class: 'who' }, it.creator))));
}

// ---------- a product clip ----------
async function product(view, bid, idx) {
  const base = `/api/studio/product/${bid}/${idx}`;
  let lookList;
  try {
    lookList = (await api('/api/studio/looks?kind=product')).looks || [];
  } catch (e) {
    view.append(h('p', { class: 'err' }, e.message));
    return;
  }
  const looks = [{ id: 'classic', label: 'แบบเดิม', desc: 'คลิปตามที่ระบบทำไว้', theme: { c1: '#e9e6ee', c2: '#cfc9d6' } }, ...lookList];
  const st = { sel: null };
  const head = h('div', { class: 'remix-head' });
  const gallery = h('div', { class: 'look-grid look-strip' });
  const stage = h('div', { class: 'remix-stage' });
  view.append(head, h('h2', { class: 'remix-h' }, 'เลือกลุค'), gallery, stage);

  async function refresh() {
    let v;
    try {
      v = await api(base + '/variants');
    } catch (e) {
      head.replaceChildren(h('p', { class: 'err' }, 'เปิดคลิปนี้ไม่ได้: ' + e.message));
      return;
    }
    if (!st.sel) st.sel = v.active || 'classic';
    head.replaceChildren(
      h('div', null, h('h2', { class: 'remix-title' }, v.title),
        h('p', { class: 'muted' }, 'กำลังใช้โพสต์: ', h('b', null, label(v.active)),
          v.can_swap ? '' : ` · ${v.why}`)),
      h('button', { type: 'button', class: 'btn', onclick: () => go('remix') }, 'เลือกคลิปอื่น'));
    const running = new Map((v.running || []).map(t => [t.look, t]));
    gallery.replaceChildren(...looks.map(lk => {
      const card = lookCard(lk, lk.id === st.sel, () => { st.sel = lk.id; refresh(); });
      const made = lk.id === 'classic' || (v.variants || {})[lk.id];
      const tag = running.has(lk.id) ? h('span', { class: 'look-state busy' }, running.get(lk.id).status === 'queued' ? 'รอคิว' : 'กำลังทำ')
        : lk.id === v.active ? h('span', { class: 'look-state on' }, 'ใช้อยู่')
          : made && lk.id !== 'classic' ? h('span', { class: 'look-state' }, 'ทำแล้ว') : null;
      if (tag) card.querySelector('.look-media').append(tag);
      return card;
    }));
    drawStage(v, running);
    if (running.size) poll = setTimeout(refresh, 3000);
  }

  function label(id) { return (looks.find(l => l.id === id) || { label: id || 'แบบเดิม' }).label; }

  function drawStage(v, running) {
    const sel = st.sel;
    const classicV = h('figure', null, h('video', { src: base + '/classic.mp4', controls: true, playsinline: true, preload: 'metadata' }),
      h('figcaption', null, 'แบบเดิม'));
    if (sel === 'classic') {
      stage.replaceChildren(h('div', { class: 'compare one' }, classicV),
        h('div', { class: 'acts' }, v.active !== 'classic'
          ? h('button', { type: 'button', class: 'btn primary', disabled: !v.can_swap, onclick: () => use('classic') }, 'กลับไปโพสต์แบบเดิม')
          : h('span', { class: 'muted' }, 'คลิปนี้ใช้แบบเดิมอยู่')));
      return;
    }
    const made = (v.variants || {})[sel];
    if (running.has(sel)) {
      const t = running.get(sel);
      stage.replaceChildren(h('div', { class: 'compare' }, classicV,
        h('figure', { class: 'pending' }, h('div', { class: 'pending-box' }, h('b', null, `กำลังตัดต่อ ${label(sel)}`),
          h('span', { class: 'muted' }, (t.log || []).slice(-1)[0] || 'รอคิว')), h('figcaption', null, label(sel)))));
      return;
    }
    if (!made) {
      stage.replaceChildren(h('div', { class: 'compare' }, classicV,
        h('figure', { class: 'pending' }, h('div', { class: 'pending-box' }, h('b', null, label(sel)),
          h('span', { class: 'muted' }, (looks.find(l => l.id === sel) || {}).desc || ''),
          h('button', { type: 'button', class: 'btn primary', onclick: () => make(sel, false) }, icon('i-remix'), 'ตัดต่อลุคนี้'),
          v.can_swap ? h('button', { type: 'button', class: 'btn', onclick: () => make(sel, true) }, 'ตัดต่อแล้วใช้โพสต์เลย') : null,
          h('span', { class: 'muted small' }, 'ใช้เวลาประมาณ 1 นาที')), h('figcaption', null, label(sel)))));
      return;
    }
    const files = made.files || {};
    const a = files.A || Object.values(files)[0];
    const nm = a.name;
    stage.replaceChildren(
      h('div', { class: 'compare' }, classicV,
        h('figure', null, h('video', { src: `${base}/out/${nm}.mp4`, poster: a.cover ? `${base}/cover/${nm}.jpg` : null, controls: true, playsinline: true, preload: 'metadata' }),
          h('figcaption', null, label(sel), a.size_mb ? ` · ${a.size_mb} MB` : ''))),
      h('div', { class: 'acts' },
        v.active === sel ? h('span', { class: 'ok-note' }, 'คลิปนี้โพสต์ด้วยลุคนี้')
          : h('button', { type: 'button', class: 'btn primary', disabled: !v.can_swap, onclick: () => use(sel) }, 'ใช้ลุคนี้โพสต์'),
        h('a', { class: 'btn', href: `${base}/out/${nm}.mp4`, download: '' }, icon('i-down'), 'ดาวน์โหลด'),
        h('a', { class: 'btn', href: `${base}/sheet/${nm}.jpg`, target: '_blank', rel: 'noopener' }, 'ภาพรวมทุกฉาก'),
        h('button', { type: 'button', class: 'btn', onclick: () => make(sel, false) }, 'ทำใหม่'),
        v.can_swap ? null : h('span', { class: 'muted' }, v.why)));
  }

  async function make(look, use) {
    try {
      await api(base + '/restyle', { json: { look, use } });
      toast(`เริ่มตัดต่อลุค ${label(look)}`);
    } catch (e) { toast(e.message, true); }
    refresh();
  }
  async function use(look) {
    try {
      await api(base + '/use', { json: { look } });
      toast(look === 'classic' ? 'กลับไปใช้แบบเดิมแล้ว' : `คลิปนี้จะโพสต์ด้วยลุค ${label(look)}`);
    } catch (e) { toast(e.message, true); }
    refresh();
  }
  await refresh();
}

// ---------- a drama episode ----------
async function drama(view, job) {
  const base = `/api/studio/drama/${job}`;
  const st = { sel: null };
  const head = h('div', { class: 'remix-head' });
  const gallery = h('div', { class: 'look-grid look-strip' });
  const stage = h('div', { class: 'remix-stage' });
  view.append(head, h('h2', { class: 'remix-h' }, 'เลือกลุคละคร'), gallery, stage);
  async function refresh() {
    let d;
    try {
      d = await api(base + '/edits');
    } catch (e) {
      head.replaceChildren(h('p', { class: 'err' }, 'เปิดตอนนี้ไม่ได้: ' + e.message));
      return;
    }
    const done = new Map((d.done || []).map(x => [x.look, x]));
    const running = new Map((d.running || []).map(t => [t.look, t]));
    st.sel = st.sel || (d.looks[0] && d.looks[0].id);
    head.replaceChildren(h('div', null, h('h2', { class: 'remix-title' }, `ตอน ${job}`),
      h('p', { class: 'muted' }, 'ตัดต่อตอนนี้ใหม่ในลุคต่างๆ ไฟล์ตอนเดิมไม่ถูกแทนที่')),
    h('button', { type: 'button', class: 'btn', onclick: () => go('remix') }, 'เลือกคลิปอื่น'));
    gallery.replaceChildren(...d.looks.map(lk => {
      const card = lookCard(lk, lk.id === st.sel, () => { st.sel = lk.id; refresh(); });
      const tag = running.has(lk.id) ? h('span', { class: 'look-state busy' }, 'กำลังทำ') : done.has(lk.id) ? h('span', { class: 'look-state' }, 'ทำแล้ว') : null;
      if (tag) card.querySelector('.look-media').append(tag);
      return card;
    }));
    const lk = d.looks.find(l => l.id === st.sel) || {};
    const orig = h('figure', null, h('video', { src: `/api/studio/library/media/d.${job}`, controls: true, playsinline: true, preload: 'metadata' }),
      h('figcaption', null, 'ตอนเดิม'));
    if (done.has(st.sel)) {
      const x = done.get(st.sel);
      stage.replaceChildren(h('div', { class: 'compare' }, orig,
        h('figure', null, h('video', { src: `${base}/out/${st.sel}.mp4`, controls: true, playsinline: true, preload: 'metadata' }),
          h('figcaption', null, `${lk.label} · ${x.size_mb} MB · ${fmtDur(x.dur)}`))),
      h('div', { class: 'acts' },
        h('a', { class: 'btn', href: `${base}/out/${st.sel}.mp4`, download: '' }, icon('i-down'), 'ดาวน์โหลด'),
        h('a', { class: 'btn', href: `${base}/sheet/${st.sel}.jpg`, target: '_blank', rel: 'noopener' }, 'ภาพรวมทุกฉาก'),
        h('button', { type: 'button', class: 'btn', onclick: () => recut(st.sel) }, 'ตัดต่อใหม่')));
    } else {
      stage.replaceChildren(h('div', { class: 'compare' }, orig,
        h('figure', { class: 'pending' }, h('div', { class: 'pending-box' },
          h('b', null, running.has(st.sel) ? `กำลังตัดต่อ ${lk.label}` : lk.label),
          h('span', { class: 'muted' }, running.has(st.sel) ? ((running.get(st.sel).log || []).slice(-1)[0] || 'รอคิว') : (lk.desc || '')),
          running.has(st.sel) ? null : h('button', { type: 'button', class: 'btn primary', onclick: () => recut(st.sel) }, icon('i-remix'), 'ตัดต่อลุคนี้'),
          h('span', { class: 'muted small' }, 'ตอนยาว 2 นาทีใช้เวลาประมาณ 4 นาที')), h('figcaption', null, lk.label))));
    }
    if (running.size) poll = setTimeout(refresh, 3000);
  }
  async function recut(look) {
    try {
      await api(base + '/recut', { json: { look } });
      toast('เริ่มตัดต่อใหม่แล้ว');
    } catch (e) { toast(e.message, true); }
    refresh();
  }
  await refresh();
}
