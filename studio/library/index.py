"""One index of everything the library shows, rebuilt at most every TTL seconds:

  works       finished batch clips (the file that gets posted, with its active look), drama episodes
  characters  presenters/hands/drama cast photos (the app's models) and series cast faces
  scenes      series locations (story engine v2: each place's plates, the wide view and its two sides)
  hooks       the headline each finished clip used, on that clip's cover

Items carry ids only; files are found again from the id on the server (thumb/media routes), never from a path
the browser sends. Post status comes from the posts table (any page): posted, scheduled, waiting, failed."""
import json, os, re, struct, threading, time

from .. import APP_DIR, g

TTL = 20.0
_lock = threading.Lock()
_cache = {"t": 0.0, "items": [], "paths": {}}
_dur = {}

# posts.P_* strings -> chip keys
P_STATE = {"โพสต์แล้ว": "posted", "เช็กในเพจ": "posted", "ตั้งเวลาแล้ว": "sched", "รอโพสต์": "wait",
           "ทดสอบผ่าน": "wait", "ไม่สำเร็จ": "fail"}
STATE_TH = {"posted": "โพสต์แล้ว", "sched": "ตั้งเวลาแล้ว", "wait": "รอโพสต์", "fail": "โพสต์ไม่สำเร็จ", "none": "ยังไม่โพสต์"}
PLATE_TH = {"wide": "ภาพกว้าง", "a": "มุม ก", "b": "มุม ข"}


def mp4_duration(path):
    """Seconds, read from the mp4 header (moov/mvhd): no ffprobe, so hundreds of clips index fast."""
    try:
        st = os.stat(path)
        hit = _dur.get(path)
        if hit and hit[0] == st.st_mtime_ns:
            return hit[1]
        d = None
        with open(path, "rb") as f:
            pos, end = 0, st.st_size
            while pos + 8 <= end and d is None:
                f.seek(pos)
                size, typ = struct.unpack(">I4s", f.read(8))
                hl = 8
                if size == 1:
                    size, hl = struct.unpack(">Q", f.read(8))[0], 16
                elif size == 0:
                    size = end - pos
                if size < hl:
                    break
                if typ == b"moov":
                    c, stop = pos + hl, pos + size
                    while c + 8 <= stop:
                        f.seek(c)
                        csize, ctyp = struct.unpack(">I4s", f.read(8))
                        if ctyp == b"mvhd":
                            ver = f.read(4)[0]
                            if ver == 1:
                                f.read(16)
                                ts, du = struct.unpack(">IQ", f.read(12))
                            else:
                                f.read(8)
                                ts, du = struct.unpack(">II", f.read(8))
                            d = round(du / ts, 2) if ts else None
                            break
                        if csize < 8:
                            break
                        c += csize
                    break
                pos += size
        _dur[path] = (st.st_mtime_ns, d)
        return d
    except (OSError, struct.error, IndexError):
        return None


def hook_text(h):
    """A headline as people read it: no [keyword] marks or | separators."""
    return re.sub(r"\s+", " ", re.sub(r"[\[\]]", "", h.replace("|", " "))).strip()


def _dirs():
    try:
        import auto
        batches = auto.BATCHES
    except Exception:
        batches = os.path.join(APP_DIR, "batches")
    return batches, g("JOBS") or os.path.join(APP_DIR, "jobs")


def _posts():
    """(batch, idx) -> (state, when, url) of its most advanced post row on any page."""
    rank = {"posted": 4, "sched": 3, "fail": 2, "wait": 1}
    out = {}
    try:
        import posts
        c = posts.db()
        for r in c.execute("SELECT batch, idx, status, when_at, fb_url, posted_at FROM posts"):
            st = P_STATE.get(r["status"])
            if not st:
                continue
            k = (r["batch"], int(r["idx"] or 0))
            if k not in out or rank[st] > rank[out[k][0]]:
                out[k] = (st, r["when_at"] or "", r["fb_url"] or "")
        c.close()
    except Exception:
        pass
    return out


def _models():
    try:
        import library as applib
        return {int(m["id"]): dict(m) for m in applib.models()}
    except Exception:
        return {}


def _photo(m):
    try:
        import library as applib
        p = applib.photo_path(m)
        return p if p and os.path.isfile(p) else None
    except Exception:
        return None


def _variants():
    try:
        from ..product import restyle
        return restyle.load()
    except Exception:
        return {}


def _read(p):
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def series_dir():
    try:
        import drama
        return drama.SERIES_DIR
    except Exception:
        return os.path.join(APP_DIR, "series")


