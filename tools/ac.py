# AutoClip command line: the whole product → clip → Facebook flow through the running server (start.bat, port 5177).
# Every browser step goes through the server's single worker, so this never attaches a second client to Chrome.
#
#   python -X utf8 tools/ac.py status                         queue per page (what is scheduled up to when)
#   python -X utf8 tools/ac.py make PRESET LINK [LINK ...]    import + harvest (waits out a CAPTCHA) + make clips
#   python -X utf8 tools/ac.py check BATCH                    transcript, labels and a frame strip per clip
#   python -X utf8 tools/ac.py relabel BATCH IDX "old=new" ["old=new" ...]   rewrite labels and re-render one clip
#   python -X utf8 tools/ac.py schedule PAGE_ID BATCH[:IDX] [...] [--start "YYYY-MM-DD"] [--times 08:30,12:00,...]
#   python -X utf8 tools/ac.py look URL [CLICK ...]            screenshot the Facebook tab (jobs/fbtest/fb.png)
#
# PRESET = a key of tools/presets.json (hands_male, hands, presenter_me, bow, bow_modest).
import datetime as dt, json, os, re, shutil, sqlite3, subprocess, sys, time, urllib.parse, urllib.request

AC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(AC)
sys.path.insert(0, AC)
API = "http://127.0.0.1:" + (os.environ.get("AC_PORT") or "5177")
PRESETS = json.load(open(os.path.join(AC, "tools", "presets.json"), encoding="utf-8"))
OUT = os.path.join(AC, "jobs", "fbtest")


def call(path, body=None, timeout=60):
    req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    except urllib.error.URLError as e:
        sys.exit(f"เซิร์ฟเวอร์ SORADADAUTO ไม่ตอบ ({e}) — เปิด start.bat ก่อน")


def say(msg):
    """Print and show the line in the web pages' activity panel."""
    print(time.strftime("%H:%M"), msg, flush=True)
    try:
        call("/api/activity/note", {"kind": "cli", "msg": msg}, timeout=5)
    except SystemExit:
        pass


def wait(tid, every=20):
    while tid:
        s = call(f"/api/task/{tid}")
        if s["status"] not in ("queued", "running"):
            return s
        time.sleep(every)


def db():
    c = sqlite3.connect(os.path.join(AC, "catalog.db"))
    c.row_factory = sqlite3.Row
    return c


def pid(link):
    m = re.search(r"i\.(\d+)\.(\d+)", link) or re.search(r"product/(\d+)/(\d+)", link)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    r = db().execute("SELECT id FROM products WHERE src_url=? OR affiliate=? ORDER BY added_at DESC",
                     (link.strip(), link.strip())).fetchone()   # short s.shopee.co.th links
    return r["id"] if r else None


def cmd_status(_):
    c = db()
    for r in c.execute("SELECT page, COUNT(*) n, MIN(when_at) a, MAX(when_at) b FROM posts "
                       "WHERE status IN ('ตั้งเวลาแล้ว','รอโพสต์') GROUP BY page"):
        print(f"{r['page']}: {r['n']} คลิปรอลง {r['a']} → {r['b']}")
    for r in c.execute("SELECT page, MAX(when_at) b FROM posts WHERE status='โพสต์แล้ว' GROUP BY page"):
        print(f"{r['page']}: โพสต์ล่าสุด {r['b']}")


def cmd_make(a):
    preset, links = a[0], a[1:]
    settings = PRESETS[preset]
    body = urllib.parse.urlencode({"links": "\n".join(links)}).encode()
    print(json.loads(urllib.request.urlopen(urllib.request.Request(API + "/api/catalog/import", data=body)).read()))
    ids = [i for i in map(pid, links) if i]
    st = lambda: dict(db().execute(f"SELECT id,status FROM products WHERE id IN ({','.join('?' * len(ids))})", ids).fetchall())
    end = time.time() + 2 * 3600
    while time.time() < end:
        todo = [i for i in ids if st().get(i) in (None, "ใหม่")]
        if not todo:
            break
        wait(call("/api/catalog/harvest", {"ids": todo, "retry": True}).get("task"))
        if any(st().get(i) == "ใหม่" for i in ids):
            say("Shopee ขอยืนยันว่าไม่ใช่บอต — กดยืนยันใน Chrome ของ SORADADAUTO แล้วรอ (ลองใหม่ทุก 6 นาที)")
            time.sleep(360)
    s = st()
    ok = [i for i in ids if s.get(i) == "ดึงแล้ว"]
    say(f"ดึงข้อมูลสินค้าได้ {len(ok)}/{len(ids)} ตัว" + ("" if ok else " — ไม่ได้ทำคลิป"))
    print("ดึงได้", ok, "ดึงไม่ได้", [i for i in ids if i not in ok])
    if not ok:
        return
    r = call("/api/catalog/make", {"ids": ok, "settings": settings, "name": f"{preset} · {time.strftime('%d/%m %H:%M')}"})
    print("batch", r["id"], flush=True)
    wait(r["task"], 60)
    import auto
    for i, it in enumerate(auto.load(r["id"])["items"]):
        print(i, it.get("status"), it.get("video"), it.get("error") or "")
    print(f"ต่อไป: python -X utf8 tools/ac.py check {r['id']}")


