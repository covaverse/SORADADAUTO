// Live activity: what SORADADAUTO is doing right now, the queue, and every step's log line (polls /api/activity every 3 s).
// Drives the top-bar status pill (#workerPill), the home page feed (#actDock, #actQueue) and a drawer with the full log
// that opens from any [data-activity] element. Pages without the pill get a small floating one. Each poll is also sent
// to the page as a window "ac:activity" event (detail = the response, or null when the server can't be reached).
(function () {
  const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const hm = t => new Date(t * 1000).toLocaleTimeString("th-TH", {hour: "2-digit", minute: "2-digit"});
  const dur = s => s < 60 ? `${s | 0} วิ` : s < 3600 ? `${(s / 60) | 0} นาที` : `${(s / 3600) | 0} ชม. ${((s % 3600) / 60) | 0} นาที`;
  const bad = m => /ผิดพลาด|ไม่สำเร็จ|หลุดอ่าน/.test(m), good = m => /เสร็จ ✓/.test(m);
  let pill = document.getElementById("workerPill");
  if (!pill) {  // a page without the app's top bar: a floating pill with fallback colours
    const st = document.createElement("style");
    st.textContent = `#workerPill{position:fixed;right:12px;bottom:12px;z-index:9999;display:flex;align-items:center;gap:8px;max-width:min(380px,calc(100vw - 24px));
      padding:8px 14px;border-radius:999px;border:1px solid #3E4042;background:#242526;color:#E4E6EB;font:600 13.5px system-ui,sans-serif;cursor:pointer}
      #workerPill span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}#workerPill .dot{width:9px;height:9px;border-radius:50%;background:#8A8D91;flex:none}
      #workerPill .dot.on{background:#45BD62}#workerPill .dot.err{background:#F3685E}
      #acDrawer{position:fixed;inset:0;z-index:9998;background:rgba(0,0,0,.6);display:none;justify-content:flex-end;font:14px system-ui,sans-serif}
      #acDrawer.on{display:flex}#acDrawer .pan{width:min(480px,100vw);height:100%;background:#242526;color:#E4E6EB;display:flex;flex-direction:column}
      #acDrawer header{display:flex;align-items:center;gap:10px;padding:14px 16px;border-bottom:1px solid #3E4042}#acDrawer header h3{margin:0;flex:1}
      #acDrawer .now,#acDrawer .q{padding:8px 16px 0}#acDrawer .feed{flex:1;overflow:auto;padding:8px 16px;align-content:start}
      #acDrawer .r{display:grid;grid-template-columns:44px 1fr;gap:8px;padding:5px 0;border-bottom:1px solid #2F3031}#acDrawer time{color:#8A8D91}
      #acDrawer .r span{color:#B0B3B8}#acDrawer .okr span{color:#45BD62}#acDrawer .errr span{color:#F3685E}`;
    document.head.appendChild(st);
    pill = document.createElement("button");
    pill.id = "workerPill"; pill.setAttribute("data-activity", "");
    pill.innerHTML = '<i class="dot"></i><span>กำลังโหลดสถานะ…</span>';
    document.body.appendChild(pill);
  }
  const drawer = document.createElement("div");
  drawer.id = "acDrawer";
  drawer.innerHTML = `<div class="pan" role="dialog" aria-modal="true" aria-label="สิ่งที่ระบบกำลังทำ">
    <header><h3>สิ่งที่ระบบกำลังทำ</h3><button class="iconbtn" aria-label="ปิด" data-close style="font-size:18px">✕</button></header>
    <div class="now"></div><div class="q"></div><div class="feed"></div></div>`;
  document.body.appendChild(drawer);
  const open = v => { drawer.classList.toggle("on", v); if (v) paint(); };
  document.addEventListener("click", e => {
    if (e.target.closest("[data-activity]")) { e.preventDefault(); open(true); }
    else if (e.target === drawer || e.target.closest("#acDrawer [data-close]")) open(false);
  });
  document.addEventListener("keydown", e => { if (e.key === "Escape") open(false); });

  let last = null, failed = false;
  const rows = list => list.map(e => `<div class="r ${bad(e.msg) ? "errr" : good(e.msg) ? "okr" : ""}"><time>${hm(e.t)}</time>` +
    `<div><b>${esc(e.label)}</b> <span>${esc(e.msg)}</span></div></div>`).join("");
  function paint() {
    const dot = pill.querySelector(".dot"), txt = pill.querySelector("span");
    const dock = document.getElementById("actDock"), qline = document.getElementById("actQueue");
    if (failed || !last) {
      dot.className = "dot err"; txt.textContent = "ติดต่อเซิร์ฟเวอร์ไม่ได้ — โปรแกรมจะเปิดให้ใหม่เอง";
      if (qline) qline.textContent = "ติดต่อเซิร์ฟเวอร์ไม่ได้";
      return;
    }
    const r = last.running, q = last.queued || [], feed = last.feed || [];
    const tail = feed[feed.length - 1];
    if (r) {
      dot.className = "dot on";
      txt.innerHTML = `${esc(r.label)}${r.started ? " · " + dur(last.now - r.started) : ""}${q.length ? ` · รอคิว ${q.length}` : ""} <span style="font-weight:500;opacity:.8">— ${esc(r.last)}</span>`;
    } else {
      dot.className = "dot" + (tail && bad(tail.msg) ? " err" : "");
      txt.textContent = "ว่าง — ไม่มีงานค้าง" + (q.length ? ` · รอคิว ${q.length}` : "");
    }
    const qtxt = q.length ? `รอคิว: ${q.join(", ")}` : "ไม่มีงานรอคิว";
    if (qline) qline.textContent = qtxt;
    if (dock) dock.innerHTML = rows(feed.slice(-8).reverse()) || '<div class="empty">ยังไม่มีบันทึก</div>';
    if (drawer.classList.contains("on")) {
      drawer.querySelector(".now").innerHTML = r ? `<b>${esc(r.label)}</b>${r.started ? " · ทำมา " + dur(last.now - r.started) : ""}<br>${esc(r.last)}`
        : "ว่าง — ไม่มีงานกำลังทำ" + (tail ? ` · ล่าสุด ${esc(tail.label)}: ${esc(tail.msg)}` : "");
      drawer.querySelector(".q").textContent = qtxt;
      drawer.querySelector(".feed").innerHTML = rows(feed.slice(-300).reverse()) || '<div class="empty">ยังไม่มีบันทึก</div>';
    }
  }
  async function tick() {
    try {
      last = await (await fetch("/api/activity")).json();
      failed = false;
    } catch (e) { failed = true; }
    paint();
    window.dispatchEvent(new CustomEvent("ac:activity", {detail: failed ? null : last}));
  }
  tick();
  setInterval(() => { if (!document.hidden || drawer.classList.contains("on")) tick(); }, 3000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(); });
})();
