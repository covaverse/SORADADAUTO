// Series: vertical short-drama series made by story engine v2. The list of series, the new-series wizard
// (genre -> meta.ai's three plots -> bible and cast -> faces -> the places' plates), and each episode's board of
// shots (QA score, retake, trims, a recut in another look, choosing which edit is the episode).
import { api, fmtDur, go, h, icon, toast } from './app.js';
import { classicFrame } from './frame.js';

let poll = 0;
const stop = () => clearTimeout(poll);
const later = (fn, ms = 3000) => { stop(); poll = setTimeout(fn, ms); };
const SID = /^[\w-]{1,80}$/;
// each look's poster colours (ground, title): the series list and the plot posters wear the genre's look
const POSTER = {
  drama_palace: ['#3d0f16', '#f3d9a4'], drama_cn_power: ['#15120f', '#e8c66d'], drama_lakorn: ['#3b1631', '#ffd6e7'],
  drama_kdrama: ['#f3e6e1', '#3a2630'], drama_horror: ['#0e1511', '#cfe6c9'], drama_mystery: ['#0f1a2b', '#d5e1f4'],
  drama_comedy: ['#ffcf3d', '#3a2a10'], drama_classic: ['#1e1828', '#ffffff'],
};
export const posterStyle = look => { const [b, f] = POSTER[look] || POSTER.drama_classic; return `--pb:${b};--pf:${f}`; };
// an episode's own name: meta.ai often titles one "<series> ตอนที่ N", which reads twice after "ตอนที่ N:";
// drop the series title and the number, and fall back to the season plan's name for that episode
const EP_NO = /(ตอนที่|ตอน|EP\.?)\s*\d+/gi;
export function epName(s, e) {
  let t = String(e.title || '');
  if (s && s.title) t = t.split(s.title).join(' ');
  t = t.replace(EP_NO, ' ').replace(/\s+/g, ' ').replace(/^[\s:\-–—|·.]+|[\s:\-–—|·.]+$/g, '');
  if (t) return t;
  const o = ((s && s.outline) || []).find(x => String(x.n) === String(e.n));
  return (o && o.title) || '';
}

export default {
  title: 'Series',
  tabs: p => (p.id || p.new) ? [] : [{ id: 'studio', label: 'ซีรีส์' }, { id: 'classic', label: 'ละครสั้นหน้าเดิม' }],
  leave: stop,
  async render(view, ctx) {
    stop();
    const p = ctx.params;
    if (p.new) return wizard(view, p.genre);
    if (p.id && SID.test(p.id)) {
      if (p.ep && /^\d{1,3}$/.test(p.ep)) return episode(view, p.id, Number(p.ep));
      return series(view, p.id);
    }
    if (ctx.tab === 'classic') {
      view.append(classicFrame('#/drama', 'ละครสั้น (หน้าเดิม)'));
      return;
    }
    return list(view);
  },
};

const err = e => h('p', { class: 'err' }, e.message || String(e));
// a name's first letter for an empty face (Thai leading vowels are skipped: เซียวหาน -> ซ)
const initial = name => [...(name || '?')].find(ch => !'เแโใไ'.includes(ch)) || '?';

// polling must not get in the way: no rebuild while the user types in a field or watches a clip, and a rebuild
// keeps typed text, the chosen option and open panels (elements marked data-keep)
function userBusy(root) {
  const a = document.activeElement;
  if (a && root.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName)) return true;
  return [...root.querySelectorAll('video')].some(v => !v.paused && !v.ended);
}
function swap(root, nodes) {
  const open = new Set(), vals = new Map();
  root.querySelectorAll('[data-keep]').forEach(el => {
    if (el.tagName === 'DETAILS') { if (el.open) open.add(el.dataset.keep); } else vals.set(el.dataset.keep, el.value);
  });
  root.replaceChildren(...nodes);
  root.querySelectorAll('[data-keep]').forEach(el => {
    if (el.tagName === 'DETAILS') el.open = el.open || open.has(el.dataset.keep);
    else if (vals.has(el.dataset.keep) && !el.disabled) el.value = vals.get(el.dataset.keep);
  });
}

async function post(path, json, ok) {
  try {
    const r = await api(path, { json: json || {} });
    if (ok) toast(ok);
    return r;
  } catch (e) {
    toast(e.message, true);
    return null;
  }
}

// ---------- the list ----------
async function list(view) {
  view.append(h('div', { class: 'ser-top' },
    h('p', { class: 'lead' }, 'ซีรีส์แนวตั้ง ตอนละ 1–2 นาที: meta.ai คิดพล็อต เขียนบท และถ่ายทุกช็อตด้วยนักแสดงชุดเดิม แล้วตัดต่อด้วยลุคของแนวเรื่อง ยังไม่โพสต์จนกว่าคุณสั่ง'),
    h('button', { type: 'button', class: 'btn primary', onclick: () => go('series', { new: 1 }) }, icon('i-plus'), 'สร้างซีรีส์ใหม่')));
  const grid = h('div', { class: 'grid ser-grid' });
  view.append(grid);
  async function refresh() {
    let r;
    try {
      r = await api('/api/studio/series');
    } catch (e) {
      grid.replaceWith(err(e));
      return;
    }
    if (!r.series.length) {
      grid.replaceWith(h('div', { class: 'empty' }, h('h2', null, 'ยังไม่มีซีรีส์'),
        h('p', null, 'เลือกแนวเรื่อง แล้วให้ meta.ai เสนอพล็อต 3 แบบให้เลือก'),
        h('button', { type: 'button', class: 'btn primary', onclick: () => go('series', { new: 1 }) }, 'สร้างซีรีส์ใหม่')));
      return;
    }
    grid.replaceChildren(...r.series.map(seriesTile));
    if (r.series.some(s => s.busy)) later(refresh, 5000);
  }
  await refresh();
}

