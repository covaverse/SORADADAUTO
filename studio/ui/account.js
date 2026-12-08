// บัญชี: the studio's own settings (look defaults, meta.ai quota for the drama, music, file size, which UI opens
// first) and, as a tab, the app's original settings page (pages, models, Facebook, Shopee) unchanged.
import { api, h, toast } from './app.js';
import { classicFrame } from './frame.js';

const TABS = [{ id: 'studio', label: 'ตั้งค่า Studio' }, { id: 'app', label: 'ตั้งค่าโปรแกรม' }];

export default {
  title: 'บัญชี',
  tabs: TABS,
  async render(view, ctx) {
    if (ctx.tab === 'app') { view.append(classicFrame('#/settings', 'ตั้งค่าโปรแกรม')); return; }
    let cur, q, prod, drama;
    try {
      [cur, q, prod, drama] = await Promise.all([api('/api/studio/settings'), api('/api/studio/quota'),
        api('/api/studio/looks?kind=product'), api('/api/studio/looks?kind=drama')]);
    } catch (e) {
      view.append(h('p', { class: 'err' }, 'โหลดการตั้งค่าไม่สำเร็จ: ' + e.message));
      return;
    }
    const form = h('form', { class: 'settings', onsubmit: e => { e.preventDefault(); save(); } });
    const fields = {};
    const num = (key, val, min, max, step = 1) => (fields[key] = h('input', { class: 'field num', type: 'number', min, max, step, value: val, id: 'set-' + key }));
    const sel = (key, val, opts) => (fields[key] = h('select', { class: 'field', id: 'set-' + key },
      ...opts.map(([v, l]) => h('option', { value: v, selected: v === val }, l))));
    const chk = (key, val) => (fields[key] = h('input', { type: 'checkbox', checked: val, id: 'set-' + key }));
    const row = (key, label, control, help) => h('div', { class: 'set-row' },
      h('label', { for: 'set-' + key }, h('b', null, label), help ? h('span', { class: 'muted small' }, help) : null), control);

    const used = q.used || 0;
    form.append(
      h('section', { class: 'card set-sec' }, h('h2', null, 'ลุคเริ่มต้น'),
        row('product_look', 'คลิปสินค้าที่ทำใหม่', sel('product_look', cur.product_look, [['classic', 'แบบเดิม (ไม่ตัดต่อเพิ่ม)'], ...prod.looks.map(l => [l.id, l.label])]),
          'ทุกคลิปที่ทำเสร็จจะถูกตัดต่อในลุคนี้อีกรอบก่อนโพสต์ ประมาณ 1 นาทีต่อคลิป หน้าสร้างเลือกเองได้ทุกครั้ง'),
        row('drama_look', 'ตอนซีรีส์', sel('drama_look', cur.drama_look, [['auto', 'ตามแนวเรื่อง (แนะนำ)'], ...drama.looks.map(l => [l.id, l.label])]),
          'ซีรีส์จีนวังหลังใช้ลุควังจีนโบราณ ซีรีส์ผีใช้ลุคสยองขวัญ เป็นต้น')),
      h('section', { class: 'card set-sec' }, h('h2', null, 'โควตา meta.ai ของซีรีส์'),
        h('p', { class: 'muted small' }, `วันนี้ใช้ไปแล้ว ${used} ช็อต (สินค้า ${q.product || 0} · ซีรีส์ ${q.drama || 0} · หน้านักแสดง ${q.face || 0})`,
          q.drama_ok === false && q.drama_why ? ` · ตอนนี้ซีรีส์พักอยู่: ${q.drama_why}` : ''),
        row('quota.drama_daily_shots', 'ซีรีส์ถ่ายได้วันละ', h('span', { class: 'unit' }, num('quota.drama_daily_shots', cur.quota.drama_daily_shots, 0, 200), 'ช็อต'),
          'ตอนยาว 1:50 ใช้ประมาณ 12 ช็อต รวมถ่ายใหม่'),
        row('quota.product_reserve', 'เก็บไว้ให้คลิปสินค้า', h('span', { class: 'unit' }, num('quota.product_reserve', cur.quota.product_reserve, 0, 200), 'ช็อต'),
          'ซีรีส์จะหยุดก่อนถึงโควตาส่วนนี้ คลิปสินค้ารายวันจึงไม่สะดุด'),
        row('quota.max_retakes', 'ถ่ายช็อตเสียซ้ำได้ตอนละ', h('span', { class: 'unit' }, num('quota.max_retakes', cur.quota.max_retakes, 0, 10), 'ช็อต')),
        row('quota.drama_only_when_idle', 'ถ่ายซีรีส์เฉพาะตอนที่ไม่มีคลิปสินค้ารอทำ', chk('quota.drama_only_when_idle', cur.quota.drama_only_when_idle))),
      h('section', { class: 'card set-sec' }, h('h2', null, 'เสียงและไฟล์'),
        row('music.enabled', 'ใส่เพลงคลอ', chk('music.enabled', cur.music.enabled), 'เพลงหลบลงเองตอนมีคนพูด'),
        row('music.gain_db', 'ความดังเพลงคลอ', h('span', { class: 'unit' }, num('music.gain_db', cur.music.gain_db, -40, -6, 1), 'dB'),
          'ค่ายิ่งติดลบมาก เพลงยิ่งเบา ปกติ -20'),
        row('max_mb', 'ขนาดไฟล์ไม่เกิน', h('span', { class: 'unit' }, num('max_mb', cur.max_mb, 10, 49), 'MB'),
          'Facebook รับไฟล์โพสต์ได้ไม่เกิน 50 MB')),
      h('section', { class: 'card set-sec' }, h('h2', null, 'หน้าตาโปรแกรม'),
        row('ui', 'เปิดโปรแกรมแล้วเจอ', sel('ui', cur.ui, [['studio', 'Studio (หน้าใหม่)'], ['classic', 'หน้าเดิม']]),
          'อีกหน้าหนึ่งยังเปิดได้เสมอ: /studio และ /classic'),
        row('theme', 'ธีม', sel('theme', cur.theme, [['light', 'สว่าง'], ['dark', 'มืด']]))),
      h('div', { class: 'make-bar' }, h('p', { class: 'make-sum' }, 'การเปลี่ยนแปลงมีผลกับงานถัดไป งานที่กำลังทำอยู่ไม่เปลี่ยน'),
        h('button', { type: 'submit', class: 'btn primary big' }, 'บันทึก')));
    view.append(form);

    function value(key) {
      const el = fields[key];
      if (el.type === 'checkbox') return el.checked;
      if (el.type === 'number') return Number(el.value);
      return el.value;
    }
    async function save() {
      const out = {};
      for (const key of Object.keys(fields)) {
        const [a, b] = key.split('.');
        if (b) (out[a] = out[a] || {})[b] = value(key); else out[a] = value(key);
      }
      try {
        const saved = await api('/api/studio/settings', { json: out });
        const skipped = Object.keys(fields).filter(key => {
          const [a, b] = key.split('.');
          const got = b ? (saved[a] || {})[b] : saved[a];
          return got !== value(key);
        });
        if (skipped.length) toast('บางค่าเกินช่วงที่ตั้งได้ จึงคงค่าเดิมไว้', true);
        else toast('บันทึกแล้ว');
        if (saved.theme !== document.documentElement.dataset.theme) document.getElementById('theme-btn').click();
      } catch (e) {
        toast(e.message, true);
      }
    }
  },
};