def _series():
    """sid -> series dict, from series/<sid>.json (the app's layout; story engine v2 keeps the same file and puts
    its faces and place stills in series/<sid>/)."""
    out, d = {}, series_dir()
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return out
    for fn in names:
        if fn.endswith(".json"):
            s = _read(os.path.join(d, fn))
            if isinstance(s, dict):
                out[str(s.get("id") or fn[:-5])] = s
    return out


def _series_file(sid, f):
    """A file a series refers to, kept inside series/<sid>/ (None for anything that would leave it)."""
    if not f or not isinstance(f, str):
        return None
    base = os.path.normpath(os.path.join(series_dir(), sid))
    p = os.path.normpath(os.path.join(base, f))
    return p if p.startswith(base + os.sep) and os.path.isfile(p) else None


def build():
    batches, jobs = _dirs()
    posted, models, variants, series = _posts(), _models(), _variants(), _series()
    items, paths = [], {}

    def add(item, **files):
        items.append(item)
        paths[item["id"]] = files

    # ---- batch clips ----
    try:
        bids = sorted((d for d in os.listdir(batches) if os.path.isfile(os.path.join(batches, d, "batch.json"))), reverse=True)
    except OSError:
        bids = []
    for bid in bids:
        b = _read(os.path.join(batches, bid, "batch.json"))
        if not b:
            continue
        st = b.get("settings") or {}
        m = models.get(int(st.get("model_id") or 0)) if str(st.get("model_id") or "").isdigit() else None
        creator = (m or {}).get("name") or b.get("name") or bid
        for i, it in enumerate(b.get("items") or []):
            if it.get("status") != "เสร็จ" or not it.get("video"):
                continue
            video = os.path.join(batches, bid, it["video"])
            if not os.path.isfile(video):
                continue
            cover = os.path.join(batches, bid, it["cover"]) if it.get("cover") else None
            ps = posted.get((bid, i))
            state = ps[0] if ps else "none"
            var = variants.get(f"{bid}:{i}") or {}
            mtime = os.path.getmtime(video)
            item = {"id": f"b.{bid}.{i}", "src": "batch", "kind": "video", "tab": "works",
                    "title": it.get("title") or it.get("video"), "creator": creator, "dur": mp4_duration(video),
                    "status": state, "status_th": STATE_TH[state], "when": ps[1] if ps else "", "url": ps[2] if ps else "",
                    "look": var.get("active") if var.get("active") not in (None, "classic") else None,
                    "t": mtime, "bid": bid, "idx": i, "job": it.get("job"), "batch_name": b.get("name") or bid,
                    "hook": it.get("hook") or "", "page_id": st.get("page_id")}
            add(item, video=video, cover=cover if cover and os.path.isfile(cover) else None)
            hook = (it.get("hook") or "").strip()
            if hook:
                add({"id": f"h.{bid}.{i}", "src": "batch", "kind": "image", "tab": "hooks", "title": hook_text(hook),
                     "creator": it.get("title") or "", "status": state, "status_th": STATE_TH[state], "t": mtime,
                     "bid": bid, "idx": i, "angle": it.get("angle") or ""},
                    video=video, cover=cover if cover and os.path.isfile(cover) else None)

    # ---- drama episodes ----
    try:
        jids = sorted(os.listdir(jobs), reverse=True)
    except OSError:
        jids = []
    for jid in jids:
        jd = os.path.join(jobs, jid)
        ep = _read(os.path.join(jd, "episode.json")) if os.path.isfile(os.path.join(jd, "episode.json")) else None
        if not ep:
            continue
        video = os.path.join(jd, "final.mp4")
        if not os.path.isfile(video):
            continue
        cover = os.path.join(jd, "cover.jpg")
        ps = posted.get((jid, 0))
        state = ps[0] if ps else "none"
        sname = (series.get(str(ep.get("series") or "")) or {}).get("title") or ep.get("series_name") or "ซีรีส์"
        item = {"id": f"d.{jid}", "src": "drama", "kind": "video", "tab": "works",
                "title": ep.get("title") or f"ตอนที่ {ep.get('ep') or ''}".strip(), "creator": sname,
                "dur": mp4_duration(video), "status": state, "status_th": STATE_TH[state], "when": ps[1] if ps else "",
                "url": ps[2] if ps else "", "look": None, "t": os.path.getmtime(video), "job": jid,
                "series": ep.get("series"), "ep": ep.get("n") or ep.get("ep")}
        add(item, video=video, cover=cover if os.path.isfile(cover) else None)

    # ---- characters: the app's models (presenters, hands, drama cast) ----
    kinds_th = {"hands": "มือ", "presenter": "พรีเซนเตอร์", "drama": "ตัวละคร"}
    for mid, m in sorted(models.items()):
        photo = _photo(m)
        if not photo:
            continue
        add({"id": f"m.{mid}", "src": "model", "kind": "image", "tab": "characters", "title": m.get("name") or f"#{mid}",
             "creator": kinds_th.get(m.get("kind") or "", "นายแบบ/นางแบบ"), "status": "none", "status_th": "",
             "t": os.path.getmtime(photo), "model_id": mid}, cover=photo)

    # ---- series (story engine v2): cast faces and places, kept in series/<sid>/ ----
    for sid, s in sorted(series.items()):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", sid):
            continue
        name = s.get("title") or s.get("name") or sid
        for k, c in enumerate(s.get("cast") or []):
            p = _series_file(sid, c.get("face") or c.get("photo")) if isinstance(c, dict) else None
            if p and not (c.get("model_id") and str(c["model_id"]).isdigit() and int(c["model_id"]) in models):
                add({"id": f"c.{sid}.{k}", "src": "series", "kind": "image", "tab": "characters",
                     "title": c.get("name") or f"ตัวละคร {k + 1}", "creator": name, "status": "none", "status_th": "",
                     "t": os.path.getmtime(p), "series": sid}, cover=p)
        for k, (lname, loc) in enumerate(sorted((s.get("locs") or {}).items())):
            title = (loc.get("name") if isinstance(loc, dict) else None) or lname
            plates = loc.get("plates") if isinstance(loc, dict) and isinstance(loc.get("plates"), dict) else {}
            shown = False
            for pk in ("wide", "a", "b"):  # a place's plates: the wide view and its two sides
                p = _series_file(sid, (plates.get(pk) or {}).get("file") if isinstance(plates.get(pk), dict) else None)
                if p:
                    shown = True
                    add({"id": f"s.{sid}.{k}.{pk}", "src": "series", "kind": "image", "tab": "scenes",
                         "title": f"{title} · {PLATE_TH[pk]}", "creator": name, "status": "none", "status_th": "",
                         "t": os.path.getmtime(p), "series": sid, "loc": lname, "plate": pk}, cover=p)
            p = None if shown else _series_file(sid, loc.get("still") if isinstance(loc, dict) else loc)
            if p:
                add({"id": f"s.{sid}.{k}", "src": "series", "kind": "image", "tab": "scenes", "title": title,
                     "creator": name, "status": "none", "status_th": "", "t": os.path.getmtime(p), "series": sid}, cover=p)
    return items, paths


