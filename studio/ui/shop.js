// ร้าน: what the clips earn. Shopee Affiliate (clicks, orders, commission) and Facebook views per page and per clip,
// from the numbers the app already reads (/api/views). Reading them again happens in the detailed tab (the app's
// original stats page), which drives the browser; this overview only reads what is stored.
import { api, fmtNum, h } from './app.js';
import { classicFrame } from './frame.js';

const TABS = [{ id: 'overview', label: 'ภาพรวม' }, { id: 'stats', label: 'สถิติละเอียด' }];
const baht = n => `฿${Number(n || 0).toLocaleString('th-TH', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export default {
  title: 'ร้าน',
  tabs: TABS,
  async render(view, ctx) {
    if (ctx.tab === 'stats') { view.append(classicFrame('#/stats', 'สถิติละเอียด')); return; }
    let d;
    try {
      d = await api('/api/views');
    } catch (e) {
      view.append(h('p', { class: 'err' }, 'โหลดยอดไม่สำเร็จ: ' + e.message));
      return;
    }
    const sh = d.shopee || {};
    const reels = d.reels || [];
    const counted = reels.filter(r => r.views !== null && r.views !== undefined);
    const views = counted.reduce((a, r) => a + r.views, 0);
    const fact = (lab, val, sub) => h('div', { class: 'home-fact' }, h('span', { class: 'lab' }, lab), h('b', null, val), h('span', { class: 'sub' }, sub));
    view.append(
      h('div', { class: 'home-facts shop-facts' },
        fact('ค่าคอมที่ได้แล้ว', baht(sh.paid), sh.pending ? `รอยืนยันอีก ${baht(sh.pending)}` : 'ไม่มียอดรอยืนยัน'),
        fact('ออเดอร์', fmtNum(sh.orders || 0), `จาก ${fmtNum(sh.clicks || 0)} คลิก`),
        fact('ยอดวิวรวม', counted.length ? fmtNum(views) : '–', counted.length ? `จาก ${counted.length} คลิปที่อ่านยอดแล้ว` : 'ยังไม่ได้อ่านยอดจาก Facebook'),
        fact('คลิปที่โพสต์แล้ว', fmtNum(reels.length), `${(d.pages || []).length} เพจ`)),
      h('p', { class: 'muted small shop-upd' }, [
        sh.updated ? 'Shopee อัปเดต ' + when(sh.updated) : 'ยังไม่ได้อ่านยอด Shopee',
        d.updated ? 'Facebook อัปเดต ' + when(d.updated) : 'ยังไม่ได้อ่านยอด Facebook',
      ].join(' · '), ' · อ่านยอดใหม่ได้ที่แท็บสถิติละเอียด'));

    // orders
    const list = sh.list || [];
    view.append(h('section', { class: 'make-sec shop-sec' }, h('h2', null, 'ออเดอร์ล่าสุด'),
      list.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'outline shop-table' },
        h('thead', null, h('tr', null, h('th', null, 'สั่งเมื่อ'), h('th', null, 'สินค้า'), h('th', { class: 'r' }, 'ยอดสั่ง'), h('th', { class: 'r' }, 'ค่าคอม'), h('th', null, 'สถานะ'))),
        h('tbody', null, ...list.slice(0, 20).map(o => h('tr', null,
          h('td', null, o.ordered || o.clicked || ''),
          h('td', null, (o.items || []).map(i => `${i.name}${i.qty > 1 ? ` ×${i.qty}` : ''}`).join(', ')),
          h('td', { class: 'r' }, baht(o.value)), h('td', { class: 'r' }, baht(o.commission)),
          h('td', null, o.status || '')))))) : h('p', { class: 'muted' }, 'ยังไม่มีออเดอร์จากลิงก์ในคลิป')));

    // per page
    const pages = d.pages || [];
    if (pages.length) {
      view.append(h('section', { class: 'make-sec shop-sec' }, h('h2', null, 'แต่ละเพจ'),
        h('div', { class: 'table-wrap' }, h('table', { class: 'outline shop-table' },
          h('thead', null, h('tr', null, h('th', null, 'เพจ'), h('th', { class: 'r' }, 'คลิป'), h('th', { class: 'r' }, 'อ่านยอดแล้ว'), h('th', { class: 'r' }, 'ยอดวิว'), h('th', { class: 'r' }, 'วิว 24 ชม.'), h('th', { class: 'r' }, 'การมีส่วนร่วม'))),
          h('tbody', null, ...pages.map(p => h('tr', null, h('td', null, p.page || `เพจ ${p.page_id}`),
            h('td', { class: 'r' }, fmtNum(p.reels)), h('td', { class: 'r' }, fmtNum(p.counted)),
            h('td', { class: 'r' }, p.counted ? fmtNum(p.views) : '–'), h('td', { class: 'r' }, p.counted ? fmtNum(p.gain24) : '–'),
            h('td', { class: 'r' }, p.counted ? fmtNum(p.interactions) : '–'))))))));
    }

    // per clip: most views first, then the newest
    const rows = [...reels].sort((a, b) => ((b.views ?? -1) - (a.views ?? -1)) || String(b.published).localeCompare(String(a.published)));
    view.append(h('section', { class: 'make-sec shop-sec' }, h('h2', null, 'แต่ละคลิป'),
      rows.length ? h('div', { class: 'table-wrap' }, h('table', { class: 'outline shop-table clips' },
        h('thead', null, h('tr', null, h('th', null, ''), h('th', null, 'คลิป'), h('th', null, 'เพจ'), h('th', null, 'ลงเมื่อ'),
          h('th', { class: 'r' }, 'ยอดวิว'), h('th', { class: 'r' }, 'วิว 24 ชม.'), h('th', { class: 'r' }, 'ออเดอร์'), h('th', null, ''))),
        h('tbody', null, ...rows.slice(0, 120).map(r => h('tr', null,
          h('td', null, r.cover ? h('img', { class: 'shop-thumb', src: r.cover, alt: '', loading: 'lazy' }) : null),
          h('td', null, h('b', null, r.name || r.title)),
          h('td', null, r.page),
          h('td', null, r.published || ''),
          h('td', { class: 'r' }, r.views === null || r.views === undefined ? '–' : fmtNum(r.views)),
          h('td', { class: 'r' }, r.gain24 === null || r.gain24 === undefined ? '–' : `+${fmtNum(r.gain24)}`),
          h('td', { class: 'r' }, r.orders ? fmtNum(r.orders) : '–'),
          h('td', null, r.fb_url ? h('a', { class: 'btn', href: r.fb_url, target: '_blank', rel: 'noopener' }, 'เปิดใน FB') : null)))))) : h('p', { class: 'muted' }, 'ยังไม่มีคลิปที่โพสต์แล้ว')));
  },
};

function when(t) {
  const d = typeof t === 'number' ? new Date(t * 1000) : new Date(t);
  return isNaN(d) ? String(t) : d.toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' });
}
