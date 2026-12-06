# Product stock: paste many Shopee links once, the product data is fetched in the background (catalog harvest),
# and clips are made later from whatever is ready, without opening Shopee again. Also the simple home-page flow:
# 1) add to stock  2) make N clips in a style  3) schedule a finished batch after the page's last queued slot.
import datetime as dt, json, os, re, sqlite3

import auto, catalog, posts

HERE = os.path.dirname(os.path.abspath(__file__))
PRESETS = json.load(open(os.path.join(HERE, "tools", "presets.json"), encoding="utf-8"))

# Clip styles shown on the home page: preset (tools/presets.json) + the page it normally goes to.
STYLES = [
    {"key": "hands_male", "label": "มือล้วน · เสียงผู้ชาย", "page_id": 1,
     "desc": "เห็นแค่มือ ผู้ชายพากย์ — เพจพ่อแมวส้มโซระ"},
    {"key": "presenter_me", "label": "หน้าคุณเอง (พรีเซนเตอร์)", "page_id": 6,
     "desc": "คนในคลิปคือคุณ พูดเอง — เพจพ่อริวิวหาค่านม"},
    {"key": "bow", "label": "น้องโบว์", "page_id": 7, "desc": "นางแบบ AI ถือสินค้าผู้หญิง — เพจโบว์ป้ายยา"},
    {"key": "bow_modest", "label": "น้องโบว์ · ชุดชั้นใน (ทาบบนเสื้อ)", "page_id": 7,
     "desc": "ชุดชั้นใน/กางเกงใน ถือทาบบนเสื้อยืด — เพจโบว์ป้ายยา"},
    {"key": "hands", "label": "มือล้วน · เสียงทั่วไป", "page_id": 1, "desc": "เห็นแค่มือ เสียงพากย์มาตรฐาน"},
    # makeover reels (docs/reel-styles-makeover.md): home/garden products, page 5 บ้านสวยด้วยมือเรา
    {"key": "reno_makeover", "label": "แปลงร่างพื้นที่ (ก่อน-หลัง)", "page_id": 5,
     "desc": "คนลงมือแต่งมุมบ้าน/สวน กล้องนิ่ง แบบไทม์แลปส์ 5 ช็อต — เพจบ้านสวยด้วยมือเรา"},
    {"key": "reno_character", "label": "ยายแปลงร่างสวน (ตัวละคร)", "page_id": 5,
     "desc": "เปิดด้วยฉากขำ ตัวละครยายลงมือแต่งพื้นที่ 5 ช็อต — เพจบ้านสวยด้วยมือเรา"},
    {"key": "reno_oneshot", "label": "ช็อตเดียว 10 วิ (จัดวาง/ติดตั้ง)", "page_id": 5,
     "desc": "ช็อตเดียวเห็นสินค้าชิ้นใหญ่ขนาดจริง เสียงผู้หญิงพูดให้ข้อมูล — เพจบ้านสวยด้วยมือเรา"},
    {"key": "reno_timelapse", "label": "ไทม์แลปส์จากห้องว่าง", "page_id": 5,
     "desc": "ไม่มีคน ช็อตเดียวต่อเนื่อง จากที่ว่างจนติดตั้งเสร็จ เปิดไฟตอนค่ำ — เพจบ้านสวยด้วยมือเรา"},
]
STYLE = {s["key"]: s for s in STYLES}
TIMES = ["08:30", "12:00", "15:30", "19:00", "21:30"]  # 5 posts a day per page (2026-12-02; was 12:00, 19:00)
SAME_GAP = dt.timedelta(days=2)  # minimum time between two posts of the same product on one page


def _db():
    return catalog.db()  # creates the products table on a fresh install


def _pid(link):
    m = re.search(r"i\.(\d+)\.(\d+)", link) or re.search(r"product/(\d+)/(\d+)", link)
    if m:
        return f"{m.group(1)}_{m.group(2)}"
    r = _db().execute("SELECT id FROM products WHERE src_url=? OR affiliate=? ORDER BY added_at DESC",
                      (link.strip(), link.strip())).fetchone()
    return r["id"] if r else None


