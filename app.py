# AutoClip — local tool: meta.ai (your account) writes the script and makes the video,
# ElevenLabs voices it in Thai, ffmpeg burns subtitles and renders a 9:16 MP4.
# Run: python app.py   then open http://127.0.0.1:5177
import json, os, queue, threading, time, traceback, uuid

from flask import Flask, abort, jsonify, request, send_file, send_from_directory

import datetime as dt

import auto, catalog, fb, library, meta, pipeline, posts, shopee

HERE = os.path.dirname(os.path.abspath(__file__))
JOBS = os.path.join(HERE, "jobs")
os.makedirs(JOBS, exist_ok=True)

app = Flask(__name__, static_folder=None)
import lan  # noqa: E402  other devices on the same Wi-Fi (password login); off unless turned on in the menu
lan.setup(app)
class _TaskQueue:
    """One worker, one Chrome. Cart-clip work goes first: drama tasks wait while anything else is queued, and a
    drama episode runs one step at a time (re-queued after each), so a new batch never waits a whole episode."""
    LOW = {"drama"}
    HIGH = {"comments"}  # cart-link comments jump the queue: a live reel without its link loses sales

    def __init__(self):
        self._q, self._n = queue.PriorityQueue(), 0

    def put(self, t):
        self._n += 1
        self._q.put((1 if t["kind"] in self.LOW else -1 if t["kind"] in self.HIGH else 0, self._n, t))

    def get(self):
        return self._q.get()[2]


# Three lanes run side by side, one per website, each with its own worker thread, its own Playwright connection
# to the same Chrome (meta._context is per thread) and its own tabs. Work for the same site still goes one at a
# time, which is also what keeps Facebook and Shopee from seeing bot-like bursts.
LANES = ("clip", "fb", "shopee")
LANE = {"post": "fb", "comments": "fb", "fbstats": "fb", "fbswitch": "fb", "fblook": "fb",
        "fbtrash": "fb", "fbdelete": "fb",  # SORADADAUTO: page clean-up runs in the Facebook tab too
        "harvest": "shopee", "shopee": "shopee", "offers": "shopee", "peek": "shopee", "affiliate": "shopee",
        "affstats": "shopee", "cookies": "shopee"}  # everything else (batch, drama, meta.ai, TTS, render, login): clip


class _Lanes:
    def __init__(self):
        self.lanes = {n: _TaskQueue() for n in LANES}

    def put(self, t):
        self.lanes[LANE.get(t["kind"], "clip")].put(t)


tasks, q = {}, _Lanes()

# Live activity feed for the web pages: every task's log line, with time and task kind (see /api/activity).
import collections
ACTIVITY = collections.deque(maxlen=400)
KIND_TH = {"batch": "ทำคลิป", "harvest": "ดึงข้อมูลสินค้า", "comments": "คอมเมนต์ลิงก์ตะกร้า", "post": "ตั้งเวลาโพสต์",
           "drama": "ละคร", "fbstats": "ดึงยอดวิว Facebook", "affstats": "ดึงยอด Shopee", "fblook": "เปิดดูหน้าเว็บ",
           "fbswitch": "สลับเพจ", "shopee": "อ่านสินค้า Shopee", "video": "ทำวิดีโอ", "render": "ตัดต่อ",
           "open": "เปิดเบราว์เซอร์", "cookies": "สำรองล็อกอิน", "cli": "SORADADAUTO", "server": "ระบบ",
           "fbtrash": "ย้ายโพสต์ลงถังขยะ", "fbdelete": "ลบโพสต์ถาวร", "aistudio_tts": "เสียง AI Studio"}


LOG_DIR = os.path.join(HERE, "logs")  # kept on disk so a hang or restart can be traced afterwards (not in git)
_log_lock = threading.Lock()


def _logline(name, line):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        with _log_lock, open(os.path.join(LOG_DIR, name), "a", encoding="utf-8") as f:
            f.write(line + chr(10))
    except Exception:
        pass


def _note(kind, msg, tid=None):
    now = time.time()
    ACTIVITY.append({"t": now, "kind": kind, "label": KIND_TH.get(kind, kind), "tid": tid, "msg": str(msg)})
    _logline(f"activity-{time.strftime('%Y%m%d', time.localtime(now))}.log",
             f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(now))} [{kind}:{tid or '-'}] {msg}")


# Jobs that can pick up where they stopped. Their queued/running state is mirrored to logs/running.json, so after a
# crash or restart the server knows what was cut off, writes that to the log, and starts it again.
RESUMABLE = ("batch", "harvest")


