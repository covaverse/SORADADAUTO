# Per-clip results: Facebook reel numbers (Business Suite "Published" table) and Shopee Affiliate clicks/orders,
# matched to rows of the posts table and kept in catalog.db → post_stats. Shown on /clips.
import datetime as dt, json, os, re, sqlite3, time

HERE = os.path.dirname(os.path.abspath(__file__))
DB = os.path.join(HERE, "catalog.db")
DEBUG = os.path.join(HERE, "jobs", "fbtest")
DATE = re.compile(r"^\d{1,2} [A-Z][a-z]+( \d{4})? \d{1,2}:\d{2}$")   # "30 November 12:00"
NUM = re.compile(r"^([-‑‒–—]{2}|[\d.,]+[KM]?)$")  # FB shows "no value" as ‑‑ (U+2011)


def db():
    c = sqlite3.connect(DB, timeout=30)  # the API thread, the queue worker and the page can write at once
    c.row_factory = sqlite3.Row
    c.execute("""CREATE TABLE IF NOT EXISTS post_stats (post_id INTEGER PRIMARY KEY, views INTEGER, viewers INTEGER,
                 follows INTEGER, interactions INTEGER, clicks INTEGER, orders INTEGER, commission REAL,
                 fb_updated REAL, shopee_updated REAL)""")
    have = {r[1] for r in c.execute("PRAGMA table_info(post_stats)")}
    for col, typ in (("comments", "INTEGER"), ("shares", "INTEGER"), ("published", "TEXT"),
                     ("fb_id", "TEXT"), ("fb_link", "TEXT"), ("source", "TEXT"),
                     ("avg_watch", "REAL"), ("hold", "INTEGER")):
        if col not in have:
            c.execute(f"ALTER TABLE post_stats ADD COLUMN {col} {typ}")
    # one row per post per stats read: lets the views page show growth (views gained in the last 24 h, per day)
    c.execute("""CREATE TABLE IF NOT EXISTS post_stats_hist (post_id INTEGER, ts REAL, views INTEGER, viewers INTEGER,
                 interactions INTEGER, PRIMARY KEY (post_id, ts))""")
    return c


MONTHS = {m: i for i, m in enumerate(["January", "February", "March", "April", "May", "June", "July", "August",
                                       "September", "October", "November", "December"], 1)}


def fb_date(s, now=None):
    """'3 December 21:30' / '3 December 2025 21:30' → '2026-12-03 21:30' (no year = the latest such date
    not more than a month ahead of today)."""
    now = now or dt.datetime.now()
    parts = (s or "").split()
    try:
        day, mon, hm = int(parts[0]), MONTHS[parts[1]], parts[-1]
        year = int(parts[2]) if len(parts) == 4 else now.year
        if len(parts) == 3 and (mon - now.month) > 1:
            year -= 1
        return f"{year:04d}-{mon:02d}-{day:02d} {hm}"
    except (IndexError, KeyError, ValueError):
        return ""


def num(s):
    s = (s or "").replace(",", "").strip()
    if not s or not re.search(r"\d", s):
        return None
    mult = 1000 if s.endswith("K") else 1_000_000 if s.endswith("M") else 1
    try:
        return int(round(float(s.rstrip("KM")) * mult))
    except ValueError:
        return None


def _norm(t):
    return re.sub(r"\s+", "", (t or "").replace("…", "").replace("...", ""))


def parse_fb_row(cells):
    """['0:28', 'caption', 'Reel', 'page', 'Boost', 'Open Drop-down', '', '30 November 19:00',
        reach, views, viewers, follows, interactions, likes, comments, shares, saves, link clicks, …]"""
    di = next((i for i, c in enumerate(cells) if DATE.match(c)), None)
    if di is None:
        return None
    nums = [c for c in cells[di + 1:] if NUM.match(c)]
    if len(nums) < 5:
        return None
    caption = max(cells[:di], key=len)
    v = [num(x) for x in nums] + [None] * 10
    return {"caption": caption, "date": cells[di], "views": v[1], "viewers": v[2], "follows": v[3],
            "interactions": v[4], "comments": v[6], "shares": v[7]}


