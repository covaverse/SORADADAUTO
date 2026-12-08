// Voice: every spoken word comes from meta.ai (the owner's rule), so a "voice" here is the description sent with
// each shot. This page keeps those descriptions for series characters, checks that each character sounds the same
// from shot to shot (pitch against that character's usual pitch), and shows how each product clip format is voiced.
import { api, go, h, icon, toast } from './app.js';
import { flagTh } from './series.js';

const TABS = [{ id: 'series', label: 'ตัวละครซีรีส์' }, { id: 'formats', label: 'คลิปสินค้า' }];
const LIMIT = 4.5;   // semitones from a character's usual pitch before a line counts as another voice (QA's rule)

export default {
  title: 'Voice',
  tabs: TABS,
  async render(view, ctx) {
    let d;
    try {
      d = await api('/api/studio/voices');
    } catch (e) {
      view.append(h('p', { class: 'err' }, 'โหลดข้อมูลเสียงไม่สำเร็จ: ' + e.message));
      return;
    }
    if (ctx.tab === 'formats') return formats(view, d.formats || []);
    return seriesVoices(view, d.series || []);
  },
};

// ---------- series characters ----------
function seriesVoices(view, list) {
  view.append(h('p', { class: 'lead' }, 'เสียงพูดทุกเสียงมาจาก meta.ai คำบรรยายเสียงของตัวละครถูกส่งไปกับทุกช็อตที่ตัวละครนั้นพูด ',
    'หลังถ่ายเสร็จ ระบบวัดระดับเสียงของทุกประโยค ถ้าประโยคไหนต่างจากเสียงปกติของตัวละครมากเกินไปจะขึ้นเตือนให้ถ่ายใหม่'));
  if (!list.length) {
    view.append(h('div', { class: 'empty' }, h('h2', null, 'ยังไม่มีซีรีส์'),
      h('p', null, 'สร้างซีรีส์ก่อน ตัวละครและเสียงของแต่ละตัวจะมาอยู่ที่นี่'),
      h('button', { type: 'button', class: 'btn primary', onclick: () => go('series', { new: 1 }) }, 'สร้างซีรีส์ใหม่')));
    return;
  }
  for (const s of list) view.append(seriesCard(s));
}

function seriesCard(s) {
  const cast = h('div', { class: 'voice-cast' }, ...s.cast.map(c => castRow(s, c)));
  const eps = s.episodes.filter(e => e.lines.length);
  return h('section', { class: 'card voice-series' },
    h('div', { class: 'voice-series-h' }, h('h2', { class: 'ser-title small-title' }, s.title),
      h('button', { type: 'button', class: 'btn', onclick: () => go('series', { id: s.id }) }, 'เปิดซีรีส์')),
    cast,
    ...eps.map(e => episodeCheck(s, e)),
    eps.length ? null : h('p', { class: 'muted small' }, 'ยังไม่มีตอนที่ถ่ายเสร็จ ผลตรวจเสียงจะขึ้นหลังถ่ายตอนแรกเสร็จ'));
}

function castRow(s, c) {
  const ta = h('textarea', { class: 'field', rows: 2, maxlength: 400, 'aria-label': `คำบรรยายเสียงของ ${c.name}` }, c.voice);
  const save = h('button', { type: 'button', class: 'btn', disabled: true, onclick: async () => {
    const v = ta.value.trim();
    if (!v) { toast('ใส่คำบรรยายเสียงก่อน', true); return; }
    save.disabled = true;
    try {
      await api(`/api/studio/series/${s.id}/cast/${c.code}`, { json: { voice: v } });
      c.voice = v;
      toast(`บันทึกเสียงของ ${c.name} แล้ว ใช้กับช็อตที่ถ่ายต่อจากนี้`);
    } catch (e) { toast(e.message, true); save.disabled = false; }
  } }, 'บันทึก');
  ta.addEventListener('input', () => { save.disabled = ta.value.trim() === (c.voice || ''); });
  const face = c.face_url ? h('img', { src: c.face_url, alt: '', loading: 'lazy' })
    : h('span', { class: 'voice-initial' }, [...(c.name || '?')].find(ch => !'เแโใไ'.includes(ch)) || '?');
  return h('div', { class: 'voice-row' },
    h('div', { class: 'voice-face' }, face),
    h('div', { class: 'voice-who' }, h('b', null, c.name), h('span', { class: 'muted small' }, [c.role, c.gender === 'f' ? 'หญิง' : c.gender === 'm' ? 'ชาย' : ''].filter(Boolean).join(' · '))),
    h('div', { class: 'voice-edit' }, ta, h('span', { class: 'muted small' }, 'ภาษาอังกฤษ ส่งให้ meta.ai ตามนี้')),
    save);
}

