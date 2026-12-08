// ช่วยเหลือ: how the studio's jobs are done, step by step, with the quota numbers from the current settings.
import { api, go, h, icon } from './app.js';

export default {
  title: 'ช่วยเหลือ',
  async render(view) {
    let s = null;
    try { s = await api('/api/studio/settings'); } catch (e) { /* the guide still reads fine without the numbers */ }
    const q = (s && s.quota) || { drama_daily_shots: 20, product_reserve: 12, max_retakes: 3 };
    const link = (label, page, params) => h('a', { href: '#', onclick: e => { e.preventDefault(); go(page, params || {}); } }, label);

    const topics = [
      { id: 'daily', title: 'ทำคลิปสินค้าประจำวัน', steps: [
        ['เติมสินค้า', ['ที่ ', link('สินค้า', 'products'), ' วางลิงก์ Shopee ระบบจะดึงรูป ราคา และค่าคอมให้เอง']],
        ['สร้างคลิป', ['ที่ ', link('สร้าง', 'create'), ' เลือกแนวคลิป ลุคตัดต่อ และสินค้า แล้วกดเริ่มทำคลิป ใช้เวลาประมาณ 6–8 นาทีต่อคลิป']],
        ['ตรวจคลิป', ['ที่ ', link('คลัง', 'library'), ' ดูคลิปที่เสร็จ กดที่ปกเพื่อเล่น ดาวน์โหลด หรือเปลี่ยนลุค']],
        ['ตั้งเวลาโพสต์', ['ที่ ', link('โพสต์', 'posts'), ' กดตั้งเวลา ระบบลงให้ตามช่องเวลาของแต่ละเพจ']],
      ] },
      { id: 'remix', title: 'เปลี่ยนลุคคลิปที่ทำแล้ว', steps: [
        ['เลือกคลิป', ['ที่ ', link('Remix', 'remix'), ' เลือกคลิปที่ทำเสร็จแล้ว']],
        ['เลือกลุค', ['กดลุคที่อยากลอง แล้วกดตัดต่อลุคนี้ ประมาณ 1 นาที ไม่ใช้โควตา meta.ai เพราะใช้ภาพและเสียงเดิม']],
        ['เลือกไฟล์ที่จะโพสต์', ['เทียบกับแบบเดิมข้างกัน ถ้าชอบกดใช้ลุคนี้โพสต์ คลิปที่ตั้งเวลาหรือโพสต์ไปแล้วเปลี่ยนไม่ได้']],
      ] },
      { id: 'clone', title: 'ทำซ้ำสูตรของคลิปที่ได้ผลดี', steps: [
        ['เลือกต้นแบบ', ['ที่ ', link('Clone', 'clone'), ' คลิปที่ยอดวิวสูงสุดอยู่บนสุด']],
        ['เลือกสินค้า', ['เลือกสินค้าตัวอื่นจากสต็อกได้ครั้งละไม่เกิน 20 ตัว จะใช้ลุคเดิมหรือเปลี่ยนก็ได้']],
        ['เริ่มทำ', ['ระบบเขียนบทและถ่ายใหม่ทุกคลิปด้วยแนวคลิป แบบเล่า ความยาว คนในคลิป และเสียงเดียวกับต้นแบบ งานนี้ใช้โควตา meta.ai ตามปกติ']],
      ] },
      { id: 'series', title: 'ทำซีรีส์แนวตั้ง', steps: [
        ['เลือกแนวเรื่อง', ['ที่ ', link('Series', 'series'), ' กดสร้างซีรีส์ใหม่ เลือกแนว ใส่ไอเดียหรือปล่อยว่างก็ได้']],
        ['เลือกพล็อต', ['meta.ai เสนอพล็อตให้ 3 แบบ เลือกแบบที่ชอบ หรือขอพล็อตใหม่']],
        ['ตรวจตัวละคร', ['อ่านไบเบิลของเรื่อง แก้หน้าตาหรือเสียงตัวละครได้ก่อนทำหน้านักแสดง']],
        ['ทำหน้านักแสดง', ['ระบบถ่ายหน้าตัวละครทีละตัว ใช้หน้านี้ทุกช็อตทุกตอน']],
        ['ทำตอน', ['กดทำตอนที่ 1 ระบบเขียนบท ถ่ายทีละช็อต ตรวจเสียงและภาพ ถ่ายช็อตเสียซ้ำเอง แล้วตัดต่อด้วยลุคของแนวเรื่อง']],
        ['ตรวจและแก้', ['ในหน้าตอน ปรับหัวท้ายช็อต ถ่ายช็อตใหม่ หรือตัดต่อใหม่ในลุคอื่นได้ ซีรีส์ไม่ถูกโพสต์จนกว่าคุณสั่ง']],
      ] },
    ];

    const nav = h('nav', { class: 'help-nav', 'aria-label': 'หัวข้อ' }, ...topics.map(t => h('a', { href: `#help-${t.id}`, onclick: e => {
      e.preventDefault();
      document.getElementById(`help-${t.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } }, t.title)), h('a', { href: '#help-rules', onclick: e => { e.preventDefault(); document.getElementById('help-rules')?.scrollIntoView({ behavior: 'smooth' }); } }, 'กติกาที่ระบบทำตามเสมอ'),
    h('a', { href: '#help-fix', onclick: e => { e.preventDefault(); document.getElementById('help-fix')?.scrollIntoView({ behavior: 'smooth' }); } }, 'เมื่อมีปัญหา'));

    const body = h('div', { class: 'help-body' },
      ...topics.map(t => h('section', { class: 'help-sec', id: `help-${t.id}` }, h('h2', null, t.title),
        h('ol', { class: 'help-steps' }, ...t.steps.map(([head, text]) => h('li', null, h('b', null, head), h('span', null, ...text)))))),
      h('section', { class: 'help-sec', id: 'help-rules' }, h('h2', null, 'กติกาที่ระบบทำตามเสมอ'),
        h('ul', { class: 'help-list' },
          h('li', null, 'เสียงพูดทุกเสียงมาจาก meta.ai โปรแกรมเพิ่มเฉพาะเพลงคลอและเสียงประกอบ ใส่เพลงของคุณเองได้ที่ ', link('Library', 'assets')),
          h('li', null, `ซีรีส์ถ่ายได้ไม่เกินวันละ ${q.drama_daily_shots} ช็อต และเก็บโควตาไว้ให้คลิปสินค้า ${q.product_reserve} ช็อตเสมอ ถ่ายช็อตเสียซ้ำได้ตอนละ ${q.max_retakes} ช็อต`),
          h('li', null, 'ถ้า meta.ai แจ้งว่าครบโควตาของวัน งานซีรีส์จะหยุดพัก แล้วทำต่อเองหลังโควตารีเซ็ต'),
          h('li', null, 'ไฟล์ที่ตัดต่อทุกไฟล์มีขนาดไม่เกิน 44 MB เพื่อให้โพสต์ลง Facebook ได้'),
          h('li', null, 'ซีรีส์และคลิปที่ไม่ได้อยู่ในคิวโพสต์ ไม่ถูกโพสต์จนกว่าคุณสั่ง'),
          h('li', null, 'ปรับตัวเลขเหล่านี้ได้ที่ ', link('บัญชี', 'account')))),
      h('section', { class: 'help-sec', id: 'help-fix' }, h('h2', null, 'เมื่อมีปัญหา'),
        h('dl', { class: 'help-faq' },
          h('dt', null, 'คลิปค้างที่ขั้นเดิมนาน'), h('dd', null, 'ดูแถบงานด้านบนว่ากำลังทำอะไร งานของ meta.ai ช็อตละ 1–3 นาที ถ้าค้างเกิน 15 นาที ปิดแล้วเปิดโปรแกรมใหม่ งานจะทำต่อจากที่ค้าง'),
          h('dt', null, 'ตอนซีรีส์ขึ้นว่าพักอยู่'), h('dd', null, 'แปลว่าใช้โควตาของซีรีส์วันนี้ครบ หรือมีคลิปสินค้ารอทำ ระบบจะทำต่อเอง ไม่ต้องกดอะไร'),
          h('dt', null, 'ช็อตไหนพูดไม่ตรงบทหรือเสียงเพี้ยน'), h('dd', null, ['เปิดหน้าตอน แล้วกดถ่ายช็อตนี้ใหม่ หรือดูรวมทุกตอนที่ ', link('Voice', 'voice')]),
          h('dt', null, 'อยากใช้หน้าเดิมของโปรแกรม'), h('dd', null, ['หน้าเดิมยังอยู่ครบที่ ', h('a', { href: '/classic' }, '/classic'), ' หรือเปลี่ยนหน้าแรกได้ที่ ', link('บัญชี', 'account')]))));

    view.append(h('div', { class: 'help' }, nav, body),
      h('div', { class: 'acts' }, h('a', { class: 'btn', href: '/classic' }, icon('i-help'), 'เปิดหน้าเดิมของโปรแกรม')));
  },
};
