// Library (assets): what the editor dresses clips with. Music beds by mood (the owner's own files are used first,
// the studio's own bed otherwise), the sound effects, the fonts, and the looks. Speech is never here: it is always
// meta.ai's own voice.
import { api, go, h, icon, toast } from './app.js';
import { lookCard } from './create.js';

const TABS = [
  { id: 'music', label: 'เพลง' },
  { id: 'sfx', label: 'เสียงประกอบ' },
  { id: 'fonts', label: 'ฟอนต์' },
  { id: 'looks', label: 'ลุค' },
];

let playing = null;   // the one sound effect playing now
export default {
  title: 'Library',
  tabs: TABS,
  leave() { if (playing) { playing.pause(); playing = null; } },
  async render(view, ctx) {
    try {
      if (ctx.tab === 'sfx') return await sfx(view);
      if (ctx.tab === 'fonts') return await fonts(view);
      if (ctx.tab === 'looks') return await lookGallery(view);
      return await music(view);
    } catch (e) {
      view.append(h('p', { class: 'err' }, 'โหลดไม่สำเร็จ: ' + e.message));
    }
  },
};

// ---------- music ----------
async function music(view) {
  const d = await api('/api/studio/assets/music');
  view.append(
    h('p', { class: 'lead' }, 'เพลงคลอใต้เสียงพูด แยกตามอารมณ์ ถ้าใส่เพลงของคุณไว้ในอารมณ์ไหน ระบบจะใช้เพลงของคุณก่อน ถ้าไม่มีจะใช้เพลงที่โปรแกรมแต่งเอง'),
    h('p', { class: 'muted small' }, 'ใส่เฉพาะเพลงที่คุณมีสิทธิ์ใช้ เพลงติดลิขสิทธิ์ทำให้คลิปโดนปิดเสียงหรือโดนลบได้ รับไฟล์ mp3 wav m4a ogg flac ไม่เกิน 40 MB'));
  const list = h('div', { class: 'mood-list' });
  view.append(list);
  const draw = data => list.replaceChildren(...data.moods.map(m => moodRow(m, reload)));
  async function reload() { draw(await api('/api/studio/assets/music')); }
  draw(d);
}

function moodRow(m, reload) {
  const file = h('input', { type: 'file', accept: '.mp3,.wav,.m4a,.ogg,.flac,audio/*', class: 'sr-only', id: `up-${m.id}`,
    onchange: async e => {
      const f = e.target.files[0];
      if (!f) return;
      if (f.size > 40 * 1024 * 1024) { toast('ไฟล์ใหญ่เกิน 40 MB', true); return; }
      const fd = new FormData();
      fd.append('file', f);
      label.classList.add('busy');
      try {
        const r = await fetch(`/api/studio/assets/music/${m.id}`, { method: 'POST', body: fd });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(j.error || `อัปโหลดไม่สำเร็จ (${r.status})`);
        toast(`เพิ่ม "${j.name}" ในอารมณ์${m.label}แล้ว`);
        await reload();
      } catch (err) { toast(err.message, true); }
      label.classList.remove('busy');
    } });
  const label = h('label', { class: 'btn', for: `up-${m.id}` }, icon('i-plus'), 'เพิ่มเพลงของคุณ');
  const own = m.files.map(f => h('li', { class: 'mood-file' },
    h('span', { class: 'mood-file-name' }, f.name, f.size_mb ? h('span', { class: 'muted small' }, ` ${f.size_mb} MB`) : null),
    h('audio', { controls: true, preload: 'none', src: f.url }),
    h('button', { type: 'button', class: 'btn', onclick: async () => {
      if (!confirm(`เลิกใช้เพลง "${f.name}"? ไฟล์จะถูกย้ายไปไว้ในโฟลเดอร์ music\\_removed ไม่ได้ลบทิ้ง`)) return;
      try {
        await api(`/api/studio/assets/music/${m.id}/remove`, { json: { i: f.i, name: f.name } });
        toast('ย้ายเพลงออกแล้ว');
        await reload();
      } catch (err) { toast(err.message, true); }
    } }, 'เลิกใช้')));
  return h('section', { class: 'mood' },
    h('div', { class: 'mood-h' },
      h('div', null, h('h2', null, m.label),
        h('p', { class: 'muted small' }, m.looks.length ? `ใช้กับลุค ${m.looks.join(', ')}` : 'ยังไม่มีลุคที่ใช้อารมณ์นี้')),
      h('span', { class: 'tag' + (m.files.length ? ' score good' : '') }, m.files.length ? `ใช้เพลงของคุณ ${m.files.length} เพลง` : 'ใช้เพลงที่โปรแกรมแต่ง')),
    own.length ? h('div', { class: 'mood-own' }, h('span', { class: 'muted small' }, 'เพลงของคุณ ใช้ก่อนเพลงที่โปรแกรมแต่ง'),
      h('ul', { class: 'mood-files' }, ...own)) : null,
    h('div', { class: 'mood-body' },
      h('div', { class: 'mood-made' },
        h('span', { class: 'muted small' }, own.length ? 'เพลงที่โปรแกรมแต่ง ใช้เมื่อไม่มีเพลงของคุณ' : 'เพลงที่โปรแกรมแต่ง (ตัวอย่าง 20 วินาที)'),
        h('audio', { controls: true, preload: 'none', src: m.sample })),
      h('div', null, file, label)));
}

