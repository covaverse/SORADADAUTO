# Product catalog: stage 1 of bulk work. Import many Shopee links / the Affiliate CSV, harvest each product's
# data + media once (slowly, so Shopee's bot check stays calm), then pick which products get clips.
# Clip making (auto.py) reads the stored data and never reopens the Shopee page.
# Storage: catalog.db (SQLite, one file) + catalog/<shop>_<item>/ (raw page JSON, info.json, images, shop video).
import csv, io, json, os, random, re, sqlite3, threading, time

import auto, shopee

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "catalog.db")
MEDIA = os.path.join(HERE, "catalog")
STOP = threading.Event()
STATE = {"running": False, "log": [], "paused": None}

S_NEW, S_OK, S_FAIL, S_BAD, S_SKIP, S_CLIP = "ใหม่", "ดึงแล้ว", "ดึงไม่ได้", "ลิงก์เสีย", "ข้าม", "ทำคลิปแล้ว"
S_POST = "โพสต์แล้ว"  # posted/scheduled as a Reel (posts.py)

COLS = {  # name: SQL type
    "id": "TEXT PRIMARY KEY", "shop": "TEXT", "item": "TEXT", "url": "TEXT", "src_url": "TEXT",
    "affiliate": "TEXT", "title": "TEXT", "shop_name": "TEXT", "description": "TEXT",
    "rating": "REAL", "reviews": "INTEGER", "sold": "INTEGER", "sold_text": "TEXT",
    "price_text": "TEXT",  # from the CSV, for the user's own picking only; never passed to a script
    "commission": "TEXT", "commission_num": "REAL", "commission_rate": "TEXT",
    "images": "TEXT", "videos": "TEXT", "n_images": "INTEGER", "has_video": "INTEGER",
    "status": "TEXT", "error": "TEXT", "picked": "INTEGER DEFAULT 0",
    "added_at": "REAL", "fetched_at": "REAL", "batch": "TEXT", "job": "TEXT", "video": "TEXT",
    "category": "TEXT",  # Shopee's own category path from the product page, e.g. "เครื่องใช้ในบ้าน > ห้องครัวและห้องอาหาร > ..."
}


