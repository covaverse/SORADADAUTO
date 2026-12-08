// สร้าง: make product clips from the stock in a clip format and an edit look (the batch is the app's own
// /api/stock/make; the look is applied to each clip as it finishes). Series and the detailed classic form are tabs.
import { api, go, h, icon, toast } from './app.js';
import { classicFrame } from './frame.js';

const TABS = [
  { id: 'clips', label: 'คลิปสินค้า' },
  { id: 'series', label: 'ซีรีส์' },
  { id: 'classic', label: 'ฟอร์มละเอียด' },
];

function saved(k, d) { try { return localStorage.getItem(k) || d; } catch (e) { return d; } }
function save(k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } }

export function lookCard(lk, selected, onpick) {
  const th = lk.theme || {};
  const sw = h('div', { class: 'look-swatch', style: {
    background: `linear-gradient(160deg, ${th.c1 || th.acc || '#ddd'} 0%, ${th.c2 || th.acc2 || th.acc || '#bbb'} 100%)` } },
  h('span', { class: 'look-name' }, lk.label));
  const media = h('div', { class: 'look-media' });
  if (lk.preview) {
    const img = h('img', { src: `/api/studio/looks/${lk.id}/preview.jpg`, alt: '', loading: 'lazy' });
    media.append(img);
    let vid = null;
    media.addEventListener('mouseenter', () => {
      if (!vid) {
        vid = h('video', { src: `/api/studio/looks/${lk.id}/preview.mp4`, muted: true, loop: true, playsinline: true });
        vid.muted = true;
        media.append(vid);
      }
      vid.play().catch(() => {});
    });
    media.addEventListener('mouseleave', () => vid && vid.pause());
  } else {
    media.append(sw);
  }
  return h('button', { type: 'button', class: 'look-card', 'aria-pressed': String(selected), onclick: onpick },
    media, h('b', null, lk.label), h('span', { class: 'muted' }, lk.desc || ''));
}