// ---------- sound effects ----------
async function sfx(view) {
  const d = await api('/api/studio/assets/sfx');
  const rec = d.sfx.reduce((n, s) => n + (s.files || []).length, 0);
  view.append(h('style', null, `.sfx-cell{display:grid;gap:6px;align-content:start}
.sfx-vars{display:flex;flex-wrap:wrap;gap:4px;padding-left:4px}
.sfx-var{min-width:28px;height:26px;padding:0 8px;border:1.5px solid var(--line-2);border-radius:999px;background:var(--surface);color:var(--ink-2);font-size:var(--t-xs);font-variant-numeric:tabular-nums;cursor:pointer}
.sfx-var:hover{border-color:var(--ink-3);color:var(--ink)}
.sfx-var.on{background:var(--accent);border-color:var(--accent);color:var(--accent-ink)}
.sfx-var:focus-visible{outline:2px solid var(--accent);outline-offset:2px}`));
  view.append(h('p', { class: 'lead' }, 'เสียงประกอบใส่อัตโนมัติตามจังหวะของเรื่อง เช่น ฮุกเปิดคลิป จุดพลิก และปมค้างท้ายตอน ',
    rec ? `เสียงไหนมีเสียงจริง (${rec} ไฟล์) จะใช้เสียงจริงก่อน สลับแบบกันไปในแต่ละจุด ที่เหลือใช้เสียงที่โปรแกรมสร้างเอง `
      : 'ตอนนี้ใช้เสียงที่โปรแกรมสร้างเองทั้งหมด ',
    'ใส่ไฟล์ของคุณเองได้ที่ ', h('code', null, `${d.folder}\\<ชื่อเสียง>`), ' กดเพื่อฟัง'));
  const play = (el, url) => {
    if (playing) playing.pause();
    const a = new Audio(url);
    playing = a;
    el.classList.add('on');
    a.addEventListener('ended', () => el.classList.remove('on'));
    a.addEventListener('pause', () => el.classList.remove('on'));
    a.play().catch(() => el.classList.remove('on'));
  };
  view.append(h('div', { class: 'sfx-grid' }, ...d.sfx.map(s => {
    const files = s.files || [];
    const b = h('button', { type: 'button', class: 'sfx', 'aria-label': `ฟังเสียง ${s.label}`,
      onclick: () => play(b, files.length ? files[0].url : s.url) },
    h('span', { class: 'sfx-play' }, icon('i-play')), h('b', null, s.label),
    h('span', { class: 'muted small' }, files.length ? `${s.use} · เสียงจริง ${files.length} แบบ` : s.use));
    if (!files.length) return h('div', { class: 'sfx-cell' }, b);  // keeps its height next to cards with chips
    const chip = (label, url, aria, title) => {
      const c = h('button', { type: 'button', class: 'sfx-var', 'aria-label': aria, title, onclick: () => play(c, url) }, label);
      return c;
    };
    return h('div', { class: 'sfx-cell' }, b, h('div', { class: 'sfx-vars' },
      ...files.map((f, i) => chip(String(i + 1), f.url, `ฟัง ${s.label} แบบที่ ${i + 1} (${f.src})`, `${f.src} · ${f.name}`)),
      chip('สร้างเอง', s.url, `ฟัง ${s.label} แบบที่โปรแกรมสร้าง`, 'เสียงที่โปรแกรมสร้างเอง ใช้เมื่อไม่มีเสียงจริง')));
  })));
}