def add(links_text):
    """Import links into the catalog; returns the ids that still need fetching."""
    links = [x.strip() for x in re.split(r"[\s,]+", links_text or "") if "shopee" in x]
    if not links:
        raise ValueError("ไม่พบลิงก์ Shopee")
    r = catalog.import_links("\n".join(links), None)
    ids = [i for i in dict.fromkeys(_pid(x) for x in links) if i]
    c = _db()
    todo = [row["id"] for row in c.execute(
        f"SELECT id, status FROM products WHERE id IN ({','.join('?' * len(ids))})", ids)
        if row["status"] in (catalog.S_NEW, catalog.S_FAIL)] if ids else []
    return {"links": len(links), "added": r.get("added", 0), "known": len(ids) - len(todo), "fetch": todo}


def _row(r):
    img = os.path.join(catalog.folder(r["id"]), "product.jpg")
    return {"id": r["id"], "title": r["title"] or r["src_url"] or r["id"], "rating": r["rating"],
            "sold": r["sold_text"] or "", "commission": r["commission"] or "", "error": r["error"] or "",
            "added": r["added_at"], "img": f"/catalogfiles/{r['id']}/product.jpg" if os.path.exists(img) else ""}


def listing():
    c = _db()
    rows = [dict(r) for r in c.execute(
        "SELECT id, title, src_url, rating, sold_text, commission, error, added_at, status FROM products "
        "WHERE status IN (?,?,?) ORDER BY added_at DESC", (catalog.S_OK, catalog.S_NEW, catalog.S_FAIL))]
    by = lambda s: [_row(r) for r in rows if r["status"] == s]
    return {"ready": by(catalog.S_OK), "fetching": by(catalog.S_NEW), "failed": by(catalog.S_FAIL)}


def make(style, n=0, ids=None, angles=1, angle=None):
    """Batch from stock: the given ids, else the n oldest ready products (first in, first out)."""
    s = STYLE.get(style)
    if not s:
        raise ValueError("ไม่รู้จักแบบคลิปนี้")
    if not ids:
        c = _db()
        ids = [r["id"] for r in c.execute("SELECT id FROM products WHERE status=? ORDER BY added_at ASC LIMIT ?",
                                          (catalog.S_OK, max(1, int(n or 1))))]
    if not ids:
        raise ValueError("ยังไม่มีสินค้าพร้อมในสต็อก — เติมสต็อกก่อน")
    settings = dict(PRESETS[style], page_id=s["page_id"], style=style)
    b = catalog.to_batch(ids, settings, f"{s['label']} · {dt.datetime.now():%d/%m %H:%M}")
    if angle:  # one story type picked on the home page, for any clip style
        b = with_angles(b, [angle])
    elif angles and angles != 1:
        b = with_angles(b, angles)
    return b


def with_angles(b, angles):
    """Turn each product of batch b into one clip per story angle (meta.ANGLES; int = the first N, or a list of
    names). Each copy gets its own script, shots and voice; schedule() keeps copies of a product 2+ days apart."""
    import meta
    names = meta.ANGLES[:int(angles)] if isinstance(angles, int) or str(angles).isdigit() else list(angles)
    names = [a for a in names if a in meta.FAST_PLANS] or ["problem"]
    items = []
    for it in b["items"]:
        for a in names:
            st = {"angle": a, "hook": meta.ANGLE_HOOKS[a]}
            if a in meta.SHOT_BLOCKS:  # makeover-type stories exist only as fast scripts with their own shots
                st["story"] = "fast"
            if a in meta.ANGLE_SECONDS:
                st["seconds"] = meta.ANGLE_SECONDS[a]
            items.append({**it, "st": st, "angle": a})
    b["items"] = items
    auto.save(b)
    return b


