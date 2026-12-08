"""Remix: a finished product clip in another look. Every look made for a clip is a variant of that batch item
(studio/data/variants.json; batch.json is never written). A variant becomes the file that gets posted only when
nothing can be hurt by swapping it in:

  * the batch is not running,
  * the clip is not scheduled, posted or being checked on any page (a clip waiting in the post queue is swapped only
    while no posting run is queued or running, so the run uploads one whole file),
  * the first swap keeps the original as <name>__classic.mp4 (and its cover as <name>__classic.jpg), so going back
    to "classic" restores it exactly.

A batch created with settings.look (the look picker) gets its clips restyled and swapped in automatically by the
watcher as they finish; the classic files stay next to them."""
import json, os, shutil, threading, time

from .. import APP_DIR, DATA, g, lane, looks, note

PATH = os.path.join(DATA, "variants.json")
_lock = threading.RLock()
P_LOCKED = ("ตั้งเวลาแล้ว", "โพสต์แล้ว", "เช็กในเพจ")   # posts.P_SCHED, P_DONE, P_CHECK
P_WAIT = "รอโพสต์"
HEADLINES = "ABC"


# ---------- records ----------
def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _save(d):
    os.makedirs(DATA, exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def key(bid, idx):
    return f"{bid}:{int(idx)}"


def record(bid, idx):
    return load().get(key(bid, idx)) or {}


def _update(bid, idx, fn):
    with _lock:
        d = load()
        r = d.setdefault(key(bid, idx), {"active": "classic", "variants": {}})
        fn(r)
        _save(d)
        return r


# ---------- the look a batch was made with ----------
# The create page starts batches through the app's own /api/stock/make (which queues them at once), so the look is
# kept here rather than written into a batch.json that the running batch is also saving.
LOOKS_PATH = os.path.join(DATA, "batch_looks.json")


def batch_look(bid):
    try:
        with open(LOOKS_PATH, encoding="utf-8") as f:
            return (json.load(f).get(bid) or {}).get("look")
    except (OSError, ValueError):
        return None


def set_batch_look(bid, look_id):
    if look_id != "classic" and looks.load(look_id).get("kind") != "product":
        raise ValueError("ลุคนี้ไม่ใช่ลุคคลิปสินค้า")
    with _lock:
        try:
            with open(LOOKS_PATH, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            d = {}
        d[bid] = {"look": look_id, "t": time.time()}
        os.makedirs(DATA, exist_ok=True)
        with open(LOOKS_PATH + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(LOOKS_PATH + ".tmp", LOOKS_PATH)


# ---------- where things are ----------
def batches_dir():
    try:
        import auto
        return auto.BATCHES
    except Exception:
        return os.path.join(APP_DIR, "batches")


def jobs_dir():
    return g("JOBS") or os.path.join(APP_DIR, "jobs")


def item(bid, idx):
    """(batch, item, job folder) of a finished clip; ValueError when it is not one."""
    import auto
    b = auto.load(bid)
    idx = int(idx)
    if not 0 <= idx < len(b["items"]):
        raise ValueError("ไม่พบคลิปนี้")
    it = b["items"][idx]
    if it.get("status") != "เสร็จ" or not it.get("video") or not it.get("job"):
        raise ValueError("คลิปนี้ยังทำไม่เสร็จ")
    jd = os.path.join(jobs_dir(), it["job"])
    if not os.path.isfile(os.path.join(jd, "timeline.json")):
        raise ValueError("ไม่พบไฟล์งานของคลิปนี้")
    return b, it, jd


def headlines_of(it):
    """Headline indexes this item has files for: 0 = A (video), 1 = B (video_b), 2 = C (video_c)."""
    return [i for i, k in enumerate(("video", "video_b", "video_c")) if it.get(k)]


# ---------- making a variant ----------
def make(bid, idx, look_id, log=print, replan=True):
    """Render the clip (and its B/C headlines, if it has them) in a look. Returns the variant record."""
    from ..editkit import motion, render
    lk = looks.load(look_id)
    if lk.get("kind") != "product":
        raise ValueError("ลุคนี้ไม่ใช่ลุคคลิปสินค้า")
    b, it, jd = item(bid, idx)
    made = {}
    try:
        for h in headlines_of(it):
            rep = render.render(jd, look_id, log=log, replan=replan, headline=h)
            name = os.path.splitext(os.path.basename(rep["path"]))[0]
            cover = None
            try:
                cover = make_cover(jd, look_id, h, log)
            except Exception as e:
                log(f"ทำปกไม่ได้: {str(e)[:160]}")
            made[HEADLINES[h]] = {"file": os.path.relpath(rep["path"], jd).replace("\\", "/"), "name": name,
                                  "cover": os.path.relpath(cover, jd).replace("\\", "/") if cover else None,
                                  "size_mb": rep.get("size_mb"), "dur": rep.get("dur"), "lufs": rep.get("lufs")}
    finally:
        motion.W.stop()
    first = made.get("A") or next(iter(made.values()), None)
    if first:
        from .. import previews
        previews.offer(look_id, os.path.join(jd, first["file"]),
                       poster=os.path.join(jd, first["cover"]) if first.get("cover") else None, log=log)

    def put(r):
        r.update(job=it["job"], video=it["video"])
        r.setdefault("variants", {})[look_id] = {"look": look_id, "made": time.time(), "files": made}
    rec = _update(bid, idx, put)
    return rec


def make_cover(job_dir, look_id, headline=0, log=print):
    """The reel cover in the look: the clean product frame with the look's headline card where the clip has it."""
    from PIL import Image
    from ..editkit import motion
    from . import adapter
    name = look_id + ("" if not headline else "_" + HEADLINES[int(headline)])
    cl = adapter._json(adapter.cutlist_path(job_dir, name)) or adapter.plan(job_dir, look_id, log=log, headline=headline)
    hook = next((c for c in cl["cards"] if c["kind"] == "hook"), None)
    src = next((os.path.join(job_dir, f) for f in ("cover_frame.jpg", "product.jpg") if os.path.exists(os.path.join(job_dir, f))), None)
    if not src or not hook:
        return None
    im = Image.open(src).convert("RGB")
    # cover the 1080x1920 frame (crop the long side)
    s = max(1080 / im.width, 1920 / im.height)
    im = im.resize((max(1080, round(im.width * s)), max(1920, round(im.height * s))), Image.LANCZOS)
    x0, y0 = (im.width - 1080) // 2, (im.height - 1920) // 2
    im = im.crop((x0, y0, x0 + 1080, y0 + 1920))
    t = hook["timing"][0] + min(0.6, hook["timing"][1] / 2)
    png = motion.still(hook["tpl"], hook["data"], cl.get("theme"), tuple(hook["size"]), t=t, timing=tuple(hook["timing"]))
    card = Image.open(png).convert("RGBA")
    im.paste(card, (int(hook.get("x", 0)), int(hook.get("y", 0))), card)
    out = os.path.join(job_dir, "edit", "out", f"{cl.get('out_name') or look_id}_cover.jpg")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    im.save(out, quality=90)
    return out


# ---------- swapping it in ----------
def _post_rows(bid, idx):
    try:
        import posts
        c = posts.db()
        rows = [dict(r) for r in c.execute("SELECT id, status, page_id FROM posts WHERE batch=? AND idx=?", (bid, int(idx)))]
        c.close()
        return rows
    except Exception:
        return []


def _posting_busy():
    tasks = g("tasks") or {}
    return any(t.get("kind") == "post" and t.get("status") in ("queued", "running") for t in list(tasks.values()))


def can_swap(bid, idx):
    """(ok, why not) for changing the file that gets posted for this clip."""
    running = g("_batch_running")
    if running and running(bid):
        return False, "ชุดคลิปนี้กำลังทำงานอยู่ — รอให้เสร็จก่อน"
    for r in _post_rows(bid, idx):
        if r["status"] in P_LOCKED:
            return False, f"คลิปนี้{r['status']} — เปลี่ยนไฟล์ไม่ได้แล้ว"
        if r["status"] == P_WAIT and _posting_busy():
            return False, "กำลังโพสต์อยู่ — ลองใหม่เมื่อโพสต์เสร็จ"
    return True, ""


def _classic_path(path):
    stem, ext = os.path.splitext(path)
    return f"{stem}__classic{ext}"


def _put(src, dst):
    """Copy src over dst atomically, keeping the first original as dst__classic."""
    keep = _classic_path(dst)
    if os.path.exists(dst) and not os.path.exists(keep):
        shutil.copy2(dst, keep)
    tmp = dst + ".tmp"
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def _restore(dst):
    keep = _classic_path(dst)
    if os.path.exists(keep):
        tmp = dst + ".tmp"
        shutil.copyfile(keep, tmp)
        os.replace(tmp, dst)


def use(bid, idx, look_id, log=print):
    """Make look_id ("classic" = the original) the clip that gets posted. Returns (ok, message)."""
    with _lock:
        ok, why = can_swap(bid, idx)
        if not ok:
            return False, why
        b, it, jd = item(bid, idx)
        folder = os.path.join(batches_dir(), bid)
        rec = record(bid, idx)
        if look_id == "classic":
            for k in ("video", "video_b", "video_c", "cover"):
                if it.get(k):
                    _restore(os.path.join(folder, it[k]))
        else:
            var = (rec.get("variants") or {}).get(look_id)
            if not var:
                return False, "ยังไม่ได้ทำลุคนี้"
            files = var.get("files") or {}
            for h, k in zip(HEADLINES, ("video", "video_b", "video_c")):
                f = files.get(h)
                if it.get(k) and f and os.path.exists(os.path.join(jd, f["file"])):
                    _put(os.path.join(jd, f["file"]), os.path.join(folder, it[k]))
            a = files.get("A") or {}
            if it.get("cover") and a.get("cover") and os.path.exists(os.path.join(jd, a["cover"])):
                _put(os.path.join(jd, a["cover"]), os.path.join(folder, it["cover"]))
        _update(bid, idx, lambda r: r.update(active=look_id, swapped=time.time(), want=None))
    log(f"คลิป {bid} #{int(idx) + 1} ใช้ลุค {look_id} แล้ว")
    return True, ""


# ---------- lane task + watcher ----------
@lane.handler("restyle")
def _restyle(args, log):
    bid, idx, lid = args["bid"], int(args["idx"]), args["look"]
    rec = make(bid, idx, lid, log=log)
    out = {"look": lid, "files": rec["variants"][lid]["files"]}
    if args.get("swap"):
        ok, why = use(bid, idx, lid, log=log)
        out.update(swapped=ok, why=why)
        if not ok:
            _update(bid, idx, lambda r: r.update(want=lid))  # the watcher swaps it in once it is allowed
            log(f"ยังไม่สลับไฟล์: {why}")
    return out


def queue(bid, idx, look_id, swap=False, priority=6):
    looks.load(look_id)
    return lane.submit("restyle", {"bid": bid, "idx": int(idx), "look": look_id, "swap": bool(swap)},
                       priority=priority, key=f"{bid}:{int(idx)}:{look_id}")


def watch_once(days=3):
    """Batches made with a look: restyle each finished clip once, and swap it in as soon as that is allowed."""
    import auto
    cut = time.strftime("%Y%m%d", time.localtime(time.time() - days * 86400))
    recs = load()
    for b in auto.list_batches():
        if b["id"][:8] < cut:
            continue
        try:
            full = auto.load(b["id"])
        except Exception:
            continue
        lid = (full.get("settings") or {}).get("look") or batch_look(b["id"])
        if not lid or lid == "classic":
            continue
        try:
            looks.load(lid)
        except Exception:
            continue
        for i, it in enumerate(full["items"]):
            if it.get("status") != "เสร็จ" or not it.get("video") or not it.get("job"):
                continue
            r = recs.get(key(b["id"], i)) or {}
            if r.get("active") == lid or r.get("gave_up"):
                continue
            if lid not in (r.get("variants") or {}):
                if not lane.busy("restyle", f"{b['id']}:{i}:{lid}"):
                    queue(b["id"], i, lid, swap=True, priority=7)
                continue
            ok, why = use(b["id"], i, lid)
            if not ok and ("ตั้งเวลา" in why or "โพสต์แล้ว" in why or "เช็กในเพจ" in why):
                _update(b["id"], i, lambda rr: rr.update(gave_up=why))
                note(f"ลุค {lid} ไม่ได้ใช้กับคลิป #{i + 1} ของชุด {b['id']}: {why}", kind="restyle")


_watch_started = threading.Event()


def start_watcher(every=30):
    if _watch_started.is_set():
        return
    _watch_started.set()

    def loop():
        time.sleep(20)
        while True:
            try:
                watch_once()
            except Exception as e:
                print("studio restyle watcher:", e)
            time.sleep(every)
    threading.Thread(target=loop, daemon=True, name="studio-restyle-watch").start()
