// Creator Hub: ideas and what worked. Which formats, story angles, looks and hooks got the most views (from the
// Facebook numbers the app already reads), the story genres for a new series, the looks, and the clip format guide.
import { api, fmtNum, go, h, icon } from './app.js';
import { lookGallery } from './assets.js';
import { posterStyle } from './series.js';

const TABS = [
  { id: 'results', label: 'ผลงาน' },
  { id: 'genres', label: 'แนวเรื่อง' },
  { id: 'looks', label: 'ลุค' },
  { id: 'guide', label: 'แนวคลิป' },
];
const ANGLE_DESC = {
  problem: 'เปิดด้วยปัญหาที่คนดูเจอ แล้วสินค้าแก้ให้ แบบที่ขายดีที่สุด',
  story: 'เล่าเป็นเรื่องสั้น มีตัวละครและเหตุการณ์',
  top3: 'สามเหตุผลที่ควรมี เร็วและกระชับ',
  news: 'เล่าแบบข่าวด่วน เรียกความสนใจตั้งแต่วินาทีแรก',
  quiz: 'ตั้งคำถามให้คนดูทาย แล้วเฉลยด้วยสินค้า',
  trailer: 'ล้อตัวอย่างหนัง เสียงบรรยายจริงจังกับของใช้ธรรมดา',
  who: 'บอกว่าสินค้านี้เหมาะกับใคร ให้คนดูเห็นตัวเอง',
  talking: 'ให้สินค้าพูดแนะนำตัวเอง',
  qa: 'ถามคำถามที่คนสงสัย แล้วตอบทีละข้อ',
  tour: 'พาดูสินค้ารอบตัวทีละจุด',
  ideas: 'ไอเดียใช้งานหลายแบบในคลิปเดียว',
  makeover: 'ก่อนกับหลัง เห็นพื้นที่เปลี่ยนไป',
  character: 'ตัวละครยายลงมือแปลงร่างพื้นที่',
  timelapse: 'กล้องนิ่งมุมเดียว เห็นความคืบหน้าจนเสร็จ',
  oneshot: 'สั้นที่สุด โชว์ตอนจัดวางหรือติดตั้ง',
};

export default {
  title: 'Creator Hub',
  tabs: TABS,
  async render(view, ctx) {
    try {
      if (ctx.tab === 'genres') return await genres(view);
      if (ctx.tab === 'looks') return await lookGallery(view);
      if (ctx.tab === 'guide') return await guide(view);
      return await results(view);
    } catch (e) {
      view.append(h('p', { class: 'err' }, 'โหลดไม่สำเร็จ: ' + e.message));
    }
  },
};

const compact = n => n >= 1e6 ? `${(n / 1e6).toFixed(1).replace(/\.0$/, '')}M` : n >= 1e4 ? `${Math.round(n / 1e3)}K`
  : n >= 1e3 ? `${(n / 1e3).toFixed(1).replace(/\.0$/, '')}K` : String(n);

// ---------- what worked ----------
async function results(view) {
  const d = await api('/api/studio/hub/performance');
  if (!d.counted) {
    view.append(h('div', { class: 'empty' }, h('h2', null, 'ยังไม่มียอดวิวให้เทียบ'),
      h('p', null, 'หน้านี้เทียบยอดวิวของคลิปที่โพสต์แล้ว แยกตามแนวคลิป แบบเล่า ลุค และฮุก ยอดวิวมาจาก Facebook เมื่อโปรแกรมอ่านยอดแล้วผลจะขึ้นที่นี่เอง'),
      h('button', { type: 'button', class: 'btn primary', onclick: () => go('shop') }, icon('i-store'), 'ดูยอดที่หน้าร้าน')));
    return;
  }
  view.append(h('p', { class: 'lead' }, `เทียบจากคลิปที่โพสต์แล้วและมียอดวิว ${fmtNum(d.counted)} คลิป เรียงตามยอดวิวเฉลี่ยต่อคลิป`),
    d.updated ? h('p', { class: 'muted small' }, 'อ่านยอดล่าสุด ' + new Date(d.updated * 1000).toLocaleString('th-TH', { dateStyle: 'medium', timeStyle: 'short' })) : null);
  const sec = (title, rows) => rows.length ? h('section', { class: 'make-sec' }, h('h2', null, title), rank(rows)) : null;
  view.append(
    sec('แนวคลิปไหนได้วิวดีที่สุด', d.groups.format),
    sec('แบบเล่าไหนได้วิวดีที่สุด', d.groups.angle),
    sec('ลุคไหนได้วิวดีที่สุด', d.groups.look));
  if (d.hooks.length) {
    view.append(h('section', { class: 'make-sec' }, h('h2', null, 'ฮุกที่ได้วิวสูงสุด'),
      h('p', { class: 'muted' }, 'ประโยคเปิดคลิปของคลิปที่คนดูมากที่สุด ใช้เป็นแนวเขียนฮุกต่อได้'),
      h('div', { class: 'grid' }, ...d.hooks.map(x => h('button', { type: 'button', class: 'tile', onclick: () => go('library', { open: x.id }) },
        h('div', { class: 'cover' }, h('img', { src: x.thumb, alt: '', loading: 'lazy' }), h('span', { class: 'st views' }, `${compact(x.views)} วิว`),
          h('span', { class: 'hook-text' }, x.hook)),
        h('span', { class: 't' }, x.title))))));
  }
}