export default {
  title: 'สร้าง',
  tabs: TABS,
  async render(view, ctx) {
    if (ctx.tab === 'series') { go('series'); return; }
    if (ctx.tab === 'classic') { view.append(classicFrame('#/make', 'ฟอร์มละเอียด')); return; }

    let stock, lookList;
    try {
      [stock, lookList] = await Promise.all([api('/api/stock'), api('/api/studio/looks?kind=product')]);
    } catch (e) {
      view.append(h('p', { class: 'err' }, 'โหลดข้อมูลสร้างคลิปไม่สำเร็จ: ' + e.message));
      return;
    }
    const styles = stock.styles || [];
    const p = ctx.params;   // Creator Hub's guide opens this page with a format (style) or a story angle chosen
    const st = {
      style: styles.some(s => s.key === p.style) ? p.style
        : styles.some(s => s.key === saved('ez:style')) ? saved('ez:style') : (styles[0] && styles[0].key),
      look: saved('studio.look', 'classic'),
      angle: (stock.story_types || []).some(t => t.key === p.angle) ? p.angle : '',
      three: false,
      n: Math.min(5, (stock.ready || []).length) || 1,
      pick: new Set(),
    };
    const looks = [{ id: 'classic', label: 'แบบเดิม', desc: 'ตัดต่อแบบที่ใช้อยู่ทุกวัน ไม่เพิ่มขั้นตอน', theme: { c1: '#e9e6ee', c2: '#cfc9d6' } },
      ...(lookList.looks || [])];
    if (!looks.some(l => l.id === st.look)) st.look = 'classic';

    // 1. format
    const styleBox = h('div', { class: 'opt-grid' });
    const drawStyles = () => styleBox.replaceChildren(...styles.map(s => h('button', {
      type: 'button', class: 'opt', 'aria-pressed': String(s.key === st.style),
      onclick: () => { st.style = s.key; save('ez:style', s.key); drawStyles(); drawSum(); },
    }, h('b', null, s.label), s.desc ? h('span', { class: 'muted' }, s.desc) : null)));
    drawStyles();
    const storySel = h('select', { class: 'field', onchange: e => { st.angle = e.target.value; drawSum(); } },
      h('option', { value: '' }, 'ให้ระบบเลือกแบบเล่าให้'),
      ...(stock.story_types || []).map(t => h('option', { value: t.key, selected: t.key === st.angle }, t.label)));
    const three = h('input', { type: 'checkbox', onchange: e => { st.three = e.target.checked; drawSum(); } });

    // 2. look
    const lookBox = h('div', { class: 'look-grid look-strip' });
    const drawLooks = () => lookBox.replaceChildren(...looks.map(lk => lookCard(lk, lk.id === st.look, () => {
      st.look = lk.id; save('studio.look', lk.id); drawLooks(); drawSum();
    })));
    drawLooks();

    // 3. products
    const ready = stock.ready || [];
    const prodBox = h('div', { class: 'prod-grid' });
    const nInput = h('input', { type: 'number', class: 'field num', min: 1, max: Math.max(1, ready.length), value: st.n,
      'aria-label': 'จำนวนสินค้า', oninput: e => { st.n = Math.max(1, Math.min(ready.length || 1, Number(e.target.value) || 1)); drawSum(); } });
    const drawProds = () => prodBox.replaceChildren(...ready.map(p => h('button', {
      type: 'button', class: 'prod', 'aria-pressed': String(st.pick.has(p.id)),
      onclick: () => { st.pick.has(p.id) ? st.pick.delete(p.id) : st.pick.add(p.id); drawProds(); drawSum(); },
    }, h('img', { src: p.img, alt: '', loading: 'lazy' }), h('span', { class: 't' }, p.title),
      h('span', { class: 'muted' }, [p.rating ? `★ ${p.rating}` : '', p.sold ? `ขาย ${p.sold}` : '', p.commission ? `ค่าคอม ${p.commission}` : '']
        .filter(Boolean).join('  ')))));
    drawProds();

    // summary + start
    const sum = h('p', { class: 'make-sum' });
    const startBtn = h('button', { type: 'button', class: 'btn primary big', onclick: start }, 'เริ่มทำคลิป');
    function count() { return (st.pick.size || Math.min(st.n, ready.length)) * (st.three ? 3 : 1); }
    function drawSum() {
      const s = styles.find(x => x.key === st.style);
      const lk = looks.find(x => x.id === st.look);
      sum.replaceChildren(
        h('b', null, `${count()} คลิป`), ` แนว ${s ? s.label : '–'} · ลุค ${lk ? lk.label : 'แบบเดิม'}`,
        st.pick.size ? ` · สินค้าที่เลือก ${st.pick.size} ตัว` : ` · สินค้าค่าคอมสูงสุด ${Math.min(st.n, ready.length)} ตัวจากสต็อก`);
      startBtn.disabled = !ready.length || !st.style;
    }
    drawSum();

    async function start() {
      const s = styles.find(x => x.key === st.style);
      const lk = looks.find(x => x.id === st.look);
      if (!confirm(`ทำ ${count()} คลิป แนว "${s.label}" ลุค "${lk.label}"?` +
          (st.look !== 'classic' ? '\nคลิปที่เสร็จแล้วจะถูกตัดต่อในลุคนี้อีกรอบ (ประมาณ 1 นาทีต่อคลิป) ก่อนตั้งเวลาโพสต์' : ''))) return;
      startBtn.disabled = true;
      try {
        const r = await api('/api/stock/make', { json: { style: st.style, n: st.n, ids: [...st.pick], angles: st.three ? 3 : 1, angle: st.angle || null } });
        if (st.look !== 'classic') await api('/api/studio/product/batch-look', { json: { batch: r.id, look: st.look } });
        toast(`เริ่มทำ ${r.count} คลิปแล้ว ใช้เวลาประมาณ 6-8 นาทีต่อคลิป`);
        go('library');
      } catch (e) {
        toast(e.message, true);
        startBtn.disabled = false;
      }
    }

    view.append(
      h('section', { class: 'make-sec' }, h('h2', null, 'แนวคลิป'), styleBox,
        h('div', { class: 'row-opts' }, h('label', null, 'แบบเล่า ', storySel),
          h('label', { class: 'check' }, three, 'สินค้าละ 3 แบบเล่า'))),
      h('section', { class: 'make-sec' }, h('h2', null, 'ลุคตัดต่อ'),
        h('p', { class: 'muted' }, 'เลือกหน้าตาพาดหัว ป้ายจุดเด่น ซับ สี และเพลงของคลิป เสียงพูดยังเป็นเสียงจาก meta เหมือนเดิม'), lookBox),
      h('section', { class: 'make-sec' }, h('h2', null, `สินค้าในสต็อก (${ready.length})`),
        ready.length
          ? h('p', { class: 'muted' }, 'แตะเพื่อเลือกสินค้าเอง หรือไม่เลือกเลยแล้วให้ระบบหยิบสินค้าค่าคอมสูงสุด ', nInput, ' ตัว')
          : h('div', { class: 'empty' }, h('h2', null, 'สต็อกยังว่าง'), h('p', null, 'เติมลิงก์สินค้าที่หน้าสินค้าก่อน แล้วกลับมาสร้างคลิป'),
            h('button', { type: 'button', class: 'btn primary', onclick: () => go('products') }, icon('i-bag'), 'ไปหน้าสินค้า')),
        prodBox),
      h('div', { class: 'make-bar' }, sum, startBtn));
  },
};