// ---------- fonts ----------
async function fonts(view) {
  const d = await api('/api/studio/assets/fonts');
  // each file gets its own family name here, so every weight shows as itself
  const css = d.fonts.map(f => `@font-face{font-family:'sf-${f.file.replace(/\W/g, '')}';src:url('${f.url}') format('truetype');font-display:swap}`).join('');
  view.append(h('style', null, css));
  const sample = h('input', { class: 'field font-try', type: 'text', maxlength: 60, value: 'ตายไปแล้วหนึ่งครั้ง ครั้งนี้ข้าจะไม่ยอม',
    'aria-label': 'ข้อความตัวอย่าง', oninput: () => draw() });
  const grid = h('div', { class: 'font-grid' });
  view.append(h('p', { class: 'lead' }, 'ฟอนต์ที่ลุคใช้กับพาดหัว ซับ การ์ดชื่อ และชื่อเรื่อง ทุกตัวเป็นฟอนต์เปิด ',
    d.license ? `(${d.license})` : '', ' ใช้ในคลิปเชิงพาณิชย์ได้'),
  h('label', { class: 'font-try-row' }, h('span', { class: 'muted small' }, 'ลองพิมพ์'), sample), grid);
  function draw() {
    const text = sample.value.trim() || 'ของมันต้องมี';
    grid.replaceChildren(...d.fonts.map(f => {
      const cn = f.group === 'พู่กันจีน';
      return h('figure', { class: 'font-card' },
        h('div', { class: 'font-sample', style: `font-family:'sf-${f.file.replace(/\W/g, '')}'`, lang: cn ? 'zh' : 'th' },
          cn ? '重生 · 复仇 · 宫廷' : text),
        h('figcaption', null, h('b', null, `${f.family} ${f.style}`), h('span', { class: 'muted small' }, [f.group, f.use].filter(Boolean).join(' · '))));
    }));
  }
  draw();
}

// ---------- looks (also Creator Hub's look tab) ----------
export async function lookGallery(view) {
  const d = await api('/api/studio/looks');
  const prod = d.looks.filter(l => l.kind === 'product');
  const drama = d.looks.filter(l => l.kind === 'drama');
  view.append(h('p', { class: 'lead' }, 'ลุคคือชุดการตัดต่อทั้งชุด ทั้งพาดหัว ซับ สี การ์ด ทรานสิชัน เสียงประกอบ และเพลง ชี้ที่การ์ดเพื่อดูตัวอย่าง'));
  const use = lk => {
    if (lk.kind === 'product') {
      try { localStorage.setItem('studio.look', lk.id); } catch (e) { /* private mode */ }
      go('create');
    } else {
      go('remix');
    }
  };
  const block = (title, sub, items, how) => h('section', { class: 'make-sec' }, h('h2', null, title), h('p', { class: 'muted' }, sub),
    h('div', { class: 'look-grid' }, ...items.map(lk => {
      const card = lookCard(lk, false, () => use(lk));
      card.setAttribute('aria-label', `${lk.label}: ${how}`);
      return card;
    })));
  view.append(
    block('ลุคคลิปสินค้า', 'กดที่ลุคเพื่อไปสร้างคลิปด้วยลุคนั้น', prod, 'สร้างคลิปด้วยลุคนี้'),
    block('ลุคซีรีส์', 'ซีรีส์ใช้ลุคตามแนวเรื่องอัตโนมัติ กดที่ลุคเพื่อไปตัดต่อตอนที่มีอยู่ใหม่ในลุคนั้น', drama, 'ตัดต่อตอนเดิมด้วยลุคนี้'));
}