def _save_running():
    try:
        live = [{"id": t["id"], "kind": t["kind"], "args": t["args"], "status": t["status"],
                 "started": t.get("started"), "last": (list(t.get("log") or [])[-1:] or [""])[0]}
                for t in list(tasks.values()) if t["kind"] in RESUMABLE and t["status"] in ("queued", "running")]
        os.makedirs(LOG_DIR, exist_ok=True)
        tmp = os.path.join(LOG_DIR, "running.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"t": time.time(), "pid": os.getpid(), "tasks": live}, f, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(LOG_DIR, "running.json"))
    except Exception:
        pass


class _Feed(list):
    """A task's log list that also writes each line to the shared activity feed."""
    def __init__(self, t, old):
        super().__init__(old or [])
        self.t = t

    def append(self, m):
        super().append(m)
        _note(self.t["kind"], m, self.t["id"])


def job_dir(job):
    if not job or not all(c.isalnum() or c == "-" for c in job):
        abort(400)
    d = os.path.join(JOBS, job)
    os.makedirs(os.path.join(d, "clips"), exist_ok=True)
    return d


def clip_list(job):
    d = os.path.join(job_dir(job), "clips")
    return sorted((f for f in os.listdir(d) if f.lower().endswith((".mp4", ".mov", ".webm", ".m4v"))),
                  key=lambda f: os.path.getmtime(os.path.join(d, f)))


def image_path(job):
    d = job_dir(job)
    for f in os.listdir(d):
        if f.startswith("product."):
            return os.path.join(d, f)
    return None


def run_task(t):
    a, job = t["args"], t["args"]["job"]
    d = job_dir(job)
    log = lambda m: t["log"].append(m)
    kind = t["kind"]
    if kind == "batch":
        return auto.run(a["id"], log)
    if kind == "comments":
        return posts.comment_due(log, a.get("ids"))
    if kind == "post":
        return posts.run(a.get("ids"), a.get("dry_run", False), a.get("ai_label", True), log)
    if kind == "drama":
        import drama
        return drama.step(d, a, log)  # one unit per turn; the worker re-queues it behind cart-clip work
    if kind == "harvest":
        return catalog.harvest(a.get("ids"), a.get("retry", False), a.get("affiliate", True), log)
    if kind == "open":
        return meta.open_browser()
    if kind == "shopee":
        log("อ่านลิงก์สินค้า")
        shop, item = shopee.resolve(a["url"])
        log("เปิดหน้าสินค้า Shopee")
        info = shopee.product(shop, item)
        info["affiliate"], info["affiliate_error"] = None, None
        info["social"] = shopee.social_line(info)
        log("แปลงเป็นลิงก์ Affiliate ของคุณ")
        try:
            info["affiliate"] = shopee.affiliate_link(info["url"])
        except Exception as e:
            info["affiliate_error"] = str(e)
        if info["images"]:
            for old in os.listdir(d):
                if old.startswith("product."):
                    os.remove(os.path.join(d, old))
            try:
                shopee.download(info["images"][0], os.path.join(d, "product.jpg"))
            except Exception as e:
                log(f"โหลดรูปสินค้าไม่ได้: {e}")
        if a.get("take_videos", True):
            for i, v in enumerate(info["videos"][:3]):
                log(f"โหลดวิดีโอสินค้าจาก Shopee {i + 1}")
                try:
                    shopee.download(v, os.path.join(d, "clips", f"shopee_{item}_{i}.mp4"))
                except Exception as e:
                    log(f"โหลดวิดีโอไม่ได้: {e}")
        json.dump(info, open(os.path.join(d, "shopee.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        info["clips"] = clip_list(job)
        return info
    if kind == "offers":
        return {"items": shopee.product_links(a.get("page") or "https://affiliate.shopee.co.th/offer/product_offer")}
    if kind == "peek":
        return shopee.peek_video(a["url"], os.path.join(d, "peek"), int(a.get("seconds") or 40))
    if kind == "affiliate":
        return {"affiliate": shopee.affiliate_link(a["url"])}
    if kind == "tts_fallback_test":  # pretend the Gemini API quota is full and voice through pipeline.google_tts
        orig = pipeline._gapi

        def full(path, body=None):
            if "generateContent" in path:
                raise RuntimeError("โควตา Gemini TTS ฟรีเต็มแล้ว (ทดสอบ)")
            return orig(path, body)
        pipeline._gapi = full
        try:
            return {"file": pipeline.google_tts(a["text"], a.get("voice") or "Puck", "ผู้ชายพูดเร็ว")}
        finally:
            pipeline._gapi = orig
    if kind == "aistudio_tts":  # debug/test: speak a line through the AI Studio web page
        import importlib, aistudio
        importlib.reload(aistudio)
        return {"file": aistudio.tts(a["text"], a.get("voice") or "Puck", os.path.join(d, "aistudio_test.wav"),
                                     a.get("style", ""), log)}
    if kind == "login":
        if a.get("site") == "shopee":
            return meta.login(["https://shopee.co.th/buyer/login", "https://affiliate.shopee.co.th/"])
        if a.get("site") == "facebook":
            return meta.login(["https://www.facebook.com/", "https://www.facebook.com/professional_dashboard/"])
        if a.get("site") == "fblang":  # AutoClip reads Facebook's English buttons: user switches the UI language
            return meta.login(["https://www.facebook.com/settings/?tab=language"])
        if a.get("site") == "google":  # AI Studio web TTS: the fallback when the Gemini API quota is used up
            return meta.login(["https://aistudio.google.com/generate-speech"])
        return meta.login()
    if kind == "shot":
        meta.page().screenshot(path=os.path.join(d, "meta.png"))
        return {"file": "meta.png"}
    if kind == "fbswitch":
        import importlib; importlib.reload(fb)
        fb.switch_profile(a["name"], log)
        return {"now": fb.current_profile(fb._tab())}
    if kind == "cookies":  # login backup (meta.save_cookies) + warn when Chrome stopped writing its cookie file
        r = meta.save_cookies()
        log(f"สำรองคุกกี้ล็อกอิน {r.get('saved', 0)} รายการ" + (f" (ข้าม: {r['skipped']})" if r.get("skipped") else ""))
        age = meta.cookie_file_age()
        if age and age > 3 * 3600:
            log("Chrome ไม่ได้บันทึกคุกกี้ลงดิสก์มา " + f"{age / 3600:.0f} ชม. — รีสตาร์ท Chrome ของ SORADADAUTO (ล็อกอินจะถูกคืนจากสำรอง)")
        return r
    if kind == "fbstats":  # Business Suite published table per page → stats.save
        import importlib, stats; importlib.reload(fb); importlib.reload(stats)
        out = {}
        for pg in library.pages():
            if a.get("pages") and pg["id"] not in a["pages"]:
                continue
            if not a.get("pages") and _api_ok(pg["id"]):
                continue  # this page is read by the Graph API (api_views), no browser needed
            try:
                out[pg["fb_name"]] = stats.save_fb(pg["id"], fb.page_stats(pg["fb_name"], log))
            except Exception as e:
                log(f"{pg['fb_name']}: อ่านสถิติไม่ได้ ({e})")
        return out
    if kind == "affstats":  # Shopee Affiliate order/click reports → stats.save_shopee (reloaded each run)
        import importlib, stats; importlib.reload(shopee); importlib.reload(stats)
        return stats.save_shopee(shopee.report_text("orders"), shopee.report_text("clicks", 2), log)
    if kind == "fbtrash":  # move the acting page's old posts/reels to Facebook's trash (restorable 30 days)
        import importlib; importlib.reload(fb)
        if a.get("page"):
            fb.switch_profile(a["page"], log)
        if a.get("url"):  # page timeline: trash post by post through each post's "..." menu
            return fb.feed_trash(a["url"], a.get("keep_text") or [], bool(a.get("dry_run")),
                                 int(a.get("limit") or 2000), log, posts.STOP)
        return fb.trash_old(a.get("keep_ids") or [], a.get("keep_text") or [], bool(a.get("dry_run")),
                            int(a.get("limit") or 2000), log, posts.STOP)
    if kind == "fbdelete":  # PERMANENT bulk delete of the acting page's own posts (content library), keep_text kept
        import importlib; importlib.reload(fb)
        if a.get("page"):
            fb.switch_profile(a["page"], log)
        if a.get("url"):  # page Reels tab: open each reel and delete it from its own "..." menu
            return fb.reels_delete(a["url"], a.get("keep_ids") or [], bool(a.get("dry_run")),
                                   int(a.get("limit") or 2000), log, posts.STOP)
        return fb.delete_old(a.get("keep_text") or [], bool(a.get("dry_run")), int(a.get("batch") or 50), log,
                             posts.STOP)
    if kind == "fblook":
        import importlib; importlib.reload(fb)  # debug task: pick up fb.py edits without a restart
        return fb.look(os.path.join(d, "fb.png"), a.get("url"), a.get("clicks") or [], a.get("wait", 4))
    if kind == "inspect":
        p = meta.page()
        p.screenshot(path=os.path.join(d, "meta.png"))
        return {"url": p.url, "fields": p.evaluate("""() => [...document.querySelectorAll(
            'textarea,input,[contenteditable],[role=textbox]')].map(e => ({tag: e.tagName, type: e.type,
            role: e.getAttribute('role'), ce: e.getAttribute('contenteditable'), ph: e.placeholder ||
            e.getAttribute('aria-placeholder') || e.getAttribute('aria-label'), vis: !!e.offsetParent,
            w: e.offsetWidth, h: e.offsetHeight}))"""),
                "links": p.evaluate("""() => [...document.querySelectorAll('a[href]')].slice(0, 40)
                    .map(a => a.getAttribute('href') + ' | ' + a.innerText.trim().slice(0, 40))""")}
    if kind == "script":
        log("ส่งคำขอให้ meta.ai เขียนบท")
        img = image_path(job) if a.get("use_image") else None
        out = meta.write_script(a["product"], a.get("details", ""), int(a.get("seconds") or 30),
                                a.get("tone") or "สนุก เป็นกันเอง", img, a.get("hook") or "question",
                                a.get("humor", True), a.get("story") or "classic", auto._model_face(a))
        json.dump(out, open(os.path.join(d, "script.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return out
    if kind == "video":
        img = image_path(job) if a.get("use_image") else None
        # One line of the prompt box = one shot; shots come back in order so they cut together in sequence.
        shots = [s.strip(" -•*") for s in a["prompt"].splitlines() if s.strip(" -•*")]
        rounds = int(a.get("count") or 1)
        got, n = [], 0
        for r in range(rounds):
            for k, shot in enumerate(shots):
                n += 1
                log(f"สั่ง meta.ai สร้างช็อต {k + 1}/{len(shots)}" + (f" รอบ {r + 1}" if rounds > 1 else "") + " (ช็อตละ 1-2 นาที)")
                # Same person and look in every shot; otherwise hands, skin, nails and sleeves change between scenes.
                model = library.get("model", int(a["model_id"])) if a.get("model_id") else None
                if model and a.get("lock") is not None:
                    model = {**model, "look": a["lock"] or model["look"]}  # look edited in the form wins
                elif not model and a.get("lock"):
                    model = {"look": a["lock"], "face": 0}
                full = library.shot_text(shot, model)
                if a.get("vstyle"):
                    full += f". Visual style: {a['vstyle']}"
                got += meta.gen_video(full, os.path.join(d, "clips"), a.get("prefix", "Animate: "), img)
        return {"saved": len(got), "new": [os.path.basename(g["file"]) for g in got], "clips": clip_list(job)}
    if kind == "grab":
        got = meta.grab_videos(os.path.join(d, "clips"))
        return {"saved": len(got), "clips": clip_list(job)}
    if kind == "render":
        clips = [os.path.join(d, "clips", c) for c in a["clips"] if c in clip_list(job)]
        if a.get("voice") == pipeline.META_VOICE:  # single clips have no spoken meta shots: narrate with Google
            a["voice"] = "google:Puck"
            log("คลิปเดี่ยวใช้เสียง meta.ai ไม่ได้ — พากย์ด้วย Google Puck แทน")
        out = pipeline.render(d, clips, a["script"].splitlines(), a.get("voice") or pipeline.DEFAULT_VOICE,
                              float(a.get("keep_original") or 0), a.get("sub") or {}, log,
                              a.get("voice_style") or "", a.get("hook_text") or "", a.get("hl_style") or "keyword",
                              a.get("anim", True), a.get("cta", True), a.get("story") or "classic",
                              a.get("motion", True))
        name = f"clip_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
        os.replace(out, os.path.join(d, name))
        if a.get("caption"):
            open(os.path.join(d, name[:-4] + ".txt"), "w", encoding="utf-8").write(a["caption"])
        return {"file": name}
    if kind == "rehook":
        # Same voice and footage, different headline/end card: only the final overlay pass (~15 s).
        if not os.path.exists(os.path.join(d, "base.mp4")):
            raise RuntimeError("ต้องกด พากย์ + ใส่ซับ + ตัดต่อ ก่อนหนึ่งครั้ง")
        name = f"clip_{time.strftime('%Y%m%d_%H%M%S')}.mp4"
        log("ใส่พาดหัวใหม่")
        pipeline.compose(d, name, a.get("hook_text") or "", a.get("hl_style") or "keyword", a.get("anim", True),
                         a.get("cta", True), float(a.get("keep_original") or 0), a.get("sub") or {}, log)
        if a.get("caption"):
            open(os.path.join(d, name[:-4] + ".txt"), "w", encoding="utf-8").write(a["caption"])
        return {"file": name}
    raise ValueError(kind)


RUNNING = {}  # lane -> (task, started): the watchdog below dumps stacks when one runs far too long


def _watchdog():
    """A stuck browser call hangs silently; print every thread's stack if a task runs too long.
    (faulthandler's own timer is process-wide, so it can't serve three lanes.)"""
    import faulthandler, sys
    limit = {"batch": 3600, "harvest": 3600, "post": 3600, "drama": 3600, "fblook": 600, "fbswitch": 300,
             "video": 600, "render": 600}
    warned = set()
    while True:
        time.sleep(30)
        for lane, (t, t0) in list(RUNNING.items()):
            if time.time() - t0 > limit.get(t["kind"], 240) and (t["id"], int((time.time() - t0) // 600)) not in warned:
                warned.add((t["id"], int((time.time() - t0) // 600)))
                print(f"[watchdog] lane {lane}: {t['kind']} {t['id']} running {time.time() - t0:.0f}s", file=sys.stderr)
                faulthandler.dump_traceback(file=sys.stderr)


def worker(lane):
    while True:
        t = q.lanes[lane].get()
        t["status"] = "running"
        if not isinstance(t.get("log"), _Feed):
            t["log"] = _Feed(t, t.get("log"))
        t["started"] = t.get("started") or time.time()
        _note(t["kind"], "เริ่ม", t["id"])
        RUNNING[lane] = (t, time.time())
        _save_running()
        try:
            res = run_task(t)
            if isinstance(res, dict) and res.get("_next"):  # stepwise task (drama): yield the worker, continue later
                t["status"], t["result"] = "queued", res
                q.put(t)
                continue
            t["result"] = res
            t["status"] = "done"
            _note(t["kind"], "เสร็จ ✓", t["id"])
        except Exception as e:
            traceback.print_exc()
            t["error"], t["status"] = str(e), "error"
            _note(t["kind"], f"ผิดพลาด: {e}", t["id"])
        finally:
            RUNNING.pop(lane, None)
            _save_running()


for _lane in LANES:
    threading.Thread(target=worker, args=(_lane,), daemon=True, name=f"lane-{_lane}").start()
threading.Thread(target=_watchdog, daemon=True).start()


def comment_ticker():
    """Every 10 min: when the worker is idle and a post has gone live without its cart-link comment, queue one."""
    import datetime as dt
    while True:
        time.sleep(600)
        try:
            # a drama episode waits in the queue between steps for hours: it must not block comments
            # (the comments task outranks drama in _TaskQueue anyway)
            # one comments task at a time; it outranks everything queued, and a long batch also posts due
            # comments between clips (auto.BETWEEN), so a busy worker no longer delays links for hours
            if any(t["status"] in ("queued", "running") and t["kind"] == "comments" for t in tasks.values()):
                continue
            now = (dt.datetime.now() - dt.timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
            c = posts.db()
            n = c.execute("SELECT COUNT(*) FROM posts WHERE status IN (?,?) AND COALESCE(commented,'')=''"
                          " AND when_at<=?", (posts.P_DONE, posts.P_SCHED, now)).fetchone()[0]
            c.close()
            if n:
                _queue("comments", {})
        except Exception as e:
            print("comment_ticker:", e, flush=True)


def _comments_between_items(log):
    """Called by auto.run between products: post any cart-link comments that came due meanwhile."""
    import datetime as dt
    now = (dt.datetime.now() - dt.timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M")
    c = posts.db()
    n = c.execute("SELECT COUNT(*) FROM posts WHERE status IN (?,?) AND COALESCE(commented,'')=''"
                  " AND when_at<=?", (posts.P_DONE, posts.P_SCHED, now)).fetchone()[0]
    c.close()
    if n:
        log(f"คอมเมนต์ลิงก์ที่ถึงเวลาแล้ว {n} โพสต์ ก่อนทำคลิปต่อ")
        posts.comment_due(log)


# Not used since the lanes: comments belong to the Facebook lane (comment_ticker queues them every 10 min and they
# no longer wait behind clip making). Running them from the clip lane would switch the Facebook profile under a
# post the Facebook lane is uploading.
auto.BETWEEN = None


API_BUSY = threading.Event()


def _api_ok(page_id):
    """Page has a Graph API token and its last API read did not fail."""
    try:
        import fbapi
        r = fbapi._db().execute("SELECT last_error FROM fb_api WHERE page_id=?", (page_id,)).fetchone()
        return bool(r) and not r["last_error"]
    except Exception:
        return False


def api_views():
    """Read every API-connected page now (seconds, no browser, outside the queue). Returns the page ids that
    still need the browser reader: no token, or the API failed this time."""
    import importlib, fbapi, stats
    importlib.reload(fbapi); importlib.reload(stats)
    need = []
    API_BUSY.set()
    try:
        for pg in library.pages():
            if not pg.get("fb_name"):
                continue
            if not fbapi.has_token(pg["id"]):
                need.append(pg["id"])
                continue
            try:
                reels = fbapi.read_page(pg["id"], lambda m: _note("fbapi", m))
                r = stats.save_api(pg["id"], reels or [])
                _note("fbapi", f"{pg['fb_name']}: ยอดวิวจาก API {r['matched']}/{r['rows']} รีลตรงกับคลิป")
            except Exception as e:
                _note("fbapi", f"{pg['fb_name']}: API อ่านไม่ได้ ({e}) — ใช้เบราว์เซอร์แทน")
                need.append(pg["id"])
    finally:
        API_BUSY.clear()
    return need


def refresh_views(shopee=True):
    """API pages in a thread now; pages without a working token + Shopee through the browser queue."""
    def go():
        need = api_views()
        busy = any(t["kind"] == "fbstats" and t["status"] in ("queued", "running") for t in tasks.values())
        if need and not busy:
            _queue("fbstats", {"pages": need})
    threading.Thread(target=go, daemon=True).start()
    if shopee and not any(t["kind"] == "affstats" and t["status"] in ("queued", "running") for t in tasks.values()):
        _queue("affstats", {})


def stats_ticker():
    """Reel numbers + Shopee reports, by themselves. Pages connected to the Graph API are read every hour
    (seconds, outside the queue); the browser reader (pages without a token) and Shopee every 3 h, joining the
    queue behind whatever runs (waiting for a fully idle queue starved it for days while clips were made).
    Times come from the database, so a server restart doesn't reset the clock."""
    import stats, fbapi
    try:
        c = stats.db()
        last_slow = max(c.execute("SELECT MAX(fb_updated) FROM post_stats WHERE COALESCE(source,'browser')='browser'").fetchone()[0] or 0,
                        (stats.summary() or {}).get("updated") or 0)
    except Exception:
        last_slow = 0
    tried_api = 0
    while True:
        time.sleep(600)
        try:
            linked = fbapi._db().execute("SELECT COUNT(*) FROM fb_api").fetchone()[0]
        except Exception:
            linked = 0
        if linked and time.time() - tried_api >= 3600 and not API_BUSY.is_set():
            tried_api = time.time()
            threading.Thread(target=api_views, daemon=True).start()
        if time.time() - last_slow < 3 * 3600:
            continue
        if any(t["kind"] in ("fbstats", "affstats") and t["status"] in ("queued", "running") for t in tasks.values()):
            continue
        last_slow = time.time()
        need = [pg["id"] for pg in library.pages() if pg.get("fb_name") and not _api_ok(pg["id"])]
        if need:
            _queue("fbstats", {"pages": need})
        _queue("affstats", {})


def cookie_ticker():
    """Every 30 min, when the Shopee lane (where it runs) is idle: back up the login cookies (meta.save_cookies)."""
    while True:
        time.sleep(1800)
        if not meta._cdp_up() or any(t["status"] in ("queued", "running") and LANE.get(t["kind"], "clip") == "shopee"
                                     for t in tasks.values()):
            continue
        _queue("cookies", {})


if not os.environ.get("AC_NO_TICKERS"):  # off only for a throwaway test copy of the installed app
    threading.Thread(target=stats_ticker, daemon=True).start()
    threading.Thread(target=cookie_ticker, daemon=True).start()
    threading.Thread(target=comment_ticker, daemon=True).start()


@app.get("/api/version")
def api_version():
    try:
        v = open(os.path.join(HERE, "VERSION"), encoding="utf-8").read().strip()
    except OSError:
        v = "dev"
    return {"version": v, "agent": bool(os.environ.get("AC_AGENT"))}


@app.get("/")
def index():
    return send_from_directory(HERE, "index.html")


@app.post("/api/job")
def new_job():
    job = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    job_dir(job)
    return {"job": job}


@app.get("/api/jobs")
def list_jobs():
    out = []
    for j in sorted(os.listdir(JOBS), reverse=True)[:30]:
        d = os.path.join(JOBS, j)
        if not os.path.isdir(d):
            continue
        finals = sorted(f for f in os.listdir(d) if f.startswith("clip_") and f.endswith(".mp4"))
        out.append({"job": j, "finals": finals})
    return jsonify(out)


@app.get("/api/job/<job>")
def get_job(job):
    d = job_dir(job)
    s = os.path.join(d, "script.json")
    return {"clips": clip_list(job), "script": json.load(open(s, encoding="utf-8")) if os.path.exists(s) else None,
            "image": bool(image_path(job)),
            "finals": sorted(f for f in os.listdir(d) if f.startswith("clip_") and f.endswith(".mp4"))}


@app.post("/api/task")
def add_task():
    a = request.get_json(force=True)
    job_dir(a.get("job"))
    tid = uuid.uuid4().hex[:8]
    tasks[tid] = {"id": tid, "kind": a.pop("kind"), "args": a, "status": "queued", "log": [], "result": None, "error": None}
    q.put(tasks[tid])
    return {"task": tid}


@app.get("/api/task/<tid>")
def get_task(tid):
    t = tasks.get(tid) or abort(404)
    return {k: t[k] for k in ("id", "kind", "status", "log", "result", "error")}


@app.post("/api/upload/<job>")
def upload(job):
    d = job_dir(job)
    kind = request.args.get("kind", "clip")
    f = request.files.get("file") or abort(400)
    ext = os.path.splitext(f.filename or "")[1].lower()
    if kind == "image":
        if ext not in (".jpg", ".jpeg", ".png", ".webp"):
            abort(400)
        for old in os.listdir(d):
            if old.startswith("product."):
                os.remove(os.path.join(d, old))
        f.save(os.path.join(d, "product" + ext))
        return {"ok": True}
    if ext not in (".mp4", ".mov", ".webm", ".m4v"):
        abort(400)
    f.save(os.path.join(d, "clips", f"upload_{int(time.time() * 1000)}{ext}"))
    return {"clips": clip_list(job)}


@app.post("/api/clip-remove/<job>")
def clip_remove(job):
    name = request.get_json(force=True).get("name", "")
    if name in clip_list(job):
        os.remove(os.path.join(job_dir(job), "clips", name))
    return {"clips": clip_list(job)}


@app.get("/files/<job>/<path:name>")
def files(job, name):
    return send_from_directory(job_dir(job), name)


@app.post("/api/batch")
def batch_create():
    """multipart: links (text), csv (file, optional), settings (JSON), name, start_at, limit."""
    f = request.files.get("csv")
    items = auto.parse_links(request.form.get("links", ""), f.read() if f else None)
    start = max(0, int(request.form.get("start_at") or 1) - 1)
    limit = int(request.form.get("limit") or 0)
    items = items[start:start + limit] if limit else items[start:]
    if not items:
        return {"error": "ไม่พบลิงก์ Shopee"}, 400
    b = auto.create(items, json.loads(request.form.get("settings") or "{}"), request.form.get("name", ""))
    return {"id": b["id"], "count": len(items)}


def _batch_running(bid):
    return any(t["kind"] == "batch" and t["args"].get("id") == bid and t["status"] in ("queued", "running")
               for t in tasks.values())


@app.post("/api/batch/<bid>/start")
def batch_start(bid):
    auto.load(bid)
    if _batch_running(bid):
        return {"ok": True, "already": True}
    tid = uuid.uuid4().hex[:8]
    tasks[tid] = {"id": tid, "kind": "batch", "args": {"id": bid, "job": "batch"}, "status": "queued",
                  "log": [], "result": None, "error": None}
    q.put(tasks[tid])
    _save_running()
    return {"ok": True, "task": tid}


@app.post("/api/batch/<bid>/stop")
def batch_stop(bid):
    auto.STOP.add(bid)
    return {"ok": True}


@app.get("/api/batch/<bid>")
def batch_get(bid):
    b = auto.load(bid)
    t = next((t for t in reversed(list(tasks.values())) if t["kind"] == "batch" and t["args"].get("id") == bid), None)
    b["running"] = _batch_running(bid)
    b["log"] = (t or {}).get("log", [])[-6:]
    b["task_error"] = (t or {}).get("error")
    return jsonify(b)


@app.get("/api/batches")
def batch_list():
    return jsonify(auto.list_batches())


@app.get("/clips")
def clips_page():
    return send_from_directory(HERE, "clips.html")


@app.get("/activity.js")
def activity_js():
    return send_from_directory(HERE, "activity.js")


@app.get("/api/activity")
def activity():
    since = float(request.args.get("since") or 0)
    run = next((t for t in tasks.values() if t["status"] == "running"), None)
    queued = [KIND_TH.get(t["kind"], t["kind"]) for t in tasks.values() if t["status"] == "queued"]
    cur = None
    if run:
        cur = {"kind": run["kind"], "label": KIND_TH.get(run["kind"], run["kind"]), "started": run.get("started"),
               "last": (run["log"][-1] if run["log"] else "เริ่ม")}
    lanes = [{"lane": ln, "id": t["id"], "kind": t["kind"], "label": KIND_TH.get(t["kind"], t["kind"]),
              "batch": t["args"].get("id"), "started": t.get("started"), "last": (list(t["log"])[-1:] or ["เริ่ม"])[0]}
             for ln, (t, _) in list(RUNNING.items())]
    return {"now": time.time(), "running": cur, "queued": queued, "lanes": lanes, "pid": os.getpid(),
            "feed": [e for e in ACTIVITY if e["t"] > since][-120:]}


@app.post("/api/activity/note")
def activity_note():
    a = request.get_json(silent=True) or request.form
    _note(a.get("kind") or "cli", a.get("msg") or "")
    return {"ok": True}


@app.get("/views")
def views_page():
    return send_from_directory(HERE, "views.html")


@app.get("/stock")
def stock_page():
    return send_from_directory(HERE, "stock.html")


@app.get("/api/stock/overview")
def stock_overview():
    import stock
    return jsonify(stock.overview())


@app.get("/docs/facebook-api")
def facebook_api_doc():
    """The token how-to (docs/facebook-api.md) as a plain readable page with clickable links."""
    import html as H, re as R
    md = open(os.path.join(HERE, "docs", "facebook-api.md"), encoding="utf-8").read()
    body = []
    for line in md.splitlines():
        t = H.escape(line)
        t = R.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
        t = R.sub(r"`(.+?)`", r"<code>\1</code>", t)
        t = R.sub(r"(https://[^\s<)]+)", r'<a href="\1" target="_blank" rel="noopener">\1</a>', t)
        if t.startswith("# "):
            t = f"<h1>{t[2:]}</h1>"
        elif t.startswith("## "):
            t = f"<h2>{t[3:]}</h2>"
        elif t.startswith("&gt; "):
            t = f"<p class=q>{t[5:]}</p>"
        elif t.strip():
            t = f"<p>{t}</p>"
        body.append(t)
    return ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
            "<title>เชื่อม Facebook API</title><style>body{font:16px/1.7 'Leelawadee UI',sans-serif;max-width:760px;"
            "margin:24px auto;padding:0 16px}p{margin:4px 0}h2{margin-top:28px}code{background:#eee;padding:1px 6px;"
            "border-radius:4px}.q{background:#fde9df;padding:6px 12px;border-radius:8px}a{color:#c2410c}</style>"
            + "\n".join(body))


@app.get("/api/views")
def views_data():
    import importlib, stats; importlib.reload(stats)
    out = stats.dashboard()
    out["refreshing"] = [t["kind"] for t in tasks.values()
                         if t["kind"] in ("fbstats", "affstats") and t["status"] in ("queued", "running")]
    if API_BUSY.is_set():
        out["refreshing"].append("fbapi")
    import fbapi
    out["api"] = fbapi.status()
    return jsonify(out)


@app.post("/api/fbapi/connect")
def fbapi_connect():
    """Body {token}: a long-lived user token. Swapped for Page tokens at once; the user token is not kept."""
    import importlib, fbapi; importlib.reload(fbapi)
    tok = (request.get_json(force=True).get("token") or "").strip()
    if len(tok) < 20:
        return {"error": "วาง token ก่อน"}, 400
    try:
        r = fbapi.connect(tok)
    except Exception as e:
        return {"error": str(e)}, 400
    if r["linked"]:
        refresh_views(shopee=False)
    return r


@app.post("/api/fbapi/disconnect")
def fbapi_disconnect():
    import fbapi
    fbapi.disconnect()
    return {"ok": True}


@app.get("/api/stats")
def stats_summary():
    import stats
    return jsonify(stats.summary() or {})


@app.post("/api/stats/refresh")
def stats_refresh():
    """Read Business Suite (views per reel, every page) and the Shopee Affiliate reports again."""
    busy = [t["id"] for t in tasks.values() if t["kind"] in ("fbstats", "affstats") and t["status"] in ("queued", "running")]
    if busy or API_BUSY.is_set():
        return {"ok": True, "already": busy}
    refresh_views()
    return {"ok": True}


# ---------- read-only views for the dashboard UI (dash.py: never writes, never touches Chrome) ----------
@app.get("/api/dashboard")
def api_dashboard():
    import dash
    return jsonify(dash.dashboard(request.args.get("days") or 28))


@app.get("/api/planner")
def api_planner():
    import dash
    a = request.args
    return jsonify(dash.planner(a.get("start", ""), a.get("days") or 7, a.get("page", "")))


@app.get("/api/logins")
def api_logins():
    import dash
    return jsonify(dash.logins())


@app.get("/api/cliplib")
def cliplib_list():
    import cliplib
    return jsonify(cliplib.clips())


@app.get("/api/cliplib/<bid>/<int:idx>/prompts")
def cliplib_prompts(bid, idx):
    import cliplib
    if not all(c.isalnum() or c == "-" for c in bid):
        abort(404)
    try:
        return cliplib.prompts(bid, idx)
    except (OSError, IndexError, KeyError):
        abort(404)


@app.get("/batchfiles/<bid>/<path:name>")
def batch_files(bid, name):
    if not all(c.isalnum() or c == "-" for c in bid):
        abort(400)
    return send_from_directory(os.path.join(auto.BATCHES, bid), name)


# ---------- product catalog (bulk stage 1) ----------
def _queue(kind, args):
    tid = uuid.uuid4().hex[:8]
    tasks[tid] = {"id": tid, "kind": kind, "args": {**args, "job": kind}, "status": "queued", "log": [],
                  "result": None, "error": None}
    q.put(tasks[tid])
    _save_running()
    return tid


def _harvest_busy():
    return any(t["kind"] == "harvest" and t["status"] in ("queued", "running") for t in tasks.values())


@app.post("/api/catalog/import")
def catalog_import():
    f = request.files.get("csv")
    return catalog.import_links(request.form.get("links", ""), f.read() if f else None)


@app.get("/api/catalog")
def catalog_list():
    out = catalog.listing(request.args.get("status", ""), request.args.get("q", ""), request.args.get("sort", "commission"))
    t = next((t for t in reversed(list(tasks.values())) if t["kind"] == "harvest"), None)
    out.update(running=_harvest_busy(), paused=catalog.STATE["paused"], log=catalog.STATE["log"][-5:],
               task_error=(t or {}).get("error"))
    return jsonify(out)


@app.post("/api/catalog/harvest")
def catalog_harvest():
    if _harvest_busy():
        return {"ok": True, "already": True}
    a = request.get_json(force=True)
    return {"ok": True, "task": _queue("harvest", {"ids": a.get("ids") or None, "retry": bool(a.get("retry")),
                                                   "affiliate": a.get("affiliate", True)})}


@app.post("/api/catalog/stop")
def catalog_stop():
    catalog.STOP.set()
    return {"ok": True}


@app.post("/api/catalog/mark")
def catalog_mark():
    a = request.get_json(force=True)
    ids = [i for i in a.get("ids", []) if isinstance(i, str)]
    if ids:
        if a.get("what") == "pick":
            catalog.set_field(ids, picked=1 if a.get("on", True) else 0)
        elif a.get("what") == "skip":
            catalog.set_field(ids, status=catalog.S_SKIP, picked=0)
        elif a.get("what") == "renew":
            catalog.set_field(ids, status=catalog.S_NEW, error="")
    return {"ok": True}


@app.post("/api/catalog/autopick")
def catalog_autopick():
    a = request.get_json(force=True)
    return catalog.autopick(float(a.get("min_rating") or 0), int(a.get("min_sold") or 0),
                            float(a.get("min_commission") or 0), int(a.get("top") or 0))


@app.post("/api/catalog/make")
def catalog_make():
    a = request.get_json(force=True)
    try:
        b = catalog.to_batch(a.get("ids") or [], a.get("settings") or {}, a.get("name", ""))
    except ValueError as e:
        return {"error": str(e)}, 400
    tid = _queue("batch", {"id": b["id"]})
    return {"id": b["id"], "count": len(b["items"]), "task": tid}


# ---------- stock: the simple home-page flow (stock.py) ----------
@app.get("/api/stock")
def stock_get():
    import stock
    out = stock.listing()
    pages = library.pages()
    import meta
    out.update(styles=stock.STYLES, story_types=meta.STORY_TYPES, batches=stock.batches(), pages=pages,
               last_slot={p["id"]: stock.last_slot(p["id"]) for p in pages if isinstance(p, dict) and "id" in p},
               fetching_now=_harvest_busy())
    return jsonify(out)


@app.post("/api/stock/add")
def stock_add():
    import stock
    try:
        r = stock.add((request.get_json(silent=True) or {}).get("links", ""))
    except ValueError as e:
        return {"error": str(e)}, 400
    if r["fetch"]:
        r["task"] = _queue("harvest", {"ids": r["fetch"], "retry": True, "affiliate": True})
    return r


@app.post("/api/stock/retry")
def stock_retry():
    import stock
    ids = [x["id"] for x in stock.listing()["failed"] + stock.listing()["fetching"]]
    if not ids:
        return {"ok": True, "count": 0}
    return {"ok": True, "count": len(ids), "task": _queue("harvest", {"ids": ids, "retry": True, "affiliate": True})}


@app.post("/api/stock/remove")
def stock_remove():
    ids = [i for i in (request.get_json(force=True).get("ids") or []) if isinstance(i, str)]
    if ids:
        catalog.set_field(ids, status=catalog.S_SKIP, picked=0)
    return {"ok": True}


@app.get("/api/stock/export.zip")
def stock_export():
    """Product stock as one file for another computer (stockio.py): products only, never posts, pages or models."""
    import stockio
    a = request.args
    try:
        f, n = stockio.export("clear" if a.get("links") == "clear" else "keep", a.get("video") == "1", a.get("used") == "1")
    except ValueError as e:
        return {"error": str(e)}, 400
    return send_file(f, mimetype="application/zip", as_attachment=True,
                     download_name=f"soradadauto-stock-{n}-{dt.datetime.now():%Y%m%d}.zip")


@app.post("/api/stock/import")
def stock_import():
    import stockio
    f = request.files.get("file")
    if not f:
        return {"error": "เลือกไฟล์ .zip ก่อน"}, 400
    try:
        return stockio.load(f.stream)
    except ValueError as e:
        return {"error": str(e)}, 400


@app.post("/api/stock/make")
def stock_make():
    import stock
    a = request.get_json(force=True)
    try:
        b = stock.make(a.get("style"), int(a.get("n") or 0), a.get("ids") or None, a.get("angles") or 1,
                       a.get("angle") or None)
    except ValueError as e:
        return {"error": str(e)}, 400
    return {"id": b["id"], "count": len(b["items"]), "task": _queue("batch", {"id": b["id"]})}


@app.post("/api/stock/schedule")
def stock_schedule():
    """Book a finished batch into the page's next free slots. idxs (optional): only these clips of the batch, so the
    web page can leave out clips the checker put on hold (catalog/clip_notes.json). Without idxs: every unbooked clip."""
    import stock
    a = request.get_json(force=True)
    page = int(a.get("page_id") or 1)
    idxs = a.get("idxs")
    if idxs is not None:
        try:
            idxs = {int(i) for i in idxs}
        except (TypeError, ValueError):
            return {"error": "รายการคลิปไม่ถูกต้อง"}, 400
        if not idxs:
            return {"error": "ไม่มีคลิปที่ตั้งเวลาได้ในชุดนี้"}, 400
    ids = stock.schedule(a["batch"], page, idxs=idxs)
    if not ids:
        return {"error": "ไม่มีคลิปที่เสร็จแล้วและยังไม่ได้ตั้งเวลาในชุดนี้"}, 400
    c = posts.db()
    when = [r[0] for r in c.execute(f"SELECT when_at FROM posts WHERE id IN ({','.join('?' * len(ids))}) ORDER BY when_at", ids)]
    c.close()
    task = _queue("post", {"ids": ids, "dry_run": False, "ai_label": True})  # serial worker: runs after any current post task
    return {"ids": ids, "when": when, "task": task}


def _post_busy():
    return any(t["kind"] == "post" and t["status"] in ("queued", "running") for t in tasks.values())


@app.get("/api/posts")
def posts_list():
    bid = request.args.get("batch", "")
    pid = int(request.args.get("page") or 1)
    t = next((t for t in reversed(list(tasks.values())) if t["kind"] == "post"), None)
    out = {"posts": posts.listing(bid or None, pid), "running": _post_busy(),
           "log": (t or {}).get("log", [])[-6:], "task_error": (t or {}).get("error")}
    if bid:
        out["items"] = posts.batch_items(bid, pid)
    return jsonify(out)


@app.post("/api/posts/queue")
def posts_queue():
    a = request.get_json(force=True)
    try:
        start = dt.datetime.strptime(a.get("start") or "", "%Y-%m-%dT%H:%M")
    except ValueError:
        start = dt.datetime.now()
    try:
        ids = posts.queue(a["batch"], a.get("rows") or [], start, max(10, int(a.get("gap") or 120)),
                          a.get("day_from") or "09:00", a.get("day_to") or "22:00", bool(a.get("now")),
                          int(a.get("page_id") or 1))
    except ValueError as e:
        return {"error": str(e)}, 400
    return {"ids": ids}


@app.post("/api/posts/run")
def posts_run():
    if _post_busy():
        return {"ok": True, "already": True}
    a = request.get_json(force=True)
    return {"task": _queue("post", {"ids": a.get("ids") or None, "dry_run": bool(a.get("dry_run")),
                                    "ai_label": a.get("ai_label", True)})}


@app.post("/api/posts/comments")
def posts_comments():
    a = request.get_json(force=True, silent=True) or {}
    return {"ok": True, "task": _queue("comments", {"ids": a.get("ids")})}


@app.post("/api/posts/stop")
def posts_stop():
    posts.STOP.set()
    return {"ok": True}


@app.post("/api/posts/cancel")
def posts_cancel():
    posts.cancel([int(i) for i in request.get_json(force=True).get("ids", [])])
    return {"ok": True}


# ---------- models (นายแบบ/นางแบบ) and pages ----------
@app.get("/api/library")
def library_list():
    return {"models": library.models(), "pages": library.pages()}


@app.post("/api/library/<kind>")
def library_save(kind):
    if kind not in ("model", "page"):
        abort(400)
    try:
        return {"id": library.save(kind, request.get_json(force=True))}
    except ValueError as e:
        return {"error": str(e)}, 400


@app.post("/api/library/model/<int:i>/photo")
def library_photo(i):
    f = request.files.get("file") or abort(400)
    ext = os.path.splitext(f.filename or "")[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp", ".heic"):
        return {"error": "ใช้ไฟล์รูป jpg/png/webp"}, 400
    return {"photo": library.set_photo(i, f.read(), ext)}


@app.get("/modelfiles/<path:name>")
def model_files(name):
    return send_from_directory(library.PHOTOS, name)


@app.post("/api/library/<kind>/<int:i>/delete")
def library_delete(kind, i):
    if kind not in ("model", "page"):
        abort(400)
    library.delete(kind, i)
    return {"ok": True}


# ---------- 🎬 short drama series ----------
@app.get("/api/drama")
def drama_list():
    import drama
    running = {t["args"].get("job"): t for t in tasks.values() if t["kind"] == "drama" and t["status"] in ("queued", "running")}
    out = drama.list_series()
    for sr in out:
        for e in sr["episodes"]:
            t = running.get(e["job"])
            e["busy"] = bool(t)
            e["log"] = (t or {}).get("log", [])[-2:]
            if not t and e.get("status") not in ("เสร็จ",):
                last = next((x for x in reversed(list(tasks.values())) if x["kind"] == "drama"
                             and x["args"].get("job") == e["job"]), None)
                e["error"] = (last or {}).get("error")
    return jsonify(out)


@app.post("/api/drama/series")
def drama_new():
    import drama
    a = request.get_json(force=True)
    try:
        return drama.new_series(a.get("title", ""), a.get("world", ""), a.get("cast") or [], a.get("style", ""),
                                a.get("speech", ""), a.get("shots") or 16, a.get("seconds") or 150, a.get("genre", ""))
    except ValueError as e:
        return {"error": str(e)}, 400


def _drama_queue(sid, job, n):
    tid = uuid.uuid4().hex[:8]
    job_dir(job)
    tasks[tid] = {"id": tid, "kind": "drama", "args": {"job": job, "series": sid, "n": n}, "status": "queued",
                  "log": [], "result": None, "error": None}
    q.put(tasks[tid])
    return tid


@app.post("/api/drama/<sid>/episode")
def drama_episode(sid):
    """Next episode (or resume one that stopped: {n})."""
    import drama
    a = request.get_json(force=True)
    if a.get("n"):
        n = int(a["n"])
        job = f"drama-{sid}-ep{n:02d}"
    else:
        job, n = drama.add_episode(sid, a.get("idea", ""))
    if any(t["kind"] == "drama" and t["args"].get("job") == job and t["status"] in ("queued", "running")
           for t in tasks.values()):
        return {"ok": True, "already": True}
    return {"job": job, "n": n, "task": _drama_queue(sid, job, n)}


@app.post("/api/drama/post")
def drama_post():
    """Post (or schedule) a finished episode to a page from the pages library — no cart, no link comment."""
    a = request.get_json(force=True)
    job = a.get("job", "")
    if not job.startswith("drama-"):
        abort(400)
    when = None
    if a.get("when"):
        try:
            when = dt.datetime.strptime(a["when"], "%Y-%m-%dT%H:%M")
        except ValueError:
            return {"error": "รูปแบบวันเวลาไม่ถูก"}, 400
    try:
        pid = posts.queue_drama(job_dir(job), int(a.get("page_id") or 1), when, a.get("caption"))
    except (ValueError, FileNotFoundError) as e:
        return {"error": str(e)}, 400
    if _post_busy():
        return {"id": pid, "queued_only": True}
    return {"id": pid, "task": _queue("post", {"ids": [pid], "dry_run": bool(a.get("dry_run")), "ai_label": True})}


@app.get("/dramafiles/<job>/<path:name>")
def drama_files(job, name):
    if not job.startswith("drama-"):
        abort(400)
    return send_from_directory(job_dir(job), name)


@app.get("/api/catalog/export.csv")
def catalog_export():
    return app.response_class(catalog.export_csv(), mimetype="text/csv",
                              headers={"Content-Disposition": "attachment; filename=catalog.csv"})


@app.get("/catalogfiles/<pid>/<path:name>")
def catalog_files(pid, name):
    try:
        return send_from_directory(catalog.folder(pid), name)
    except ValueError:
        abort(400)


@app.get("/api/voices")
def api_voices():
    try:
        return jsonify(pipeline.voices())
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.post("/api/lan/restart")
def lan_restart():
    """Restart the server so a LAN on/off change takes effect (start.bat in a new window, after this one exits)."""
    if any(t["status"] in ("queued", "running") for t in tasks.values()):
        return {"error": "ยังมีงานทำอยู่ — รอให้เสร็จก่อน แล้วค่อยรีสตาร์ท (หรือปิดเปิด start.bat เอง)"}, 409
    import subprocess

    def go():
        time.sleep(0.5)
        if os.environ.get("AC_AGENT"):  # the installed tray agent starts the server again by itself
            os._exit(0)
        env = dict(os.environ, AC_NOBROWSER="1")
        subprocess.Popen('cmd /c "timeout /t 3 /nobreak >nul & start "SORADADAUTO" /min start.bat"', cwd=HERE, env=env,
                         creationflags=0x00000008)  # DETACHED_PROCESS: survives this process
        os._exit(0)
    threading.Thread(target=go, daemon=True).start()
    return {"ok": True}


@app.get("/api/credits")
def api_credits():
    try:
        return pipeline.credits()
    except Exception as e:
        return {"error": str(e)}, 500


def _resume_interrupted():
    """On boot: log what the last run left unfinished and start those jobs again (AC_NORESUME=1 to skip)."""
    path = os.path.join(LOG_DIR, "running.json")
    try:
        prev = json.load(open(path, encoding="utf-8"))
    except Exception:
        prev = {"tasks": []}
    _note("server", f"เริ่มเซิร์ฟเวอร์ pid {os.getpid()}")
    left = prev.get("tasks") or []
    if not left:
        _save_running()
        return
    when = time.strftime("%H:%M:%S", time.localtime(prev.get("t") or 0))
    for x in left:
        _note("server", f"งานค้างจากรอบก่อน (pid {prev.get('pid')}, บันทึกล่าสุด {when}): {KIND_TH.get(x['kind'], x['kind'])} "
                        f"{x['args'].get('id') or ''} [{x['status']}] ทำถึง: {x.get('last') or '-'}", x["id"])
    if os.environ.get("AC_NORESUME"):
        _note("server", "AC_NORESUME — ไม่ทำงานค้างต่อ")
        _save_running()
        return
    for x in left:
        try:
            if x["kind"] == "batch" and x["args"].get("id"):
                bid = x["args"]["id"]
                auto.load(bid)
                if not _batch_running(bid):
                    tid = _queue("batch", {"id": bid})
                    _note("server", f"ทำคลิปต่อ {bid} → งาน {tid}", tid)
            elif x["kind"] == "harvest" and not _harvest_busy():
                a = {k: v for k, v in x["args"].items() if k != "job"}
                tid = _queue("harvest", a)
                _note("server", f"ดึงข้อมูลสินค้าต่อ → งาน {tid}", tid)
        except Exception as e:
            _note("server", f"ทำงานค้างต่อไม่ได้ ({x['kind']} {x['args'].get('id') or ''}): {e}")
    _save_running()


try:  # SORADADAUTO Studio (looks, new editor, story engine v2, library, new UI): optional, see studio/__init__.py
    import studio; studio.setup(app, globals())  # noqa: E702
except Exception as _e:
    print("studio off:", _e)

if __name__ == "__main__":
    _resume_interrupted()
    print(f"SORADADAUTO: http://127.0.0.1:{lan.PORT}", flush=True)
    if lan.enabled():
        print("จากเครื่องอื่นในวง Wi-Fi: " + "  ".join(lan.addresses()), flush=True)
    app.run(lan.host(), lan.PORT, threaded=True)