def batches(limit=8, days=7):
    """Recent batches with how many finished clips still need a posting slot on their page."""
    out = []
    cut = (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y%m%d")
    for b in [x for x in auto.list_batches() if x["id"][:8] >= cut][:limit]:
        try:
            full = auto.load(b["id"])
        except Exception:
            continue
        st = full.get("settings") or {}
        style = st.get("style") or (b["name"].split(" · ")[0] if b["name"].split(" · ")[0] in STYLE else None)
        page = st.get("page_id") or STYLE.get(style or "", {}).get("page_id")
        items = posts.batch_items(b["id"], page or 1)
        c = posts.db()
        booked = {r[0] for r in c.execute("SELECT idx FROM posts WHERE batch=?", (b["id"],))}  # on any page
        c.close()
        b.update(page_id=page, style=style, style_label=STYLE.get(style or "", {}).get("label", ""),
                 unscheduled=sum(1 for x in items if x["idx"] not in booked),
                 failed=sum(1 for it in full["items"] if it.get("status") == "ไม่สำเร็จ"),
                 working=sum(1 for it in full["items"] if it.get("status") not in ("เสร็จ", "ไม่สำเร็จ", "หยุด")))
        out.append(b)
    return out


def last_slot(page_id):
    c = posts.db()
    r = c.execute("SELECT MAX(when_at) FROM posts WHERE COALESCE(page_id,1)=? AND status IN (?,?)",
                  (page_id, posts.P_SCHED, "รอโพสต์")).fetchone()[0]
    c.close()
    return r


def free_slots(page_id, n, times=None, start=None):
    """The page's next n empty slots from `start` (default now + 40 min): every daily time in `times` not already
    taken by a waiting, scheduled or posted reel. Gaps before the last booked post are filled first."""
    times = sorted(times or TIMES)
    c = posts.db()
    taken = {r[0] for r in c.execute("SELECT when_at FROM posts WHERE COALESCE(page_id,1)=? AND status IN (?,?,?)",
                                     (page_id, posts.P_SCHED, posts.P_WAIT, posts.P_DONE)) if r[0]}
    c.close()
    soon = dt.datetime.now() + dt.timedelta(minutes=40)
    day = max(start or soon, soon).replace(hour=0, minute=0, second=0, microsecond=0)
    slots = []
    while len(slots) < n:
        for tm in times:
            w = dt.datetime.strptime(f"{day:%Y-%m-%d} {tm}", "%Y-%m-%d %H:%M")
            if w > soon and (not start or w >= start) and w.strftime("%Y-%m-%d %H:%M") not in taken and len(slots) < n:
                slots.append(w)
        day += dt.timedelta(days=1)
    return slots


def schedule(bid, page_id, times=None, idxs=None):
    """Queue the batch's finished, not-yet-queued clips into the page's next free slots (TIMES, 5 a day).
    Returns the new post ids (the caller starts the posting task)."""
    todo = [x for x in posts.batch_items(bid, page_id) if not x["post"] and (idxs is None or x["idx"] in idxs)]
    if not todo:
        return []
    # The same product on the same page needs SAME_GAP between posts (several story angles of one product).
    c = posts.db()
    seen = {}
    for cat, w in c.execute("SELECT catalog, when_at FROM posts WHERE COALESCE(page_id,1)=? AND status IN (?,?,?)"
                            " AND COALESCE(catalog,'')<>'' AND COALESCE(when_at,'')<>''",
                            (page_id, posts.P_SCHED, posts.P_WAIT, posts.P_DONE)):
        seen.setdefault(cat, []).append(dt.datetime.strptime(w, "%Y-%m-%d %H:%M"))
    c.close()
    plan, left = [], list(todo)
    for w in free_slots(page_id, len(todo) * 8, times):
        if not left:
            break
        pick = next((x for x in left if all(abs(w - t) >= SAME_GAP for t in seen.get(x.get("catalog"), []))), None)
        if pick is None:
            continue  # every remaining clip is a product shown too recently: leave this slot for other batches
        left.remove(pick)
        seen.setdefault(pick.get("catalog"), []).append(w)
        plan.append((pick["idx"], w))
    ids = []
    for i, w in plan:
        new = posts.queue(bid, [{"idx": i}], w, 60, "00:00", "23:59", page_id=page_id)
        c = posts.db()
        for x in new:
            c.execute("UPDATE posts SET when_at=? WHERE id=?", (w.strftime("%Y-%m-%d %H:%M"), x))
        c.commit()
        c.close()
        ids += new
    return ids


# ---------- stock page (/stock): every product with where it stands, plus the counts ----------
# One stage per product, in the order work flows: waiting to fetch → ready → in a clip batch → clip made →
# scheduled → posted. "skipped" and "can't fetch" sit apart.
STAGES = [("fetch", "รอดึงข้อมูล"), ("ready", "พร้อมทำคลิป"), ("making", "อยู่ในคิวทำคลิป"), ("made", "ทำคลิปแล้ว"),
          ("sched", "ตั้งเวลาโพสต์แล้ว"), ("posted", "โพสต์แล้ว"), ("failed", "ดึงไม่ได้"), ("skip", "ข้าม")]


def overview():
    c = _db()
    pages = {r["id"]: r["fb_name"] or r["name"] for r in c.execute("SELECT id, name, fb_name FROM pages")}
    last = {}  # newest post per product
    for r in c.execute("SELECT catalog, page_id, when_at, status, fb_url, posted_at FROM posts "
                       "WHERE catalog IS NOT NULL ORDER BY id"):
        last[r["catalog"]] = dict(r)
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows = []
    for r in c.execute("SELECT id, title, shop_name, status, rating, sold, sold_text, commission, commission_num, "
                       "commission_rate, price_text, batch, added_at, fetched_at, error, has_video, category FROM products"):
        r = dict(r)
        path = [x for x in (r.pop("category") or "").split(" > ") if x]
        r["cat"] = path[1] if len(path) > 1 else (path[0] if path else "")  # level 2 splits household goods usefully
        r["cat_path"] = " > ".join(path)
        p = last.get(r["id"])
        s = r["status"]
        if s == catalog.S_NEW:
            stage = "fetch"
        elif s in (catalog.S_FAIL, catalog.S_BAD):
            stage = "failed"
        elif s == catalog.S_SKIP:
            stage = "skip"
        elif p and p["status"] in (posts.P_DONE, posts.P_CHECK) or (p and p["status"] == posts.P_SCHED and (p["when_at"] or "") <= now):
            stage = "posted"
        elif p and p["status"] in (posts.P_SCHED, posts.P_WAIT):
            stage = "sched"
        elif s in (catalog.S_CLIP, catalog.S_POST):
            stage = "made"
        elif r["batch"]:
            stage = "making"
        else:
            stage = "ready"
        img = os.path.join(catalog.folder(r["id"]), "product.jpg")
        rows.append({**r, "stage": stage, "img": f"/catalogfiles/{r['id']}/product.jpg" if os.path.exists(img) else "",
                     "page": pages.get((p or {}).get("page_id") or 0, "") if p else "",
                     "when": (p or {}).get("when_at") or "", "post_status": (p or {}).get("status") or "",
                     "fb_url": (p or {}).get("fb_url") or "",
                     "shopee": f"https://shopee.co.th/product/{r['id'].replace('_', '/')}"})
    counts = {k: sum(1 for r in rows if r["stage"] == k) for k, _ in STAGES}
    by_page = {}
    for r in rows:
        if r["page"] and r["stage"] in ("sched", "posted"):
            by_page.setdefault(r["page"], {"sched": 0, "posted": 0})[r["stage"]] += 1
    return {"rows": rows, "counts": counts, "total": len(rows), "stages": STAGES, "by_page": by_page,
            "fetching": {"running": catalog.STATE.get("running"), "paused": catalog.STATE.get("paused"),
                         "log": catalog.STATE.get("log", [])[-3:]}}
