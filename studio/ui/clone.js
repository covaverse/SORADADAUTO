// Clone: make other products the way a clip that did well was made: the same format, story angle, length,
// presenter, voice and look. The source picker puts the clips with the most views first. Starting a clone makes
// new clips, so it uses meta.ai quota like any batch, and it always asks first.
import { api, fmtDur, fmtNum, go, h, icon, toast } from './app.js';
import { lookCard } from './create.js';

const CLIP_RE = /^\d{8}-\d{6}\.\d+$/;

export default {
  title: 'Clone',
  async render(view, ctx) {
    const p = ctx.params;
    if (p.clip && CLIP_RE.test(p.clip)) return recipe(view, ...p.clip.split('.'));
    return sources(view);
  },
};

function compact(n) {
  if (n === null || n === undefined) return '';
  if (n >= 1e6) return (n / 1e6).toFixed(n >= 1e7 ? 0 : 1).replace(/\.0$/, '') + 'M';
  if (n >= 1e3) return (n / 1e3).toFixed(n >= 1e4 ? 0 : 1).replace(/\.0$/, '') + 'K';
  return String(n);
}

// ---------- step 1: pick the clip to copy ----------
async function sources(view) {
  const lead = h('p', { class: 'lead' }, 'เลือกคลิปต้นแบบ แล้วทำสินค้าตัวอื่นด้วยสูตรเดียวกัน ทั้งแนวคลิป แบบเล่า ความยาว พรีเซนเตอร์ เสียง และลุค');
  const note = h('p', { class: 'muted small' });
  const grid = h('div', { class: 'grid' }, ...Array.from({ length: 7 }, () => h('div', { class: 'tile skel' }, h('div', { class: 'cover' }))));
  view.append(lead, note, grid);
  let r;
  try {
    r = await api('/api/studio/clone/sources?limit=120');
  } catch (e) {
    grid.replaceWith(h('p', { class: 'err' }, 'โหลดคลิปไม่สำเร็จ: ' + e.message));
    return;
  }
  if (!r.items.length) {
    grid.replaceWith(h('div', { class: 'empty' }, h('h2', null, 'ยังไม่มีคลิปสินค้าที่ทำเสร็จ'),
      h('p', null, 'ทำคลิปสินค้าก่อน แล้วกลับมาเลือกคลิปที่ได้ผลดีเป็นต้นแบบ'),
      h('button', { type: 'button', class: 'btn primary', onclick: () => go('create') }, 'สร้างคลิป')));
    return;
  }
  note.textContent = r.with_stats
    ? `เรียงจากยอดวิวมากที่สุด (มียอดวิว ${fmtNum(r.with_stats)} จาก ${fmtNum(r.total)} คลิป)`
    : 'ยังไม่มียอดวิวจาก Facebook จึงเรียงจากคลิปใหม่ที่สุดก่อน';
  grid.replaceChildren(...r.items.map(it => h('button', {
    type: 'button', class: 'tile', onclick: () => go('clone', { clip: `${it.bid}.${it.idx}` }),
  },
  h('div', { class: 'cover' }, h('img', { src: it.thumb, alt: '', loading: 'lazy' }),
    it.views !== null ? h('span', { class: 'st views' }, `${compact(it.views)} วิว`) : null,
    it.orders ? h('span', { class: 'look' }, `${it.orders} ออเดอร์`) : null,
    it.dur ? h('span', { class: 'dur' }, fmtDur(it.dur)) : null),
  h('span', { class: 't' }, it.title),
  h('span', { class: 'who' }, [it.format_label, it.angle_label].filter(Boolean).join(' · ') || it.creator))));
}