def cmd_check(a):
    import numpy as np, pipeline, auto
    bid = a[0]
    b = auto.load(bid)
    m = pipeline._whisper_model()
    only = {int(x) for x in a[1:]}  # optional: check just these item numbers
    for i, it in enumerate(b["items"]):
        if only and i not in only:
            continue
        if it.get("status") != "เสร็จ":
            print(f"[{i}] {it.get('status')} {it.get('error') or ''}")
            continue
        f = os.path.join("batches", bid, it["video"])
        raw = subprocess.run(["ffmpeg", "-v", "quiet", "-i", f, "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                             capture_output=True).stdout
        audio = np.frombuffer(raw, np.float32)
        segs, _ = m.transcribe(audio, language="th", vad_filter=True)
        job = os.path.join("jobs", f"{bid}-{i + 1:03d}")
        labels = json.load(open(os.path.join(job, "timeline.json"), encoding="utf-8")).get("labels")
        strip = os.path.join(OUT, f"check_{bid}_{i}.jpg")
        os.makedirs(OUT, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", f, "-vf",
                        r"select=eq(n\,40)+eq(n\,220)+eq(n\,400)+eq(n\,600),scale=200:-1,tile=4x1",
                        "-frames:v", "1", strip])
        print(f"[{i}] {len(audio) / 16000:.1f}s {it['title'][:50]}")
        print("   เสียง:", " ".join(s.text for s in segs))
        print("   ป้าย:", labels)
        print("   เฟรม:", strip)
    print("เช็ก: ป้ายตัดกลางคำ / ตัวเลขเป็นคำไทย / รีวิวน้อย (<100) / คำว่าใช้จริง ลองแล้ว / สินค้าตรงรูป / ไม่มีภาษาอังกฤษหลุด")


def rerender(bid, i):
    import pipeline, auto
    b = auto.load(bid)
    st = b["settings"]
    job = os.path.join("jobs", f"{bid}-{i + 1:03d}")
    s = json.load(open(os.path.join(job, "script.json"), encoding="utf-8"))
    pipeline.compose(job, "final.mp4", s["hook"], st.get("hl_style") or "keyword", st.get("anim", True),
                     st.get("cta", True), 0.0, st.get("sub"))
    shutil.copyfile(os.path.join(job, "final.mp4"), os.path.join("batches", bid, b["items"][i]["video"]))


def cmd_relabel(a):
    bid, i, pairs = a[0], int(a[1]), a[2:]
    p = os.path.join("jobs", f"{bid}-{i + 1:03d}", "timeline.json")
    t = json.load(open(p, encoding="utf-8"))
    rep = dict(x.split("=", 1) for x in pairs)
    t["labels"] = [rep.get(x, next((v for k, v in rep.items() if k.endswith("*") and x.startswith(k[:-1])), x))
                   for x in t["labels"]]
    json.dump(t, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    rerender(bid, i)
    print("ป้ายใหม่:", t["labels"])


def cmd_schedule(a):
    import posts, library
    page = int(a[0])
    rest = a[1:]
    import stock
    opts = {"--start": None, "--times": ",".join(stock.TIMES)}
    items = []
    k = 0
    while k < len(rest):
        if rest[k] in opts:
            opts[rest[k]] = rest[k + 1]
            k += 2
            continue
        bid, _, idx = rest[k].partition(":")
        if idx:
            items.append((bid, int(idx)))
        else:
            items += [(bid, x["idx"]) for x in posts.batch_items(bid, page)]
        k += 1
    times = opts["--times"].split(",")
    start = dt.datetime.strptime(opts["--start"], "%Y-%m-%d") if opts["--start"] else None
    slots = stock.free_slots(page, len(items), times, start)  # empty slots first, then after the last booking
    ids = []
    for (bid, i), w in zip(items, slots):
        new = posts.queue(bid, [{"idx": i}], w, 60, "00:00", "23:59", page_id=page)
        d = db()
        for x in new:
            d.execute("UPDATE posts SET when_at=? WHERE id=?", (w.strftime("%Y-%m-%d %H:%M"), x))
        d.commit()
        ids += new
        print(f"{w:%d/%m %H:%M}  {bid}:{i}  post {new}")
    if ids:
        s = wait(call("/api/posts/run", {"ids": ids}).get("task"), 30)
        for r in db().execute(f"SELECT id,when_at,status,error FROM posts WHERE id IN ({','.join('?' * len(ids))})", ids):
            print(tuple(r))


def cmd_look(a):
    s = wait(call("/api/task", {"kind": "fblook", "job": "fbtest", "url": a[0] if a else None,
                                "clicks": a[1:], "wait": 4})["task"], 3)
    r = s.get("result") or {}
    print(s["status"], s.get("error") or "", r.get("url"))
    print((r.get("text") or "")[:1500])
    print("ภาพ:", os.path.join(OUT, "fb.png"))


def cmd_backlog(_):
    """Posts that went live over an hour ago but still have no link comment (for the watchdog alert)."""
    c = db()
    cut = (dt.datetime.now() - dt.timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")
    rows = c.execute("SELECT id, page, when_at FROM posts WHERE status IN ('ตั้งเวลาแล้ว','โพสต์แล้ว') "
                     "AND COALESCE(commented,'')='' AND when_at<>'' AND when_at<=? ORDER BY when_at", (cut,)).fetchall()
    print(len(rows))
    for r in rows:
        print(f"  post {r['id']} {r['page']} {r['when_at']}")


if __name__ == "__main__":
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("status", [])
    {"status": cmd_status, "make": cmd_make, "check": cmd_check, "relabel": cmd_relabel,
     "schedule": cmd_schedule, "look": cmd_look, "backlog": cmd_backlog}[cmd](args)