// one episode: each line's pitch against the speaker's usual pitch, drawn on one shared scale (-8..+8 semitones)
function episodeCheck(s, e) {
  const off = e.lines.filter(l => l.flags.includes('voice_off'));
  const measured = e.lines.filter(l => l.dev !== null && l.dev !== undefined);
  const rows = e.lines.map(l => {
    const isOff = l.flags.includes('voice_off');
    const dev = l.dev;
    const pos = dev === null || dev === undefined ? null : Math.max(-8, Math.min(8, dev));
    const bar = h('div', { class: 'pitch-track', title: dev === null || dev === undefined ? 'วัดไม่ได้' : `${dev > 0 ? '+' : ''}${dev} ครึ่งเสียงจากเสียงปกติ` },
      h('span', { class: 'pitch-ok' }), h('span', { class: 'pitch-mid' }),
      pos === null ? null : h('span', { class: 'pitch-dot' + (isOff ? ' off' : ''), style: `left:${((pos + 8) / 16) * 100}%` }));
    const other = l.flags.filter(f => f !== 'voice_off').map(flagTh);
    return h('div', { class: 'pitch-row' + (isOff ? ' off' : '') },
      h('span', { class: 'pitch-n' }, l.n),
      l.thumb ? h('img', { class: 'pitch-thumb', src: l.thumb, alt: '', loading: 'lazy' }) : h('span', { class: 'pitch-thumb' }),
      h('div', { class: 'pitch-line' }, h('b', null, l.name || 'ไม่มีคนพูด'), h('span', null, l.line || '–'),
        other.length ? h('span', { class: 'muted small' }, other.join(' · ')) : null),
      h('span', { class: 'pitch-hz' }, l.f0 ? `${Math.round(l.f0)} Hz` : '–'),
      bar,
      isOff ? h('button', { type: 'button', class: 'btn', onclick: ev => retake(s, e, l, ev.currentTarget) }, 'ถ่ายใหม่') : h('span', { class: 'pitch-ok-note' }, dev === null || dev === undefined ? '' : 'ปกติ'));
  });
  return h('details', { class: 'voice-ep', open: off.length > 0 },
    h('summary', null, h('b', null, `ตอนที่ ${e.n}: ${e.title || ''}`),
      h('span', { class: off.length ? 'tag score bad' : 'tag score good' },
        !e.analysed ? 'ยังไม่ได้ตรวจ' : off.length ? `เสียงเพี้ยน ${off.length} ช็อต` : `เสียงคงที่ทั้ง ${measured.length} ช็อต`)),
    h('div', { class: 'pitch-head' }, h('span', null, 'ช็อต'), h('span', null, ''), h('span', null, 'ประโยค'), h('span', null, 'ระดับเสียง'),
      h('span', { class: 'pitch-scale' }, h('i', null, '-8'), h('i', null, 'เสียงปกติ'), h('i', null, '+8')), h('span', null, '')),
    ...rows,
    h('p', { class: 'muted small' }, `แถบสีเขียวคือช่วงที่ยังนับเป็นเสียงเดิม (±${LIMIT} ครึ่งเสียง อารมณ์ในฉากขยับเสียงได้ 2–4 ครึ่งเสียง) จุดที่หลุดช่วงคือเสียงคนอื่นหรือเสียงเปลี่ยน`));
}

async function retake(s, e, l, btn) {
  if (!confirm(`ถ่ายช็อตที่ ${l.n} (${l.name}) ใหม่บน meta.ai? ใช้โควตา 1 ช็อต`)) return;
  btn.disabled = true;
  try {
    await api(`/api/studio/series/${s.id}/ep/${e.n}/shot/${l.k}/retake`, { json: {} });
    toast('ส่งถ่ายใหม่แล้ว ดูความคืบหน้าได้ที่หน้าตอน');
    go('series', { id: s.id, ep: e.n });
  } catch (err) {
    toast(err.message, true);
    btn.disabled = false;
  }
}

// ---------- product clip formats ----------
function formats(view, list) {
  view.append(h('p', { class: 'lead' }, 'แต่ละแนวคลิปสินค้าได้เสียงพูดมาจากไหน และส่งคำบรรยายเสียงอะไรไป'));
  if (!list.length) {
    view.append(h('p', { class: 'muted' }, 'ไม่พบรายการแนวคลิป'));
    return;
  }
  const warn = list.filter(f => f.model_missing || f.model_kind === 'drama');
  if (warn.length) {
    view.append(h('div', { class: 'voice-warn' }, icon('i-help'),
      h('div', null, h('b', null, `${warn.length} แนวคลิปชี้ไปที่คนในคลิปที่ไม่ใช่พรีเซนเตอร์`),
        h('p', null, 'แนวคลิปเหล่านี้จะถ่ายด้วยหน้าตัวละครละคร หรือไม่มีหน้าให้ใช้ ควรเปลี่ยนให้ชี้ไปที่พรีเซนเตอร์ก่อนใช้ทำคลิปสินค้า ค่าพวกนี้อยู่ในไฟล์ tools\\presets.json ของโปรแกรม'))));
  }
  const table = h('div', { class: 'table-wrap' }, h('table', { class: 'outline voice-table' },
    h('thead', null, h('tr', null, h('th', null, 'แนวคลิป'), h('th', null, 'เสียงจาก'), h('th', null, 'คำบรรยายเสียง'), h('th', null, 'คนในคลิป'))),
    h('tbody', null, ...list.map(f => h('tr', null,
      h('td', null, h('b', null, f.label)),
      h('td', null, f.source === 'meta' ? h('span', { class: 'tag score good' }, 'meta.ai') : h('span', { class: 'tag' }, `TTS ${f.tts || ''}`)),
      h('td', null, f.voice_style || '–'),
      h('td', null, f.model_missing ? h('span', { class: 'tag score bad' }, `#${f.model_id} ไม่มีในระบบ`)
        : f.model_kind === 'drama' ? h('span', null, f.model || '', ' ', h('span', { class: 'tag score bad' }, 'ตัวละครละคร'))
          : (f.model || 'ไม่มีคน (มือหรือฉาก)')))))));
  view.append(table,
    h('p', { class: 'muted small' }, 'TTS คือเสียงสังเคราะห์ของ Google ที่แนวคลิปเดิมบางแบบใช้ ส่วนซีรีส์และลุคใหม่ใช้เสียงจาก meta.ai เท่านั้น'));
}