// ---------- step 2: the recipe, the products, start ----------
async function recipe(view, bid, idx) {
  let plan, stock, lookList, item;
  try {
    [plan, stock, lookList, item] = await Promise.all([
      api(`/api/studio/clone/${bid}/${idx}`), api('/api/stock'), api('/api/studio/looks?kind=product'),
      api(`/api/studio/library/item/b.${bid}.${idx}`).catch(() => null)]);
  } catch (e) {
    view.append(h('p', { class: 'err' }, 'เปิดคลิปต้นแบบไม่ได้: ' + e.message),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'btn', onclick: () => go('clone') }, 'เลือกคลิปอื่น')));
    return;
  }
  const s = plan.settings || {};
  const looks = [{ id: 'classic', label: 'แบบเดิม', desc: 'ตัดต่อแบบที่ใช้อยู่ทุกวัน', theme: { c1: '#e9e6ee', c2: '#cfc9d6' } }, ...(lookList.looks || [])];
  const startLook = looks.some(l => l.id === plan.active_look) && plan.active_look !== 'classic' ? plan.active_look
    : looks.some(l => l.id === s.look) ? s.look : 'classic';
  const ready = stock.ready || [];
  const st = { look: startLook, pick: new Set() };

  // the source clip and its recipe
  const media = item && item.item && item.item.media;
  const facts = [
    ['แนวคลิป', plan.format_label || 'ตั้งค่าเอง (ไม่ใช่แนวสำเร็จรูป)'],
    ['แบบเล่า', plan.angle_label || 'ให้ระบบเลือก'],
    ['ความยาว', s.seconds ? `ประมาณ ${s.seconds} วินาที` : 'ตามแนวคลิป'],
    ['คนในคลิป', plan.model_name || (s.model_id ? `#${s.model_id}` : 'ไม่มีคน')],
    ['เสียง', s.voice === 'meta' || !s.voice ? `meta.ai${s.voice_style ? ' · ' + s.voice_style : ''}` : `${s.voice}${s.voice_style ? ' · ' + s.voice_style : ''}`],
    ['พาดหัว', ({ keyword: 'เน้นคำเด็ด', full: 'เต็มประโยค', none: 'ไม่มีพาดหัว' })[s.hl_style] || s.hl_style || 'เน้นคำเด็ด'],
    ['ลงเพจ', plan.page_name || (s.page_id ? `เพจ #${s.page_id}` : '–')],
  ];
  const head = h('div', { class: 'clone-head' },
    h('figure', { class: 'clone-src' },
      media ? h('video', { src: media, controls: true, playsinline: true, preload: 'metadata', poster: item.item.thumb }) : h('div', { class: 'pending-box' }, 'ไม่มีไฟล์คลิป'),
      h('figcaption', null, 'คลิปต้นแบบ')),
    h('div', { class: 'clone-recipe' },
      h('h2', { class: 'remix-title' }, plan.title),
      h('dl', { class: 'facts' }, ...facts.flatMap(([k, v]) => [h('dt', null, k), h('dd', null, v)])),
      h('p', { class: 'muted small' }, 'คลิปใหม่จะเขียนบทและถ่ายใหม่ทั้งหมดสำหรับสินค้าแต่ละตัว ใช้แค่สูตรของคลิปนี้'),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'btn', onclick: () => go('clone') }, 'เลือกคลิปต้นแบบอื่น'))));

  // look
  const lookBox = h('div', { class: 'look-grid look-strip' });
  const drawLooks = () => lookBox.replaceChildren(...looks.map(lk => {
    const card = lookCard(lk, lk.id === st.look, () => { st.look = lk.id; drawLooks(); drawSum(); });
    if (lk.id === startLook) card.querySelector('.look-media').append(h('span', { class: 'look-state on' }, 'ลุคของต้นแบบ'));
    return card;
  }));
  drawLooks();

  // products
  const prodBox = h('div', { class: 'prod-grid' });
  const drawProds = () => prodBox.replaceChildren(...ready.map(p => h('button', {
    type: 'button', class: 'prod', 'aria-pressed': String(st.pick.has(p.id)),
    onclick: () => {
      if (st.pick.has(p.id)) st.pick.delete(p.id);
      else if (st.pick.size >= 20) { toast('ทำได้ครั้งละไม่เกิน 20 สินค้า', true); return; }
      else st.pick.add(p.id);
      drawProds(); drawSum();
    },
  }, p.img ? h('img', { src: p.img, alt: '', loading: 'lazy' }) : h('div', { class: 'prod-noimg' }, icon('i-bag')),
  h('span', { class: 't' }, p.title),
  h('span', { class: 'muted' }, [p.commission ? `ค่าคอม ${p.commission}` : '', p.sold ? `ขาย ${p.sold}` : ''].filter(Boolean).join('  ')))));
  drawProds();
  const topBtn = h('button', { type: 'button', class: 'btn', onclick: () => {
    const best = [...ready].sort((a, b) => money(b.commission) - money(a.commission)).slice(0, 5);
    st.pick = new Set(best.map(p => p.id));
    drawProds(); drawSum();
  } }, 'เลือกค่าคอมสูงสุด 5 ตัว');
  const clearBtn = h('button', { type: 'button', class: 'btn', onclick: () => { st.pick.clear(); drawProds(); drawSum(); } }, 'ล้างที่เลือก');

  // summary + start
  const sum = h('p', { class: 'make-sum' });
  const startBtn = h('button', { type: 'button', class: 'btn primary big', onclick: start }, icon('i-clone'), 'เริ่มทำคลิป');
  function drawSum() {
    const lk = looks.find(x => x.id === st.look);
    sum.replaceChildren(h('b', null, `${st.pick.size} คลิป`), ` สูตรเดียวกับต้นแบบ · ลุค ${lk ? lk.label : 'แบบเดิม'}`,
      st.pick.size ? '' : ' · เลือกสินค้าอย่างน้อย 1 ตัว');
    startBtn.disabled = !st.pick.size;
  }
  drawSum();

  async function start() {
    const lk = looks.find(x => x.id === st.look);
    if (!confirm(`ทำคลิปใหม่ ${st.pick.size} คลิปด้วยสูตรของ "${plan.title.slice(0, 40)}" ลุค "${lk.label}"?\n` +
        'งานนี้ถ่ายใหม่บน meta.ai จึงใช้โควตาเหมือนการสร้างคลิปปกติ')) return;
    startBtn.disabled = true;
    try {
      await api(`/api/studio/clone/${bid}/${idx}`, { json: { ids: [...st.pick], look: st.look } });
      toast(`เริ่มทำ ${st.pick.size} คลิปแล้ว ดูความคืบหน้าได้ที่คลัง`);
      go('library');
    } catch (e) {
      toast(e.message, true);
      startBtn.disabled = false;
    }
  }

  view.append(head,
    h('section', { class: 'make-sec' }, h('h2', null, 'ลุคตัดต่อ'),
      h('p', { class: 'muted' }, 'ใช้ลุคเดียวกับต้นแบบ หรือเลือกลุคอื่นก็ได้'), lookBox),
    h('section', { class: 'make-sec' }, h('h2', null, `สินค้าที่จะทำ (${ready.length} ตัวพร้อมทำ)`),
      ready.length ? h('div', { class: 'acts tight' }, topBtn, clearBtn) : null,
      ready.length ? prodBox : h('div', { class: 'empty' }, h('h2', null, 'สต็อกยังว่าง'), h('p', null, 'เติมลิงก์สินค้าที่หน้าสินค้าก่อน'),
        h('button', { type: 'button', class: 'btn primary', onclick: () => go('products') }, icon('i-bag'), 'ไปหน้าสินค้า'))),
    h('div', { class: 'make-bar' }, sum, startBtn));
}

function money(t) {
  const m = String(t || '').replace(/,/g, '').match(/[\d.]+/);
  return m ? Number(m[0]) : 0;
}