def db():
    c = sqlite3.connect(DB, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE IF NOT EXISTS products (" + ", ".join(f"{k} {v}" for k, v in COLS.items()) + ")")
    have = {r[1] for r in c.execute("PRAGMA table_info(products)")}
    for k, v in COLS.items():  # columns added in later versions
        if k not in have:
            c.execute(f"ALTER TABLE products ADD COLUMN {k} {v.replace(' PRIMARY KEY', '')}")
    return c


def folder(pid):
    if not re.fullmatch(r"\d+_\d+", pid or ""):
        raise ValueError("bad id")
    return os.path.join(MEDIA, pid)


# ---------- numbers from the Affiliate CSV ("8พัน+", "1.2พัน", "฿203.83") ----------
_UNIT = {"พัน": 1e3, "หมื่น": 1e4, "แสน": 1e5, "ล้าน": 1e6, "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6}


def thai_count(s):
    m = re.search(r"([\d.,]+)\s*(พัน|หมื่น|แสน|ล้าน|[kKmM])?", s or "")
    if not m:
        return None
    try:
        return int(float(m.group(1).replace(",", "")) * _UNIT.get(m.group(2) or "", 1))
    except ValueError:
        return None


def money(s):
    m = re.search(r"[\d,]+(?:\.\d+)?", s or "")
    return float(m.group(0).replace(",", "")) if m else None


# ---------- stage 1a: import (no browser) ----------
def import_links(text="", csv_bytes=None):
    """Add products from pasted links / the Affiliate CSV. Known products only get their CSV columns refreshed."""
    rows = []
    if csv_bytes:
        r = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8-sig", "replace"))))
        head = [h.strip() for h in r[0]] if r else []
        col = lambda *n: next((head.index(x) for x in n if x in head), None)
        c = {k: col(*v) for k, v in {
            "url": ("ลิงก์สินค้า", "Product Link"), "aff": ("ลิงก์ข้อเสนอ", "Offer Link"),
            "title": ("ชื่อสินค้า", "Product Name"), "com": ("คอมมิชชัน", "Commission"),
            "rate": ("อัตราค่าคอมมิชชัน", "Commission Rate"), "sold": ("ขาย", "Sold"),
            "shop": ("ชื่อร้านค้า", "Shop Name"), "price": ("ราคา", "Price")}.items()}
        for line in r[1:]:
            g = lambda k: line[c[k]].strip() if c[k] is not None and c[k] < len(line) else ""
            if c["url"] is not None:
                rows.append({"src_url": g("url"), "affiliate": g("aff") or None, "title": g("title"),
                             "commission": g("com"), "commission_rate": g("rate"), "sold_text": g("sold"),
                             "shop_name": g("shop"), "price_text": g("price")})
            else:
                rows += [{"src_url": cell} for cell in line if "shopee" in cell]
    for line in (text or "").splitlines():
        m = re.search(r"https?://\S*shopee\S*", line)
        if m:
            rows.append({"src_url": m.group(0).rstrip(",;")})
    added = updated = bad = 0
    con = db()
    now = time.time()
    for r in rows:
        try:
            shop, item = shopee.resolve(r["src_url"])
        except Exception:
            bad += 1
            continue
        pid = f"{shop}_{item}"
        r = {k: v for k, v in r.items() if v not in (None, "")}
        if "commission" in r:
            r["commission_num"] = money(r["commission"])
        if con.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            keep = {k: v for k, v in r.items() if k != "src_url"}
            if keep:
                con.execute(f"UPDATE products SET {', '.join(k + '=?' for k in keep)} WHERE id=?", (*keep.values(), pid))
            updated += 1
        else:
            r.update(id=pid, shop=shop, item=item, url=shopee.clean_url(shop, item), status=S_NEW, added_at=now)
            con.execute(f"INSERT INTO products ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", tuple(r.values()))
            added += 1
    con.commit()
    con.close()
    return {"added": added, "updated": updated, "bad": bad}


# ---------- stage 1b: harvest (Shopee page, one product at a time) ----------
def category_of(raw):
    """Shopee's category path ("Top > Sub > Leaf") from the product page JSON, or "" when it has none."""
    item = (raw or {}).get("item") or {}
    cats = item.get("fe_categories") or item.get("categories") or []
    return " > ".join(c.get("display_name", "") for c in cats if isinstance(c, dict) and c.get("display_name"))


def harvest_one(con, row, log, make_affiliate=True):
    pid = row["id"]
    d = folder(pid)
    os.makedirs(d, exist_ok=True)
    info = shopee.product(row["shop"], row["item"], raw=True)
    raw = info.pop("raw", None)
    json.dump(raw, open(os.path.join(d, "raw.json"), "w", encoding="utf-8"), ensure_ascii=False)
    con.execute("UPDATE products SET category=? WHERE id=?", (category_of(raw), pid))
    json.dump(info, open(os.path.join(d, "info.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    n_img = 0
    for k, u in enumerate(info["images"][:4]):
        try:
            shopee.download(u, os.path.join(d, "product.jpg" if k == 0 else f"img_{k}.jpg"))
            n_img += 1
        except Exception as e:
            log(f"  โหลดรูป {k + 1} ไม่ได้: {e}")
    has_video = 0
    if info["videos"]:
        try:
            shopee.download(info["videos"][0], os.path.join(d, "shop_video.mp4"))
            has_video = 1
        except Exception as e:
            log(f"  โหลดวิดีโอร้านไม่ได้: {e}")
    aff = row["affiliate"]
    if not aff and make_affiliate:
        log("  แปลงลิงก์ Affiliate")
        try:
            aff = shopee.affiliate_link(info["url"])
        except Exception as e:
            log(f"  แปลงลิงก์ไม่ได้ (ทำทีหลังได้): {e}")
    sold = info.get("sold") or thai_count(row["sold_text"])
    con.execute("""UPDATE products SET title=?, description=?, rating=?, reviews=?, sold=?, images=?, videos=?,
                   n_images=?, has_video=?, affiliate=?, status=?, error='', fetched_at=? WHERE id=?""",
                (info["title"], info["description"], info.get("rating"), info.get("reviews"), sold,
                 json.dumps(info["images"]), json.dumps(info["videos"]), n_img, has_video, aff, S_OK, time.time(), pid))
    con.commit()


STALL_REST = 20 * 60  # seconds; doubled/tripled on repeat stalls


def harvest(ids=None, retry=False, make_affiliate=True, log=None):
    """Fetch every product still 'ใหม่' (plus 'ดึงไม่ได้' when retry, or exactly ids). Pauses on CAPTCHA/login."""
    STOP.clear()
    STATE.update(running=True, paused=None, log=[])

    def say(m):
        STATE["log"] = (STATE["log"] + [m])[-30:]
        if log:
            log(m)
    con = db()
    try:
        if ids:
            rows = [r for r in con.execute(f"SELECT * FROM products WHERE id IN ({','.join('?' * len(ids))})", ids)]
        else:
            want = (S_NEW, S_FAIL) if retry else (S_NEW,)
            rows = list(con.execute(f"SELECT * FROM products WHERE status IN ({','.join('?' * len(want))}) ORDER BY added_at",
                                    want))
        done = 0
        stalls = 0
        n = -1
        queue = list(rows)
        while queue:
            row = queue.pop(0)
            n += 1
            if STOP.is_set():
                say("หยุดแล้ว")
                break
            say(f"[{n + 1}/{len(rows)}] {(row['title'] or row['url'])[:60]}")
            try:
                harvest_one(con, row, say, make_affiliate)
                done += 1
                stalls = 0
            except Exception as e:
                msg = str(e)
                if "Timeout" in msg and "Page.goto" in msg:
                    # Shopee's soft limit (5 Dec 2026): after ~10 product pages every page load hangs without
                    # even a response, and every product after it would be marked failed. Keep the product,
                    # rest the session, then try it again; give up after 3 rests in a row.
                    stalls += 1
                    if stalls > 3:
                        STATE["paused"] = "Shopee หน่วงหน้าเว็บนานเกินไป — ลองใหม่ทีหลัง"
                        say(STATE["paused"])
                        break
                    rest = STALL_REST * stalls
                    say(f"  Shopee หน่วงหน้า (หน้าโหลดไม่ขึ้น) — พัก {rest // 60} นาทีแล้วลองตัวนี้ใหม่")
                    queue.insert(0, row)
                    n -= 1
                    for _ in range(rest):
                        if STOP.is_set():
                            break
                        time.sleep(1)
                    continue
                con.execute("UPDATE products SET status=?, error=? WHERE id=?", (S_FAIL, msg[:400], row["id"]))
                con.commit()
                say(f"  ไม่สำเร็จ: {msg[:160]}")
                if "ยืนยันว่าไม่ใช่บอต" in msg or "ล็อกอิน" in msg:
                    # Shopee wants a human: wait for the user instead of failing every remaining product.
                    con.execute("UPDATE products SET status=? WHERE id=?", (S_NEW, row["id"]))
                    con.commit()
                    STATE["paused"] = msg
                    break
            if queue and not STOP.is_set():
                # Slow and uneven like a person browsing: 20-45 s still got the CAPTCHA within 2 products (5 Dec
                # 2026), so 45-90 s each plus a longer break every 10 products.
                wait = random.randint(45, 90)
                if (n + 1) % 8 == 0:
                    wait += random.randint(600, 900)
                say(f"  พัก {wait} วินาที" if wait < 120 else f"  พักยาว {wait // 60} นาที (ทุก 8 ตัว)")
                for _ in range(wait):
                    if STOP.is_set():
                        break
                    time.sleep(1)
        return {"done": done, "total": len(rows), "paused": STATE["paused"]}
    finally:
        con.close()
        STATE["running"] = False


# ---------- stage 1c: browse and pick ----------
SORTS = {"commission": "commission_num DESC", "sold": "sold DESC", "rating": "rating DESC",
         "added": "added_at DESC", "title": "title"}


def listing(status="", q="", sort="commission", limit=500):
    con = db()
    where, args = [], []
    if status == "picked":
        where.append("picked=1 AND status NOT IN (?,?)"); args += [S_CLIP, S_POST]
    elif status:
        where.append("status=?"); args.append(status)
    if q:
        where.append("(title LIKE ? OR shop_name LIKE ?)"); args += [f"%{q}%"] * 2
    sql = "SELECT * FROM products" + (" WHERE " + " AND ".join(where) if where else "")
    sql += f" ORDER BY {SORTS.get(sort, SORTS['commission'])} NULLS LAST, added_at LIMIT {int(limit)}"
    rows = [dict(r) for r in con.execute(sql, args)]
    counts = dict(con.execute("SELECT status, COUNT(*) FROM products GROUP BY status").fetchall())
    counts["picked"] = con.execute("SELECT COUNT(*) FROM products WHERE picked=1 AND status NOT IN (?,?)", (S_CLIP, S_POST)).fetchone()[0]
    con.close()
    for r in rows:
        r.pop("description", None)
        r.pop("images", None)
        r.pop("videos", None)
    return {"rows": rows, "counts": counts}


def set_field(ids, **kv):
    con = db()
    con.execute(f"UPDATE products SET {', '.join(k + '=?' for k in kv)} WHERE id IN ({','.join('?' * len(ids))})",
                (*kv.values(), *ids))
    con.commit()
    con.close()


def autopick(min_rating=0, min_sold=0, min_commission=0, top=0):
    """Tick fetched products that pass the thresholds, best commission first."""
    con = db()
    rows = con.execute("""SELECT id FROM products WHERE status=? AND IFNULL(rating,0)>=? AND IFNULL(sold,0)>=?
                          AND IFNULL(commission_num,0)>=? ORDER BY commission_num DESC NULLS LAST""",
                       (S_OK, min_rating, min_sold, min_commission)).fetchall()
    ids = [r[0] for r in rows][: top or None]
    con.close()
    if ids:
        set_field(ids, picked=1)
    return {"picked": len(ids)}


def export_csv():
    con = db()
    out = io.StringIO()
    w = csv.writer(out)
    cols = ["id", "status", "picked", "title", "shop_name", "rating", "reviews", "sold", "sold_text", "commission",
            "commission_rate", "affiliate", "url", "n_images", "has_video", "batch", "video", "error"]
    w.writerow(cols)
    for r in con.execute(f"SELECT {', '.join(cols)} FROM products ORDER BY added_at"):
        w.writerow(list(r))
    con.close()
    return "﻿" + out.getvalue()


# ---------- stage 2 hand-off: picked products -> a normal batch that uses the stored data ----------
def to_batch(ids, settings, name=""):
    con = db()
    if not ids:
        ids = [r[0] for r in con.execute("SELECT id FROM products WHERE picked=1 AND status=? ORDER BY commission_num DESC NULLS LAST",
                                         (S_OK,))]
    rows = [dict(r) for r in con.execute(f"SELECT * FROM products WHERE id IN ({','.join('?' * len(ids))})", ids)] if ids else []
    con.close()
    rows = [r for r in rows if r["status"] in (S_OK, S_CLIP, S_POST)]
    if not rows:
        raise ValueError("ยังไม่มีสินค้าที่ดึงข้อมูลแล้วและติ๊กเลือกไว้")
    items = [{"url": r["url"], "affiliate": r["affiliate"], "title": r["title"], "commission": r["commission"] or "",
              "sold": r["sold_text"] or "", "catalog": r["id"], "status": "รอคิว"} for r in rows]
    b = auto.create(items, settings, name or f"จากคลัง {time.strftime('%d/%m %H:%M')}")
    set_field([r["id"] for r in rows], batch=b["id"])
    return b


def stored_info(pid):
    """info.json saved at harvest time (same shape as shopee.product())."""
    return json.load(open(os.path.join(folder(pid), "info.json"), encoding="utf-8"))


def clip_done(pid, job, video):
    set_field([pid], status=S_CLIP, job=job, video=video, picked=0)