def snapshot(force=False):
    with _lock:
        if force or time.time() - _cache["t"] > TTL:
            items, paths = build()
            _cache.update(t=time.time(), items=items, paths=paths)
        return _cache["items"], _cache["paths"]


def files(item_id):
    """The files of one item ({video, cover}) or None."""
    _, paths = snapshot()
    if item_id not in paths:
        _, paths = snapshot(force=True)
    return paths.get(item_id)


def query(tab="works", f="all", q="", sort="new", offset=0, limit=240):
    items, _ = snapshot()
    tab_items = [it for it in items if it["tab"] == tab]
    counts = {"all": len(tab_items),
              "video": sum(1 for it in tab_items if it["kind"] == "video"),
              "image": sum(1 for it in tab_items if it["kind"] == "image"),
              "wait": sum(1 for it in tab_items if it["kind"] == "video" and it["status"] in ("none", "wait", "sched", "fail")),
              "posted": sum(1 for it in tab_items if it["status"] == "posted")}
    tabs = {t: sum(1 for it in items if it["tab"] == t) for t in ("works", "characters", "scenes", "hooks")}
    sel = tab_items
    if f == "video":
        sel = [it for it in sel if it["kind"] == "video"]
    elif f == "image":
        sel = [it for it in sel if it["kind"] == "image"]
    elif f == "wait":
        sel = [it for it in sel if it["kind"] == "video" and it["status"] in ("none", "wait", "sched", "fail")]
    elif f == "posted":
        sel = [it for it in sel if it["status"] == "posted"]
    q = (q or "").strip().lower()
    if q:
        sel = [it for it in sel if q in " ".join(str(it.get(k) or "") for k in ("title", "creator", "batch_name", "hook")).lower()]
    if sort == "old":
        sel = sorted(sel, key=lambda it: it["t"])
    elif sort == "title":
        sel = sorted(sel, key=lambda it: str(it.get("title") or ""))
    else:
        sel = sorted(sel, key=lambda it: it["t"], reverse=True)
    total = len(sel)
    page = sel[max(0, offset):max(0, offset) + max(0, limit)]
    out = []
    for it in page:
        x = dict(it)
        x["thumb"] = f"/api/studio/library/thumb/{it['id']}.jpg"
        x["media"] = f"/api/studio/library/media/{it['id']}" if it["kind"] == "video" or it["tab"] == "hooks" else None
        out.append(x)
    return {"total": total, "counts": counts, "tabs": tabs, "offset": offset, "items": out}