function seriesTile(s) {
  const eps = s.episodes || [];
  const withCover = [...eps].reverse().find(e => e.cover_url);
  const last = eps[eps.length - 1];
  const state = s.busy ? 'กำลังทำ' : s.engine === 2 && s.stage !== 'ready' && s.stage !== 'cast' ? s.stage_th
    : last ? (last.done ? `${eps.length} ตอน` : last.status || '') : 'ยังไม่มีตอน';
  return h('button', { type: 'button', class: 'tile', onclick: () => s.engine === 2 ? go('series', { id: s.id }) : go('series', { tab: 'classic' }) },
    h('div', { class: 'cover' },
      withCover ? h('img', { src: withCover.cover_url, alt: '', loading: 'lazy' })
        : h('div', { class: 'ser-poster', style: posterStyle(s.look) }, h('b', null, s.title || 'ซีรีส์')),
      h('span', { class: 'st' + (s.busy ? ' wait' : '') }, state)),
    h('span', { class: 't' }, s.title),
    h('span', { class: 'who' }, s.engine === 2 ? s.genre_label : 'ละครสั้นแบบเดิม'));
}

// ---------- new series ----------
async function wizard(view, preset) {
  let gs;
  try {
    gs = await api('/api/studio/genres');
  } catch (e) {
    view.append(err(e));
    return;
  }
  const st = { genre: null, episodes: 8, seconds: 110, auto: false };
  const idea = h('textarea', { class: 'field ser-idea', rows: 3, maxlength: 600, 'aria-label': 'ไอเดียของเรื่อง', placeholder: 'ไอเดียของคุณ (ไม่ใส่ก็ได้ meta.ai จะคิดให้)' });
  const groups = gs.groups.map(grp => {
    const items = gs.genres.filter(g => g.group === grp);
    if (!items.length) return null;
    return h('section', { class: 'make-sec' }, h('h2', null, grp === 'อื่นๆ' ? 'แนวอื่นๆ' : `ซีรีส์${grp}`),
      h('div', { class: 'opt-grid' }, ...items.map(g => h('button', {
        type: 'button', class: 'opt', 'aria-pressed': 'false', 'data-g': g.id,
        onclick: () => pick(g),
      }, h('b', null, g.label), h('span', { class: 'muted' }, g.blurb)))));
  });
  const sum = h('p', { class: 'make-sum' }, 'เลือกแนวเรื่องก่อน');
  const goBtn = h('button', { type: 'button', class: 'btn primary big', disabled: true, onclick: create }, 'ให้ meta.ai เสนอพล็อต');
  const lenSel = h('select', { class: 'field', onchange: e => { st.seconds = Number(e.target.value); summary(); } },
    ...[[60, '1 นาที'], [90, '1:30 นาที'], [110, '1:50 นาที'], [150, '2:30 นาที']].map(([v, l]) =>
      h('option', { value: v, selected: v === st.seconds }, l)));
  const epsIn = h('input', { class: 'field num', type: 'number', min: 1, max: 40, value: st.episodes,
    onchange: e => { st.episodes = Math.max(1, Math.min(40, Number(e.target.value) || 8)); summary(); } });
  const auto = h('input', { type: 'checkbox', onchange: e => { st.auto = e.target.checked; summary(); } });
  view.append(
    h('p', { class: 'lead' }, 'เลือกแนวเรื่อง แล้ว meta.ai จะเสนอพล็อต 3 แบบ เลือกแบบที่ชอบ ระบบจะเขียนไบเบิลของเรื่อง ตัวละคร สถานที่ และโครงทั้งซีซันให้ตรวจก่อนถ่ายจริง'),
    ...groups.filter(Boolean),
    h('section', { class: 'make-sec' }, h('h2', null, 'รายละเอียด'),
      idea,
      h('div', { class: 'row-opts' },
        h('label', { class: 'check' }, 'จำนวนตอน ', epsIn),
        h('label', { class: 'check' }, 'ความยาวต่อตอน ', lenSel),
        h('label', { class: 'check' }, auto, 'ทำต่อจนได้ตอนที่ 1 เลย (ใช้พล็อตแรก ไม่รอเลือก)'))),
    h('div', { class: 'make-bar' }, sum, goBtn));
  const chosen = preset && gs.genres.find(g => g.id === preset);   // from Creator Hub: "start a series of this genre"
  if (chosen) {
    pick(chosen);
    view.querySelector(`[data-g="${chosen.id}"]`)?.scrollIntoView({ block: 'center' });
  }

  function pick(g) {
    st.genre = g.id;
    view.querySelectorAll('[data-g]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.g === g.id)));
    idea.placeholder = g.seeds && g.seeds[0] ? `ไอเดียของคุณ เช่น ${g.seeds[0]}` : idea.placeholder;
    goBtn.disabled = false;
    summary();
  }
  function summary() {
    const g = gs.genres.find(x => x.id === st.genre);
    if (!g) return;
    const shots = Math.round(st.seconds / 9);
    sum.replaceChildren(h('b', null, g.label), ` · ${st.episodes} ตอน ตอนละประมาณ ${fmtDur(st.seconds)} (${shots} ช็อต)`,
      st.auto ? ' · ทำต่อจนได้ตอนที่ 1' : '');
  }
  async function create() {
    goBtn.disabled = true;
    const r = await post('/api/studio/series', { genre: st.genre, idea: idea.value.trim(), episodes: st.episodes,
      seconds: st.seconds, auto: st.auto }, 'ส่งให้ meta.ai คิดพล็อตแล้ว');
    if (r) go('series', { id: r.id }, true);
    else goBtn.disabled = false;
  }
}

// ---------- one series ----------
async function series(view, sid) {
  const root = h('div', { class: 'ser' });
  view.append(root);
  async function refresh(fromPoll) {
    if (fromPoll && userBusy(root)) return later(() => refresh(true));
    let s;
    try {
      s = await api(`/api/studio/series/${sid}`);
    } catch (e) {
      root.replaceChildren(err(e), h('button', { type: 'button', class: 'btn', onclick: () => go('series') }, 'ซีรีส์ทั้งหมด'));
      return;
    }
    swap(root, [head(s), ...body(s, () => refresh())]);
    if (s.busy) later(() => refresh(true));
  }
  await refresh();
}

function head(s) {
  const t = s.targets || {};
  return h('div', { class: 'ser-head' },
    h('div', null, h('h2', { class: 'ser-title' }, s.title),
      h('p', { class: 'muted' }, [s.genre_label, t.seconds ? `ตอนละประมาณ ${fmtDur(t.seconds)}` : '', s.look ? `ลุค ${s.look_label || s.look}` : '',
        (s.episodes || []).length ? `${s.episodes.length} ตอน` : ''].filter(Boolean).join(' · '))),
    h('button', { type: 'button', class: 'btn', onclick: () => go('series') }, 'ซีรีส์ทั้งหมด'));
}

function waitBox(title, log) {
  return h('div', { class: 'ser-wait', role: 'status' }, h('i', { class: 'ser-dot' }), h('div', null, h('b', null, title),
    h('span', { class: 'muted' }, (log || []).slice(-1)[0] || 'รอคิว (งานคลิปสินค้าทำก่อน)')));
}

function body(s, refresh) {
  const out = [];
  const setupErr = !s.setup.busy && (s.error || s.setup.error);
  if (s.paused) out.push(h('p', { class: 'ser-note' }, `พักไว้: ${s.paused} ระบบจะทำต่อเองเมื่อทำได้`));
  if (setupErr) {
    out.push(h('div', { class: 'err ser-errbox' }, h('span', null, `ทำไม่สำเร็จ: ${setupErr}`),
      h('button', { type: 'button', class: 'btn', onclick: async () => { await post(`/api/studio/series/${s.id}/retry`, {}, 'ลองใหม่แล้ว'); refresh(); } }, 'ลองใหม่')));
  }
  if (s.setup.busy && (s.stage === 'pitch' || s.stage === 'bible')) {
    out.push(waitBox(s.stage === 'pitch' ? 'meta.ai กำลังคิดพล็อต 3 แบบ' : 'meta.ai กำลังเขียนไบเบิลและโครงทั้งซีซัน', s.setup.log));
    return out;
  }
  if (s.stage === 'pick') {
    out.push(pitches(s, refresh));
    return out;
  }
  if (s.stage === 'pitch' || s.stage === 'bible') return out;
  if (s.setup.busy && s.stage === 'faces') out.push(waitBox('กำลังทำหน้านักแสดงทีละคน', s.setup.log));
  else if (s.setup.busy && s.stage === 'locs') out.push(waitBox('กำลังทำภาพฉากทีละสถานที่', s.setup.log));
  else if (s.setup.busy && (s.cast || []).some(c => c.look_pending)) out.push(waitBox('meta.ai กำลังเขียนหน้าตาของตัวละครใหม่', s.setup.log));
  out.push(castSection(s, refresh));
  if (s.stage === 'cast') {
    out.push(h('div', { class: 'acts ser-go' },
      h('button', { type: 'button', class: 'btn primary', onclick: async () => {
        const places = (s.locs || []).filter(l => !l.plates.length).length;
        if (!confirm(`สร้างหน้านักแสดง ${s.cast.length} คน${places ? ` และภาพฉาก ${places} สถานที่` : ''}? ใช้โควตา meta.ai คนละ 1 วิดีโอ${places ? ' และสถานที่ละ 1 วิดีโอ' : ''}`)) return;
        await post(`/api/studio/series/${s.id}/faces`, {}, 'เริ่มทำหน้านักแสดงแล้ว');
        refresh();
      } }, 'สร้างหน้านักแสดง'),
      h('span', { class: 'muted small' }, 'หรือเริ่มตอนที่ 1 ได้เลย ระบบจะทำหน้าของตัวละครและภาพฉากที่ใช้ในตอนให้เอง')));
  }
  if ((s.locs || []).length) out.push(placesSection(s, refresh));
  out.push(episodesSection(s, refresh));
  out.push(bibleSection(s));
  return out;
}

function pitches(s, refresh) {
  const idea = h('textarea', { class: 'field ser-idea', rows: 2, maxlength: 600, 'data-keep': 'pitch-idea', 'aria-label': 'อยากให้พล็อตใหม่เป็นแบบไหน',
    placeholder: 'อยากให้พล็อตใหม่เป็นแบบไหน (ไม่ใส่ก็ได้)' });
  return h('section', { class: 'make-sec' },
    h('h2', null, 'เลือกพล็อต'),
    h('p', { class: 'muted' }, 'เลือกเรื่องที่อยากทำ แก้ชื่อเรื่องได้ภายหลังในไบเบิล'),
    h('div', { class: 'pitch-grid' }, ...(s.pitches || []).map((p, i) => h('article', { class: 'pitch', style: posterStyle(s.look) },
      h('h3', null, p.title),
      h('p', null, p.logline),
      p.hook ? h('p', { class: 'pitch-hook' }, h('span', { class: 'muted' }, 'ฉากเปิด: '), p.hook) : null,
      h('button', { type: 'button', class: 'btn primary', onclick: async () => {
        await post(`/api/studio/series/${s.id}/pick`, { i }, `เลือก "${p.title}" แล้ว กำลังเขียนไบเบิล`);
        refresh();
      } }, 'เลือกเรื่องนี้')))),
    h('div', { class: 'acts' }, idea,
      h('button', { type: 'button', class: 'btn', onclick: async () => {
        await post(`/api/studio/series/${s.id}/pitch`, { idea: idea.value.trim() }, 'ขอพล็อตใหม่แล้ว');
        refresh();
      } }, 'ขอพล็อตใหม่ 3 แบบ')));
}

const MAX_CAST = 8;  // engine.MAX_CAST_ALL
// a short tag of a server value: a field keeps what the user typed across polls only while the value it shows
// is the same, so a look meta.ai has just written replaces the empty box it was waiting in
const ver = t => { let x = 0; for (const ch of t || '') x = (x * 31 + ch.charCodeAt(0)) | 0; return (x >>> 0).toString(36); };

function castSection(s, refresh) {
  const canAdd = ['cast', 'faces', 'locs', 'ready'].includes(s.stage) && (s.cast || []).length < MAX_CAST;
  return h('section', { class: 'make-sec' }, h('h2', null, 'นักแสดง'),
    h('div', { class: 'cast-grid' }, ...(s.cast || []).map(c => castCard(s, c, refresh)), canAdd ? addCastCard(s, refresh) : null));
}

function castCard(s, c, refresh) {
  const look = h('textarea', { class: 'field', rows: 3, disabled: !!c.face_url, 'data-keep': `look-${c.code}-${ver(c.look)}`,
    placeholder: c.look_pending ? 'meta.ai กำลังเขียนให้ (หรือใส่เองเป็นภาษาอังกฤษ)' : null,
    'aria-label': `หน้าตาของ ${c.name} (ภาษาอังกฤษ)` }, c.look || '');
  const voice = h('input', { class: 'field', value: c.voice || '', 'data-keep': `voice-${c.code}-${ver(c.voice)}`, 'aria-label': `น้ำเสียงของ ${c.name} (ภาษาอังกฤษ)` });
  const busy = (s.episodes || []).some(e => e.busy) || s.setup.busy;
  const faceless = (s.cast || []).filter(x => !x.face_url);
  return h('article', { class: 'cast' },
    h('div', { class: 'cast-face' }, c.face_url ? h('img', { src: c.face_url + '?t=' + Date.now(), alt: c.name })
      : h('span', null, initial(c.name))),
    h('div', { class: 'cast-body' },
      h('b', null, c.name), h('span', { class: 'muted' }, [c.role, c.gender === 'f' ? 'หญิง' : c.gender === 'm' ? 'ชาย' : ''].filter(Boolean).join(' · ')),
      c.secret ? h('span', { class: 'small' }, `ความลับ: ${c.secret}`) : null,
      c.look_pending ? h('span', { class: s.setup.busy ? 'ep-live small' : 'ser-note small' },
        s.setup.busy ? 'meta.ai กำลังเขียนหน้าตาและน้ำเสียง' : 'รอ meta.ai เขียนหน้าตาและน้ำเสียง') : null,
      h('label', { class: 'small muted' }, 'หน้าตา (อังกฤษ)'), look,
      h('label', { class: 'small muted' }, 'น้ำเสียง (อังกฤษ)'), voice,
      h('div', { class: 'acts' },
        h('button', { type: 'button', class: 'btn', onclick: async () => {
          const body = { voice: voice.value };
          if (!c.face_url) body.look = look.value;
          await post(`/api/studio/series/${s.id}/cast/${c.code}`, body, `บันทึก ${c.name} แล้ว`);
          refresh();
        } }, 'บันทึก'),
        c.face_url ? h('button', { type: 'button', class: 'btn', disabled: busy, onclick: async () => {
          if (!confirm(`ทำหน้า ${c.name} ใหม่? ใช้โควตา meta.ai 1 วิดีโอ และตอนต่อไปจะใช้หน้าใหม่`)) return;
          await post(`/api/studio/series/${s.id}/face/${c.code}/retake`, {}, 'กำลังทำหน้าใหม่');
          refresh();
        } }, 'ทำหน้าใหม่') : null,
        // a character added after the faces were made (the "สร้างหน้านักแสดง" button only shows before that)
        !c.face_url && s.stage === 'ready' ? h('button', { type: 'button', class: 'btn', disabled: busy || c.look_pending || !c.look,
          title: c.look_pending ? 'รอให้ meta.ai เขียนหน้าตาก่อน' : null, onclick: async () => {
            const msg = faceless.length > 1
              ? `ทำหน้าตัวละครที่ยังไม่มีหน้า ${faceless.length} คน (${faceless.map(x => x.name).join(', ')})? ใช้โควตา meta.ai คนละ 1 วิดีโอ`
              : `ทำหน้า ${c.name}? ใช้โควตา meta.ai 1 วิดีโอ (ถ้ายังไม่ทำ ระบบจะทำให้เองตอนเริ่มตอนที่มี ${c.name})`;
            if (!confirm(msg)) return;
            await post(`/api/studio/series/${s.id}/faces`, {}, 'เริ่มทำหน้าแล้ว');
            refresh();
          } }, 'ทำหน้า') : null)));
}

// a character the bible left out (the fiancé an episode needs, say): name, role and gender are enough, meta.ai
// writes the English look and voice (a Thai note in those boxes is passed to it as a hint)
function addCastCard(s, refresh) {
  const name = h('input', { class: 'field', maxlength: 40, 'data-keep': 'add-name', 'aria-label': 'ชื่อตัวละครใหม่', placeholder: 'ชื่อตัวละคร' });
  const role = h('textarea', { class: 'field', rows: 2, maxlength: 200, 'data-keep': 'add-role', 'aria-label': 'บทบาทและนิสัย',
    placeholder: 'บทบาทและนิสัย เช่น คู่หมั้นของนางเอก ภายนอกสุภาพ' });
  const gender = h('select', { class: 'field', 'data-keep': 'add-gender', 'aria-label': 'เพศ' },
    h('option', { value: '' }, 'เลือกเพศ'), h('option', { value: 'f' }, 'หญิง'), h('option', { value: 'm' }, 'ชาย'));
  const secret = h('input', { class: 'field', maxlength: 300, 'data-keep': 'add-secret', 'aria-label': 'เป้าหมายและความลับ', placeholder: 'ไม่ใส่ก็ได้' });
  const look = h('textarea', { class: 'field', rows: 2, maxlength: 400, 'data-keep': 'add-look', 'aria-label': 'หน้าตา',
    placeholder: 'เว้นว่างไว้ ให้ meta.ai เขียนให้ (พิมพ์คำใบ้ภาษาไทยได้ เช่น ชุดสีขาว ยิ้มอ่อนโยน)' });
  const voice = h('input', { class: 'field', maxlength: 200, 'data-keep': 'add-voice', 'aria-label': 'น้ำเสียง', placeholder: 'เว้นว่างไว้ ให้ meta.ai เขียนให้' });
  const add = h('button', { type: 'button', class: 'btn primary', onclick: async () => {
    if (!name.value.trim()) { toast('ใส่ชื่อตัวละคร', true); name.focus(); return; }
    if (!gender.value) { toast('เลือกเพศของตัวละคร', true); gender.focus(); return; }
    add.disabled = true;
    const r = await post(`/api/studio/series/${s.id}/cast`, { name: name.value, role: role.value, gender: gender.value,
      secret: secret.value, look: look.value, voice: voice.value });
    add.disabled = false;
    if (!r) return;
    const c = (r.cast || []).find(x => x.code === r.added) || { name: name.value.trim() };
    toast(c.look_pending ? `เพิ่ม ${c.name} แล้ว meta.ai กำลังเขียนหน้าตาและน้ำเสียง` : `เพิ่ม ${c.name} แล้ว`);
    [name, role, gender, secret, look, voice].forEach(el => { el.value = ''; });
    refresh();
  } }, 'เพิ่มตัวละคร');
  return h('article', { class: 'cast' },
    h('div', { class: 'cast-face' }, h('span', { 'aria-hidden': 'true' }, '+')),
    h('div', { class: 'cast-body' },
      h('b', null, 'เพิ่มตัวละคร'),
      h('span', { class: 'muted' }, 'ตัวละครที่เรื่องต้องใช้แต่ยังไม่มีในรายชื่อ หน้าของเขาจะทำตอนเริ่มตอนที่มีเขา หรือกด "ทำหน้า"'),
      h('label', { class: 'small muted' }, 'ชื่อ'), name,
      h('label', { class: 'small muted' }, 'บทบาท/นิสัย'), role,
      h('label', { class: 'small muted' }, 'เพศ'), gender,
      h('label', { class: 'small muted' }, 'เป้าหมายและความลับ'), secret,
      h('details', { 'data-keep': 'add-more' }, h('summary', { class: 'small muted' }, 'หน้าตาและน้ำเสียง (ไม่ใส่ก็ได้)'),
        h('div', { style: { display: 'flex', flexDirection: 'column', gap: '4px', marginTop: '4px' } },
          h('label', { class: 'small muted' }, 'หน้าตา (อังกฤษ หรือคำใบ้ภาษาไทย)'), look,
          h('label', { class: 'small muted' }, 'น้ำเสียง (อังกฤษ หรือคำใบ้ภาษาไทย)'), voice)),
      h('div', { class: 'acts' }, add)));
}

function episodesSection(s, refresh) {
  const eps = s.episodes || [];
  const last = eps[eps.length - 1];
  const canNext = !last || last.done;
  const idea = h('input', { class: 'field grow', maxlength: 600, 'data-keep': `next-${eps.length + 1}`, 'aria-label': `อยากให้ตอนที่ ${eps.length + 1} เกิดอะไร`,
    placeholder: `อยากให้ตอนที่ ${eps.length + 1} เกิดอะไร (ไม่ใส่ก็ได้ ระบบใช้โครงซีซัน)` });
  return h('section', { class: 'make-sec' }, h('h2', null, 'ตอน'),
    eps.length ? h('div', { class: 'ep-list' }, ...eps.map(e => epRow(s, e, refresh))) : h('p', { class: 'muted' }, 'ยังไม่มีตอน'),
    h('div', { class: 'acts ser-next' }, idea,
      h('button', { type: 'button', class: 'btn primary', disabled: !canNext, title: canNext ? null : `ทำตอนที่ ${last.n} ให้เสร็จก่อน`, onclick: async () => {
        const r = await post(`/api/studio/series/${s.id}/episode`, { idea: idea.value.trim() }, `เริ่มตอนที่ ${eps.length + 1} แล้ว`);
        if (r) refresh();
      } }, `เริ่มตอนที่ ${eps.length + 1}`)));
}

function epRow(s, e, refresh) {
  const name = epName(s, e);
  const status = e.busy ? ((e.log || []).slice(-1)[0] || e.status || 'กำลังทำ') : e.paused ? `พัก: ${e.paused}` : e.error ? `ผิดพลาด: ${e.error}` : e.status;
  return h('div', { class: 'ep-row' + (e.error && !e.busy ? ' bad' : '') },
    h('button', { type: 'button', class: 'ep-cover', 'aria-label': `เปิดตอนที่ ${e.n}`, onclick: () => go('series', { id: s.id, ep: e.n }) },
      e.cover_url ? h('img', { src: e.cover_url, alt: '' }) : h('span', null, e.n)),
    h('div', { class: 'ep-text' }, h('b', null, `ตอนที่ ${e.n}${name ? ': ' + name : ''}`),
      h('span', { class: e.busy ? 'ep-live' : 'muted' }, status || ''),
      e.done && e.duration ? h('span', { class: 'muted small' }, `${fmtDur(e.duration)} · ลุค ${e.look === s.look ? (s.look_label || e.look) : (e.look || '')}`) : null),
    h('div', { class: 'acts' },
      h('button', { type: 'button', class: 'btn', onclick: () => go('series', { id: s.id, ep: e.n }) }, 'เปิดตอน'),
      !e.done && !e.busy && (e.paused || e.error) ? h('button', { type: 'button', class: 'btn', onclick: async () => {
        await post(`/api/studio/series/${s.id}/ep/${e.n}/resume`, {}, `ทำตอนที่ ${e.n} ต่อแล้ว`);
        refresh();
      } }, 'ทำต่อ') : null));
}

// the places: each one's plates, three frames of one meta.ai clip of the empty place. A WIDE shot attaches the
// wide view; any other shot the side behind its speaker (the first speaker at a place side ก, the next side ข)
const PLATE_TH = { wide: 'ภาพกว้าง', a: 'มุม ก', b: 'มุม ข' };
function placesSection(s, refresh) {
  const busy = (s.episodes || []).some(e => e.busy) || s.setup.busy;
  // already asked for and waiting for the quota: the ticker goes on by itself, so no button asks again
  const queued = s.stage === 'locs' && !s.setup.busy && !!s.paused;
  const missing = s.locs.filter(l => !l.plates.length && !l.error);
  const failed = s.locs.filter(l => !l.plates.length && l.error);
  const todo = missing.length + failed.length;
  const waiting = s.locs.filter(l => l.needs).length;
  return h('section', { class: 'make-sec' }, h('h2', null, 'สถานที่ประจำ'),
    h('p', { class: 'muted' }, 'ภาพสถานที่ว่างๆ 3 มุมที่แนบไปกับทุกช็อต: ช็อตมุมกว้างใช้ภาพกว้าง ช็อตอื่นใช้มุมด้านหลังคนพูด (คนแรกที่พูดในฉากได้มุม ก คนถัดไปได้มุม ข) ภาพที่มีคนติดมาจะไม่ถูกแนบ'),
    queued && waiting ? h('p', { class: 'ser-note' }, `ภาพฉาก ${waiting} สถานที่เข้าคิวแล้ว ระบบจะทำเองเมื่อโควตาพอ`)
    : todo ? h('div', { class: 'acts' }, h('button', { type: 'button', class: 'btn primary', disabled: busy, title: busy ? 'รอให้งานที่ทำอยู่เสร็จก่อน' : null, onclick: async () => {
      if (!confirm(`ทำภาพฉาก ${todo} สถานที่ (${[...missing, ...failed].map(l => l.name || l.code).join(', ')})? ใช้โควตา meta.ai สถานที่ละ 1 วิดีโอ (ถ้ามีคนติดมาจะลองอีก 1 ครั้ง)`)) return;
      await post(`/api/studio/series/${s.id}/locs`, {}, 'เริ่มทำภาพฉากแล้ว');
      refresh();
    } }, `ทำภาพฉากที่ยังไม่มี (${todo})`)) : null,
    h('div', { class: 'place-grid' }, ...s.locs.map(l => placeCard(s, l, busy, refresh, queued && l.needs))));
}

function placeCard(s, l, busy, refresh, queued) {
  const plates = l.plates.length ? l.plates : null;
  const note = l.error ? h('span', { class: 'err small' }, `ทำไม่สำเร็จ: ${l.error}`)
    : l.redo ? h('span', { class: s.setup.busy ? 'ep-live small' : 'muted small' }, 'รอทำภาพใหม่')
    : queued ? h('span', { class: 'muted small' }, 'เข้าคิวแล้ว รอโควตา')
    : l.people ? h('span', { class: 'ser-note small' }, 'ยังมีคนติดในบางมุม มุมนั้นจะไม่ถูกแนบ')
    : !plates ? h('span', { class: 'muted small' }, l.still_url ? 'ยังไม่มีภาพฉาก (ภาพเดิมจากช็อตแนบเฉพาะถ้าไม่มีคนในภาพ)' : 'ยังไม่มีภาพฉาก') : null;
  if (queued) busy = true;
  return h('article', { class: 'place' },
    h('b', null, `${l.name || l.code}`, h('span', { class: 'muted small' }, ` ${l.code}`)),
    l.desc ? h('p', { class: 'place-desc', title: l.desc }, l.desc) : null,
    h('div', { class: 'plates' }, ...(plates
      ? plates.map(p => h('figure', { class: 'plate' + (p.people ? ' people' : '') },
          h('a', { href: p.url, target: '_blank', rel: 'noopener', 'aria-label': `${l.name || l.code} ${PLATE_TH[p.name]} (เปิดภาพเต็ม)` },
            h('img', { src: p.url, alt: '', loading: 'lazy' })),
          h('figcaption', null, PLATE_TH[p.name] + (p.people ? ' · มีคน' : ''))))
      : ['wide', 'a', 'b'].map((p, i) => h('figure', { class: 'plate' },
          i === 0 && l.still_url ? h('img', { src: l.still_url, alt: '', loading: 'lazy' }) : h('div', { class: 'plate-none' }, l.code),
          h('figcaption', null, i === 0 && l.still_url ? 'ภาพเดิมจากช็อต' : PLATE_TH[p]))))),
    note,
    h('div', { class: 'acts' },
      h('button', { type: 'button', class: 'btn', disabled: busy, title: queued ? 'เข้าคิวแล้ว' : busy ? 'รอให้งานที่ทำอยู่เสร็จก่อน' : null, onclick: async () => {
        const msg = plates ? `ทำภาพฉาก ${l.name || l.code} ใหม่? ใช้โควตา meta.ai 1 วิดีโอ และช็อตต่อจากนี้จะใช้ภาพใหม่`
          : `ทำภาพฉาก ${l.name || l.code}? ใช้โควตา meta.ai 1 วิดีโอ`;
        if (!confirm(msg)) return;
        if (plates) await post(`/api/studio/series/${s.id}/loc/${l.code}/retake`, {}, 'กำลังทำภาพฉากใหม่');
        else await post(`/api/studio/series/${s.id}/locs`, { codes: [l.code] }, 'เริ่มทำภาพฉากแล้ว');
        refresh();
      } }, plates ? 'ทำใหม่' : 'ทำภาพฉาก'),
      l.clip_url ? h('a', { class: 'btn', href: l.clip_url, target: '_blank', rel: 'noopener' }, 'ดูคลิปฉาก') : null));
}

function bibleSection(s) {
  const b = s.bible || {};
  const parts = [];
  if (b.logline) parts.push(h('p', { class: 'ser-logline' }, b.logline));
  if ((b.world || []).length) parts.push(h('h3', null, 'กติกาของโลกในเรื่อง'), h('ul', null, ...b.world.map(x => h('li', null, x))));
  if ((b.secrets || []).length) parts.push(h('h3', null, 'ความลับของเรื่อง'),
    h('ul', null, ...b.secrets.map(x => h('li', null, x.text, x.ep ? h('span', { class: 'muted' }, ` (เฉลยตอนที่ ${x.ep})`) : null))));
  if ((s.outline || []).length) parts.push(h('h3', null, 'โครงทั้งซีซัน'), h('div', { class: 'table-wrap' }, h('table', { class: 'outline' },
    h('thead', null, h('tr', null, ...['ตอน', 'ชื่อตอน', 'เป้า', 'จุดพลิก', 'ปมค้าง'].map(x => h('th', { scope: 'col' }, x)))),
    h('tbody', null, ...s.outline.map(o => h('tr', null, h('td', null, o.n), h('td', null, o.title), h('td', null, o.goal), h('td', null, o.twist), h('td', null, o.cliff)))))));
  if (!parts.length) return h('span');
  return h('section', { class: 'make-sec ser-bible' }, h('h2', null, 'ไบเบิลของเรื่อง'), ...parts);
}

// ---------- one episode ----------
// '' = handled by the edit on its own (a J-cut, a cut past the melt or past a split word): nothing to show
export const FLAG_TH = { no_speech: 'ไม่ได้ยินเสียงพูด', line_off: 'พูดไม่ตรงบท', voice_off: 'เสียงไม่เหมือนช็อตอื่น', morph: 'เปิดด้วยภาพรูปอ้างอิง',
  head_word: '', jcut: '', melt: '' };
const LANG_TH = { zh: 'จีน', en: 'อังกฤษ', ja: 'ญี่ปุ่น', ko: 'เกาหลี', lo: 'ลาว', km: 'เขมร', vi: 'เวียดนาม', my: 'พม่า', id: 'อินโดนีเซีย', ms: 'มลายู' };
export const flagTh = f => f.startsWith('lang_') ? `ไม่ใช่ภาษาไทย (${LANG_TH[f.slice(5)] || f.slice(5)})` : (FLAG_TH[f] ?? f);

async function episode(view, sid, n) {
  const root = h('div', { class: 'ser' });
  view.append(root);
  let looks = [];
  try {
    looks = (await api('/api/studio/looks?kind=drama')).looks || [];
  } catch (e) { /* the recut box just has no choices */ }
  const label = id => (looks.find(l => l.id === id) || { label: id }).label;
  const sr = await api(`/api/studio/series/${sid}`).catch(() => null);
  async function refresh(fromPoll) {
    if (fromPoll && userBusy(root)) return later(() => refresh(true));
    let e, edits = { running: [] };
    try {
      e = await api(`/api/studio/series/${sid}/ep/${n}`);
      if (!e.pending) edits = await api(`/api/studio/drama/${e.job}/edits`).catch(() => edits);
    } catch (er) {
      root.replaceChildren(err(er), h('button', { type: 'button', class: 'btn', onclick: () => go('series', { id: sid }) }, 'กลับไปที่ซีรีส์'));
      return;
    }
    const running = new Map((edits.running || []).map(t => [t.look, t]));
    const again = () => refresh();
    const name = epName(sr, { n, title: e.title });
    swap(root, [
      h('div', { class: 'ser-head' },
        h('div', null, h('h2', { class: 'ser-title' }, `ตอนที่ ${n}${name ? ': ' + name : ''}`),
          h('p', { class: e.busy ? 'ep-live' : 'muted' }, e.busy ? ((e.log || []).slice(-1)[0] || e.status) : (e.error ? `ผิดพลาด: ${e.error}` : e.status))),
        h('button', { type: 'button', class: 'btn', onclick: () => go('series', { id: sid }) }, 'กลับไปที่ซีรีส์')),
      h('div', { class: 'ep-top' },
        e.media_url ? h('video', { class: 'ep-player', src: e.media_url, poster: e.cover_url, controls: true, playsinline: true, preload: 'metadata' })
          : h('div', { class: 'ep-player pending-box' }, h('b', null, 'ยังไม่ได้ตัดต่อ'), h('span', { class: 'muted' }, 'ตัดต่อเองเมื่อถ่ายครบทุกช็อต')),
        h('div', { class: 'ep-info' },
          e.hook ? h('p', null, h('span', { class: 'muted' }, 'พาดหัว: '), e.hook.replace(/[[\]]/g, '')) : null,
          e.summary ? h('p', null, h('span', { class: 'muted' }, 'เรื่องย่อ: '), e.summary) : null,
          e.cliff ? h('p', null, h('span', { class: 'muted' }, 'ปมค้าง: '), e.cliff) : null,
          e.caption ? h('p', { class: 'small' }, h('span', { class: 'muted' }, 'แคปชัน: '), e.caption) : null,
          (e.lint || []).length ? h('p', { class: 'ser-note' }, 'บทยังไม่ตรงกฎ: ' + e.lint.join(' / ')) : null,
          (e.doctor || []).length ? h('p', { class: 'small muted' }, 'สิ่งที่ meta.ai แก้ในบท: ' + e.doctor.join(' / ')) : null,
          h('p', { class: 'small muted' }, `ถ่ายใหม่อัตโนมัติไปแล้ว ${e.retakes_used} ช็อต`),
          e.pending ? null : recutBox(e, looks, label, running, again))),
      h('h2', { class: 'remix-h' }, e.pending ? 'ช็อต' : `ช็อต (${e.shots.length})`),
      e.pending ? h('p', { class: 'muted' }, 'meta.ai ยังเขียนบทตอนนี้ไม่เสร็จ ช็อตจะขึ้นที่นี่เมื่อได้บท')
        : h('div', { class: 'shot-grid' }, ...e.shots.map(s => shotCard(sid, n, e, s, again)))]);
    if (e.busy || running.size) later(() => refresh(true), e.busy ? 3000 : 5000);
  }
  await refresh();
}

function recutBox(e, looks, label, running, refresh) {
  const sel = h('select', { class: 'field', 'aria-label': 'ลุคตัดต่อ', 'data-keep': 'recut-look' }, ...looks.map(l => h('option', { value: l.id, selected: l.id === e.look }, l.label)));
  const newer = new Set(e.newer || []);  // cut again after it became the episode's file
  const outs = (e.outs || []).map(id => h('li', null,
    h('a', { href: `/api/studio/series/${e.sid}/ep/${e.n}/out/${id}.mp4`, target: '_blank', rel: 'noopener' }, label(id)),
    id === e.look && !newer.has(id) ? h('span', { class: 'ok-note' }, ' ใช้เป็นไฟล์ตอนอยู่') : [
      id === e.look ? h('span', { class: 'small muted' }, ' ตัดใหม่แล้ว ไฟล์ตอนยังเป็นแบบก่อน ') : null,
      h('button', { type: 'button', class: 'btn', disabled: e.busy, onclick: async () => {
        await post(`/api/studio/series/${e.sid}/ep/${e.n}/use`, { look: id }, `ตอนนี้ใช้ลุค ${label(id)} แล้ว`);
        refresh();
      } }, id === e.look ? 'ใช้ไฟล์ที่ตัดใหม่' : 'ใช้เป็นไฟล์ตอน')]));
  const busyLooks = [...running.keys()].map(label).join(', ');
  return h('div', { class: 'ep-recut' },
    h('h3', null, 'ตัดต่อใหม่'),
    h('div', { class: 'acts' }, sel,
      h('button', { type: 'button', class: 'btn', disabled: e.busy || !e.shots.every(s => s.has_clip), onclick: async () => {
        await post(`/api/studio/series/${e.sid}/ep/${e.n}/recut`, { look: sel.value }, `เริ่มตัดต่อลุค ${label(sel.value)} (ประมาณ 4 นาที)`);
        refresh();
      } }, icon('i-remix'), 'ตัดต่อ'),
      h('button', { type: 'button', class: 'btn', onclick: () => go('remix', { job: e.job }) }, 'เทียบลุคใน Remix')),
    busyLooks ? h('p', { class: 'ep-live small' }, `กำลังตัดต่อ: ${busyLooks}`) : null,
    outs.length ? h('ul', { class: 'out-list' }, ...outs) : null);
}

function scoreClass(q) {
  if (!q || q.score === null || q.score === undefined) return '';
  return q.score >= 75 ? 'good' : q.score >= 50 ? 'warn' : 'bad';
}

function shotCard(sid, n, e, s, refresh) {
  const media = h('div', { class: 'shot-media' });
  if (s.thumb) {
    const img = h('img', { src: s.thumb, alt: '', loading: 'lazy' });
    const play = h('button', { type: 'button', class: 'shot-play', 'aria-label': `เล่นช็อต ${s.n}`, onclick: () => {
      media.replaceChildren(h('video', { src: s.media, controls: true, autoplay: true, playsinline: true }));
    } }, icon('i-play'));
    media.append(img, play);
  } else {
    media.append(h('div', { class: 'shot-none' }, e.busy ? 'รอถ่าย' : 'ยังไม่มีคลิป'));
  }
  const q = s.qa || {};
  const flags = (q.flags || []).map(flagTh).filter(Boolean);
  const head = h('input', { class: 'field num', type: 'number', step: '0.05', min: 0, max: 30, value: s.head ?? '', placeholder: 'อัตโนมัติ',
    'data-keep': 'head-' + s.k, 'aria-label': `ตัดหัวช็อต ${s.n} (วินาที)` });
  const end = h('input', { class: 'field num', type: 'number', step: '0.05', min: 0, max: 30, value: s.end ?? '', placeholder: 'อัตโนมัติ',
    'data-keep': 'end-' + s.k, 'aria-label': `จบช็อต ${s.n} ที่วินาที` });
  return h('article', { class: 'shot' },
    media,
    h('div', { class: 'shot-tags' }, h('span', { class: 'tag beat-' + (s.beat || '').toLowerCase() }, s.beat), h('span', { class: 'tag' }, s.cam),
      s.loc ? h('span', { class: 'tag', title: s.plate ? `แนบภาพฉาก ${PLATE_TH[s.plate]}` : null }, s.plate ? `${s.loc} · ${PLATE_TH[s.plate]}` : s.loc) : null,
      q.score !== undefined && q.score !== null ? h('span', { class: 'tag score ' + scoreClass(q) }, `QA ${Math.round(q.score)}`) : null),
    h('p', { class: 'shot-line' }, h('b', null, (e.cast || {})[s.who] || s.who), ' ', s.line),
    flags.length ? h('p', { class: 'shot-flags' }, flags.join(' · ')) : null,
    h('details', { class: 'shot-more', 'data-keep': 'more-' + s.k }, h('summary', null, 'ปรับ'),
      h('div', { class: 'shot-trim' }, h('label', null, 'ตัดหัว ', head, ' วิ'), h('label', null, 'จบที่ ', end, ' วิ'),
        h('button', { type: 'button', class: 'btn', disabled: e.busy, onclick: async () => {
          await post(`/api/studio/series/${sid}/ep/${n}/trim`, { k: s.k, head: head.value === '' ? null : Number(head.value), end: end.value === '' ? null : Number(end.value) },
            'บันทึกแล้ว กดตัดต่อเพื่อดูผล');
        } }, 'บันทึก')),
      s.emo ? h('p', { class: 'small muted' }, `อารมณ์: ${s.emo}${s.kw ? ' · คำเด็ด: ' + s.kw : ''}${s.sfx ? ' · เสียง: ' + s.sfx : ''}`) : null,
      s.prompt ? h('p', { class: 'small muted' }, `prompt ${s.prompt.len} ตัวอักษร · เทค ${s.takes}`) : null,
      h('button', { type: 'button', class: 'btn', disabled: e.busy, onclick: async () => {
        if (!confirm(`ถ่ายช็อต ${s.n} ใหม่? ใช้โควตา meta.ai 1 วิดีโอ เทคเดิมยังเก็บไว้`)) return;
        await post(`/api/studio/series/${sid}/ep/${n}/shot/${s.k}/retake`, {}, `กำลังถ่ายช็อต ${s.n} ใหม่`);
        refresh();
      } }, 'ถ่ายช็อตนี้ใหม่')));
}