def save_fb(page_id, rows):
    os.makedirs(DEBUG, exist_ok=True)
    json.dump(rows, open(os.path.join(DEBUG, f"stats_raw_{page_id}.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    parsed = []
    for cells in rows:
        r = parse_fb_row(cells)
        if r:
            parsed.append({**r, "date": fb_date(r["date"])})
    return _store(page_id, parsed, "browser")


def save_api(page_id, reels):
    """Rows from fbapi.read_page (reel id, caption, local date, url, numbers)."""
    return _store(page_id, reels, "api")


def _store(page_id, found, source):
    """Match each reel Facebook reports to one of our posts and keep its numbers (+ a history row).
    A reel already matched before is found again by its id; otherwise by caption start, and when the same
    caption went out more than once, the post whose time is closest to Facebook's date."""
    c = db()
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    # posted at once, or scheduled and its time has come (Facebook publishes those itself; the row stays
    # "ตั้งเวลาแล้ว" here, which is why most reels used to get no numbers)
    posts = [dict(r) for r in c.execute(
        "SELECT p.id, p.caption, p.when_at, p.posted_at, p.fb_url, s.fb_id FROM posts p "
        "LEFT JOIN post_stats s ON s.post_id = p.id WHERE COALESCE(p.page_id,1)=? AND (p.status IN (?,?) "
        "OR (p.status=? AND COALESCE(p.when_at,'')<=?))", (page_id, "โพสต์แล้ว", "เช็กในเพจ", "ตั้งเวลาแล้ว", now))]
    for p in posts:
        p["at"] = p["when_at"] or (dt.datetime.fromtimestamp(p["posted_at"]).strftime("%Y-%m-%d %H:%M")
                                   if p["posted_at"] else "")
    matched, taken, ts = 0, set(), time.time()
    for r in found:
        rid = r.get("id")
        p = next((p for p in posts if rid and p["id"] not in taken
                  and (p["fb_id"] == rid or rid in (p["fb_url"] or ""))), None)
        if not p:
            head = _norm(r["caption"])[:25]
            if len(head) < 8:
                continue
            hit = [p for p in posts if p["id"] not in taken and _norm(p["caption"]).startswith(head)]
            if not hit:
                continue
            def gap(p):
                try:
                    return abs((dt.datetime.strptime(p["at"], "%Y-%m-%d %H:%M")
                                - dt.datetime.strptime(r["date"], "%Y-%m-%d %H:%M")).total_seconds())
                except ValueError:
                    return 9e9
            p = min(hit, key=gap)
        taken.add(p["id"])
        c.execute("""INSERT INTO post_stats (post_id, views, viewers, follows, interactions, comments, shares,
                     published, fb_id, fb_link, source, avg_watch, hold, fb_updated) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                     ON CONFLICT(post_id) DO UPDATE SET
                     views=excluded.views, viewers=COALESCE(excluded.viewers, viewers), follows=excluded.follows,
                     interactions=excluded.interactions, comments=excluded.comments, shares=excluded.shares,
                     published=excluded.published, fb_id=COALESCE(excluded.fb_id, fb_id),
                     fb_link=COALESCE(excluded.fb_link, fb_link), source=excluded.source,
                     avg_watch=COALESCE(excluded.avg_watch, avg_watch), hold=COALESCE(excluded.hold, hold),
                     fb_updated=excluded.fb_updated""",
                  (p["id"], r["views"], r["viewers"], r.get("follows"), r["interactions"], r.get("comments"),
                   # the API's date is when the reel was uploaded; for a scheduled one, our time is when it went live
                   r.get("shares"), (p["at"] or r["date"]) if source == "api" else r["date"], rid, r.get("url") or None, source, r.get("avg_watch"), r.get("hold"), ts))
        c.execute("INSERT OR REPLACE INTO post_stats_hist (post_id, ts, views, viewers, interactions) VALUES (?,?,?,?,?)",
                  (p["id"], ts, r["views"], r["viewers"], r["interactions"]))
        matched += 1
    c.commit()
    return {"rows": len(found), "matched": matched}


def _ago(hist, hours):
    """Views at least `hours` old in one post's history (oldest first), else None."""
    cut = time.time() - hours * 3600
    old = [h for h in hist if h["ts"] <= cut]
    return old[-1]["views"] if old else None


def dashboard():
    """Everything the views page shows: per reel numbers + growth, per page totals, views gained per day."""
    import auto, library, posts as P
    c = db()
    names = {p["id"]: p.get("fb_name") or p.get("name") or "" for p in library.pages()}
    hist = {}
    for h in c.execute("SELECT * FROM post_stats_hist ORDER BY ts"):
        hist.setdefault(h["post_id"], []).append(dict(h))
    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    rows = c.execute("""SELECT p.*, s.views, s.viewers, s.interactions, s.comments, s.shares, s.orders, s.published,
                        s.fb_updated, s.fb_link, s.source, s.avg_watch, s.hold FROM posts p LEFT JOIN post_stats s ON s.post_id = p.id
                        WHERE s.views IS NOT NULL OR p.status IN (?,?) OR (p.status=? AND COALESCE(p.when_at,'')<=?)
                        ORDER BY COALESCE(s.published, p.when_at) DESC""",
                     ("โพสต์แล้ว", "เช็กในเพจ", "ตั้งเวลาแล้ว", now)).fetchall()
    batches, reels = {}, []
    for r in rows:
        r = dict(r)
        if r["batch"] not in batches:
            try:
                batches[r["batch"]] = auto.load(r["batch"])["items"]
            except Exception:
                batches[r["batch"]] = []
        items = batches[r["batch"]]
        it = items[r["idx"]] if r["idx"] is not None and r["idx"] < len(items) else {}
        h = hist.get(r["id"], [])
        d24 = _ago(h, 24)
        reels.append({
            "id": r["id"], "page_id": r["page_id"] or 1, "page": names.get(r["page_id"] or 1) or r["page"] or "",
            "name": P.short_name(it) if it else (r["title"] or "")[:40], "title": r["title"] or "",
            "cover": f"/batchfiles/{r['batch']}/{r['cover']}" if r["cover"] else "",
            "video": f"/batchfiles/{r['batch']}/{r['video']}" if r["video"] else "",
            "fb_url": r["fb_url"] or r["fb_link"] or "", "source": r["source"] or "", "published": r["published"] or r["when_at"] or "",
            "views": r["views"], "viewers": r["viewers"], "interactions": r["interactions"],
            "comments": r["comments"], "shares": r["shares"], "orders": r["orders"] or 0,
            "avg_watch": r["avg_watch"], "hold": r["hold"],
            "gain24": (r["views"] - d24) if r["views"] is not None and d24 is not None else None,
            "spark": [x["views"] or 0 for x in h][-12:],
        })
    # views gained per day, all reels: difference between the last read of each day and the day before
    # (a reel's first read counts from 0 only if it went live that day; older views are not "gained that day")
    pub = {x["id"]: (x["published"] or "")[:10] for x in reels}
    daily = {}
    for pid, h in hist.items():
        last_of_day = {}
        for x in h:
            last_of_day[dt.datetime.fromtimestamp(x["ts"]).strftime("%Y-%m-%d")] = x["views"] or 0
        prev = None
        for day in sorted(last_of_day):
            if prev is None and pub.get(pid) == day:
                prev = 0
            if prev is not None:
                daily[day] = daily.get(day, 0) + max(0, last_of_day[day] - prev)
            prev = last_of_day[day]
    pages = {}
    for x in reels:
        g = pages.setdefault(x["page_id"], {"page_id": x["page_id"], "page": x["page"], "reels": 0, "counted": 0,
                                            "views": 0, "gain24": 0, "interactions": 0})
        g["reels"] += 1
        if x["views"] is not None:
            g["counted"] += 1
            g["views"] += x["views"]
            g["interactions"] += x["interactions"] or 0
        g["gain24"] += x["gain24"] or 0
    upd = c.execute("SELECT MAX(fb_updated) FROM post_stats").fetchone()[0]
    return {"reels": reels, "pages": sorted(pages.values(), key=lambda g: g["page_id"]),
            "daily": [{"day": d, "views": daily[d]} for d in sorted(daily)][-21:],
            "updated": upd, "shopee": summary()}


def for_post(post_id):
    c = db()
    r = c.execute("SELECT * FROM post_stats WHERE post_id=?", (post_id,)).fetchone()
    return dict(r) if r else None


def _baht(t):
    m = re.search(r"฿([\d,]+\.\d+)", t or "")
    return float(m.group(1).replace(",", "")) if m else 0.0


def _item(cell):
    lines = [x.strip() for x in (cell or "").split("\n") if x.strip()]
    iid = next((re.sub(r"\D", "", x) for x in lines if x.startswith("รหัสรายการสินค้า")), "")
    qty = next((int(x[1:]) for x in lines if re.fullmatch(r"x\d+", x)), 1)
    return {"name": lines[0] if lines else "", "item_id": iid, "qty": qty}


HEAD = re.compile(r"รหัสการสั่งซื้อ: (\S+)\s+สถานะการสั่งซื้อ:\s*(\S+)[\s\S]*?เวลาที่สั่งซื้อ: ([\d\- :]+?)\s*\n"
                  r"[\s\S]*?เวลาคลิก: ([\d\- :]+?)\s*\n")


def parse_orders(pages):
    """Order table rows (7 cells = new order, 4 cells = another item of the same order) + the order header
    blocks from the page text (code, status, ordered, clicked), paired in page order."""
    orders = []
    for pg in pages:
        heads = HEAD.findall(pg["text"].replace("\xa0", " ") + "\n")  # the page puts a no-break space after ":"
        k = 0
        for r in pg["rows"]:
            if len(r) == 7 and r[1] != "ข้อมูลร้านค้า":
                code, status, ordered, clicked = heads[k] if k < len(heads) else ("", "", "", "")
                k += 1
                orders.append({"code": code, "status": status, "ordered": ordered, "clicked": clicked,
                               "value": _baht(r[4]), "commission": _baht(r[6]), "items": [_item(r[2])]})
            elif len(r) == 4 and orders:
                orders[-1]["items"].append(_item(r[0]))
    return orders


def save_shopee(order_pages, click_pages, log=print):
    os.makedirs(DEBUG, exist_ok=True)
    json.dump({"orders": order_pages, "clicks": click_pages},
              open(os.path.join(DEBUG, "shopee_raw.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    blocked = [p for p in (order_pages or []) + (click_pages or []) if "ยืนยันตัวตน" in (p.get("text") or "")[:400]]
    if blocked or not order_pages:
        log("Shopee: ติด CAPTCHA/หน้ายืนยันตัวตน — เก็บผลเดิมไว้ ไม่บันทึกทับ")
        return {"blocked": True}
    orders = parse_orders(order_pages)
    total_clicks = 0
    m = re.search(r"ยอดรวม\s*(\d+)", click_pages[0]["text"]) if click_pages else None
    if m:
        total_clicks = int(m.group(1))
    days = {}
    for pg in click_pages:
        for d in re.findall(r"\t(\d{2}-\d{2}-\d{4}) \d{2}:\d{2}:\d{2}\t", pg["text"]):
            days[d] = days.get(d, 0) + 1
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS aff_summary (k TEXT PRIMARY KEY, v TEXT)")
    summ = {"clicks": total_clicks, "clicks_recent_days": days, "orders": len(orders),
            "pending": round(sum(o["commission"] for o in orders if o["status"] != "ดำเนินการสำเร็จ"), 2),
            "paid": round(sum(o["commission"] for o in orders if o["status"] == "ดำเนินการสำเร็จ"), 2),
            "list": orders, "updated": time.time()}
    c.execute("INSERT OR REPLACE INTO aff_summary (k, v) VALUES ('latest', ?)", (json.dumps(summ, ensure_ascii=False),))
    # an order for the exact product a clip sells → count it on every post of that product
    c.execute("UPDATE post_stats SET orders=NULL, commission=NULL")
    hits = 0
    for o in orders:
        for it in o["items"]:
            if not it["item_id"]:
                continue
            for p in c.execute("SELECT id FROM posts WHERE catalog LIKE ?", ("%\\_" + it["item_id"],)).fetchall():
                c.execute("INSERT INTO post_stats (post_id, orders, commission, shopee_updated) VALUES (?,?,?,?) "
                          "ON CONFLICT(post_id) DO UPDATE SET orders=COALESCE(orders,0)+excluded.orders, "
                          "commission=COALESCE(commission,0)+excluded.commission, shopee_updated=excluded.shopee_updated",
                          (p["id"], it["qty"], o["commission"], time.time()))
                hits += 1
    c.commit()
    log(f"Shopee: คลิก {total_clicks} · คำสั่งซื้อ {len(orders)} · ค่าคอมรอ ฿{summ['pending']:.2f} · ตรงคลิป {hits}")
    return {k: summ[k] for k in ("clicks", "orders", "pending", "paid")} | {"matched": hits}


def summary():
    c = db()
    c.execute("CREATE TABLE IF NOT EXISTS aff_summary (k TEXT PRIMARY KEY, v TEXT)")
    r = c.execute("SELECT v FROM aff_summary WHERE k='latest'").fetchone()
    return json.loads(r["v"]) if r else None