// one ranked list: a thin bar per row for the average views per clip (one hue, the value written at its end)
function rank(rows) {
  const top = Math.max(1, ...rows.map(r => r.avg));
  return h('ol', { class: 'rank' }, ...rows.map((r, i) => h('li', { class: 'rank-row', tabindex: 0,
    title: `${r.label}: เฉลี่ย ${fmtNum(r.avg)} วิวต่อคลิป จาก ${r.clips} คลิป รวม ${fmtNum(r.views)} วิว${r.orders ? ` · ${r.orders} ออเดอร์` : ''}` },
  h('span', { class: 'rank-label' }, h('b', null, r.label), h('span', { class: 'muted small' },
    `${r.clips} คลิป · รวม ${compact(r.views)} วิว${r.orders ? ` · ${r.orders} ออเดอร์` : ''}`)),
  h('span', { class: 'rank-bar' }, h('i', { style: `width:${Math.max(2, (r.avg / top) * 100)}%` + (i ? '' : ';--bar:var(--accent)') })),
  h('span', { class: 'rank-val' }, compact(r.avg)))));
}

// ---------- story genres ----------
async function genres(view) {
  const gs = await api('/api/studio/genres');
  view.append(h('p', { class: 'lead' }, 'แนวเรื่องที่ระบบเขียนซีรีส์ได้ แต่ละแนวมีโครงเรื่องทั้งซีซัน สำนวนพูด มุมกล้อง และลุคตัดต่อของตัวเอง'));
  for (const grp of gs.groups) {
    const items = gs.genres.filter(g => g.group === grp);
    if (!items.length) continue;
    view.append(h('section', { class: 'make-sec' }, h('h2', null, grp === 'อื่นๆ' ? 'แนวอื่นๆ' : `ซีรีส์${grp}`),
      h('div', { class: 'genre-grid' }, ...items.map(g => h('article', { class: 'genre' },
        h('div', { class: 'genre-poster', style: posterStyle(g.look) }, h('b', null, g.label)),
        h('div', { class: 'genre-body' },
          h('p', null, g.blurb),
          g.tropes.length ? h('p', { class: 'muted small' }, g.tropes.slice(0, 3).join(' · ')) : null,
          h('button', { type: 'button', class: 'btn', onclick: () => go('series', { new: 1, genre: g.id }) }, icon('i-plus'), 'เริ่มซีรีส์แนวนี้')))))));
  }
}

// ---------- the clip format guide ----------
async function guide(view) {
  const stock = await api('/api/stock');
  view.append(h('p', { class: 'lead' }, 'คลิปสินค้าหนึ่งคลิปเลือกได้สองอย่าง: แนวคลิป (ใครอยู่ในคลิปและเสียงแบบไหน) กับแบบเล่า (เล่าเรื่องอย่างไร) แล้วค่อยเลือกลุคตัดต่อ'),
    h('section', { class: 'make-sec' }, h('h2', null, 'แนวคลิป'),
      h('div', { class: 'opt-grid' }, ...(stock.styles || []).map(s => h('button', { type: 'button', class: 'opt', onclick: () => go('create', { style: s.key }) },
        h('b', null, s.label), h('span', { class: 'muted' }, s.desc || ''), h('span', { class: 'opt-go' }, 'ทำคลิปแนวนี้'))))),
    h('section', { class: 'make-sec' }, h('h2', null, 'แบบเล่า'),
      h('div', { class: 'opt-grid' }, ...(stock.story_types || []).map(t => h('button', { type: 'button', class: 'opt', onclick: () => go('create', { angle: t.key }) },
        h('b', null, t.label), h('span', { class: 'muted' }, ANGLE_DESC[t.key] || ''), h('span', { class: 'opt-go' }, 'ใช้แบบเล่านี้'))))));
}
