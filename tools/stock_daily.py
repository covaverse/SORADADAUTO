# Collect best-selling Shopee Affiliate products into the stock, a few per day (product data, images, affiliate link).
#   python -X utf8 tools/stock_daily.py [per_day=10] [target=100]
# Reads the Affiliate "สินค้าขายดี" list through the running server, picks products that sell and pay, harvests them
# slowly and stops at the first bot check. Writes catalog/stock.csv (opens in Excel; images in catalog/<id>/).
import csv, json, os, re, sqlite3, sys, time, urllib.request

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import catalog

API = "http://127.0.0.1:5177"
STATE = os.path.join(HERE, "catalog", "stock_state.json")
OUT = os.path.join(HERE, "catalog", "stock.csv")
MIN_SOLD, MIN_RATE, MIN_RATING, MAX_PAGES = 1000, 8, 4.5, 8
# health claims, adult goods and look-alike brands are risky to advertise: leave them to the user
SKIP = re.compile(r"อาหารเสริม|วิตามิน|ลดน้ำหนัก|ลดความอ้วน|ยาสี|สมุนไพร|บุหรี่|พอต|ไฟแช็ก|ไฟแช็ค|แอลกอฮอล์|เหล้า|เบียร์|"
                  r"ถุงยาง|เซ็กซ์|ชุดชั้นใน|กางเกงใน|มีดพก|ปืน|งานก๊อป|เกรด ?[Aa]|[Mm]irror|เหมือนแท้|คอลลาเจน|ขาวขึ้น|สิว|[Aa]cne|ACNE")


def call(path, body=None):
    req = urllib.request.Request(API + path, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(req, timeout=90).read())


class BotCheck(Exception):
    """Shopee wants a human (puzzle or login): stop for the day, the owner solves it."""


def wait(task, limit=7200):
    end = time.time() + limit
    while time.time() < end:
        s = call(f"/api/task/{task}")
        if s["status"] not in ("queued", "running"):
            return s
        time.sleep(5)
    raise TimeoutError("งานในโปรแกรมไม่จบภายในเวลา")


def look(url, clicks=()):
    s = wait(call("/api/task", {"kind": "fblook", "job": "fbtest", "url": url, "clicks": list(clicks), "wait": 7})["task"])
    if s["status"] != "done":
        raise RuntimeError(s.get("error") or s["status"])
    if re.search(r"/verify/|/buyer/login|/login", s["result"].get("url") or ""):
        raise BotCheck("Shopee ขอให้ยืนยันตัวตนหรือล็อกอิน")
    return s["result"]


def query(sql, args=()):
    c = sqlite3.connect(catalog.DB, timeout=30)
    c.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in c.execute(sql, args)]
    finally:
        c.close()


def cards(page):
    clicks = ["css:text=สินค้าขายดี"] + (["key:End", f"css:li[title='{page}'],[class*=agination] :text-is('{page}'),[class*=ager] :text-is('{page}')"]
                                           if page > 1 else []) + ["key:End"]
    out = []
    for c in look("https://affiliate.shopee.co.th/offer/product_offer", clicks).get("cards") or []:
        m = re.search(r"product_offer/(\d+)\S* \| (.*)", c, re.S)
        if not m:
            continue
        text = m.group(2)
        sold = re.search(r"ขายได้\s*([\d.,]+\s*(?:พัน|หมื่น|แสน|ล้าน)?)", text)
        rate = re.search(r"อัตราค่าคอมมิชชัน\s*([\d.]+)%", text)
        price = re.search(r"฿[\d,.]+", text)
        out.append({"item": m.group(1), "text": text, "sold_text": sold.group(1) if sold else "",
                    "sold": (catalog.thai_count(sold.group(1)) if sold else 0) or 0,
                    "rate": float(rate.group(1)) if rate else 0, "price": price.group(0) if price else ""})
    return out


def write_csv(ids):
    rows = query(f"SELECT * FROM products WHERE id IN ({','.join('?' * len(ids))}) AND status NOT IN (?,?) ORDER BY added_at",
                 [*ids, catalog.S_NEW, catalog.S_FAIL]) if ids else []
    with open(OUT, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["ลำดับ", "รหัส", "ชื่อสินค้า", "ราคา", "ขายได้", "ค่าคอม", "คะแนน", "รีวิว", "ลิงก์ Affiliate", "ลิงก์สินค้า",
                    "รูปหลัก", "รูปอื่น", "สถานะ", "ผ่านเกณฑ์คะแนน", "รายละเอียด"])
        for n, r in enumerate(rows, 1):
            d = catalog.folder(r["id"])
            img = [os.path.join(d, x) for x in ("product.jpg", "img_1.jpg", "img_2.jpg", "img_3.jpg")
                   if os.path.exists(os.path.join(d, x))]
            w.writerow([n, r["id"], r["title"], r["price_text"], r["sold_text"], r["commission_rate"], r["rating"], r["reviews"],
                        r["affiliate"], r["url"], img[0] if img else "", " | ".join(img[1:]), r["status"],
                        "ผ่าน" if (r["rating"] or 0) >= MIN_RATING else "ไม่ผ่าน", (r["description"] or "")[:1500]])
    return len(rows)


def main(per_day=10, target=100):
    st = json.load(open(STATE, encoding="utf-8")) if os.path.exists(STATE) else {"ids": []}
    good = lambda: len(query(f"SELECT id FROM products WHERE id IN ({','.join('?' * len(st['ids']))}) AND status NOT IN (?,?)",
                             [*st["ids"], catalog.S_NEW, catalog.S_FAIL])) if st["ids"] else 0
    have, got, blocked = good(), 0, ""
    if have >= target:
        print(f"ครบแล้ว {have}/{target} ชิ้น ไม่ต้องดึงเพิ่ม")
        return
    today = time.strftime("%Y-%m-%d")
    if st.get("day") != today:
        st.update(day=today, today=0)
    want = min(per_day - st["today"], target - have)  # two runs in a day share the daily quota
    if want <= 0:
        print(f"วันนี้ดึงครบ {per_day} ชิ้นแล้ว รวม {have}/{target} รอพรุ่งนี้")
        return
    # products a bot check interrupted last time come first
    new = {r["id"] for r in query("SELECT id FROM products WHERE status=?", (catalog.S_NEW,))}
    todo = [(i, None) for i in st["ids"] if i in new]  # in the order the stock list was planned (Christmas items first)
    known = {r["item"] for r in query("SELECT item FROM products")}
    if len(todo) < want:
        try:
            look("https://affiliate.shopee.co.th/offer/product_offer")  # no clicks: shows a bot check for what it is
        except BotCheck as e:
            print(f"หยุด: {e} — ให้เจ้าของทำเองใน Chrome ของโปรแกรม วันนี้ได้ 0 ชิ้น รวม {have}/{target}")
            return
    for page in range(1, MAX_PAGES + 1):
        if len(todo) >= want:
            break
        try:
            found = cards(page)
        except Exception as e:  # can't turn the page: work with what we have
            print(f"เปิดหน้า {page} ไม่ได้: {str(e)[:150]}", flush=True)
            break
        picks = [c for c in found if c["item"] not in known and c["sold"] >= MIN_SOLD and c["rate"] >= MIN_RATE
                 and not SKIP.search(c["text"])]
        print(f"หน้า {page}: {len(found)} ชิ้น ผ่านเกณฑ์ {len(picks)}", flush=True)
        for c in picks:
            known.add(c["item"])
            todo.append((None, c))
    for pid, c in todo[:want]:
        if c:
            try:
                det = look("https://affiliate.shopee.co.th/offer/product_offer/" + c["item"])
            except BotCheck as e:
                blocked = str(e)
                break
            m = next((x for x in (re.search(r"/product/(\d+)/" + c["item"], y) for y in det.get("cards") or []) if x), None)
            if not m:
                print("หาลิงก์สินค้าไม่เจอ ข้าม", c["item"], flush=True)
                continue
            pid = f"{m.group(1)}_{c['item']}"
            r = call("/api/stock/add", {"links": f"https://shopee.co.th/product/{m.group(1)}/{c['item']}"})
            task = r.get("task")
            if pid not in st["ids"]:
                st["ids"].append(pid)
                json.dump(st, open(STATE, "w", encoding="utf-8"))
        else:
            task = call("/api/catalog/harvest", {"ids": [pid], "retry": True}).get("task")
        s = wait(task) if task else {}
        if c:
            catalog.set_field([pid], price_text=c["price"], sold_text=c["sold_text"], sold=c["sold"],
                              commission_rate=f"{c['rate']:g}%")
        row = query("SELECT status, title, affiliate, error FROM products WHERE id=?", (pid,))
        row = row[0] if row else {"status": "?", "title": "", "affiliate": "", "error": ""}
        print(row["status"], pid, (row["title"] or "")[:50], "" if row["affiliate"] else "(ยังไม่มีลิงก์ Affiliate)", flush=True)
        if row["status"] == catalog.S_OK:
            got += 1
            st["today"] += 1
            json.dump(st, open(STATE, "w", encoding="utf-8"))
        if "ไม่ใช่บอต" in " ".join(s.get("log") or []) or "ล็อกอิน" in (row["error"] or ""):
            blocked = row["error"] or "Shopee ขอให้ยืนยันว่าไม่ใช่บอต"
            break
        time.sleep(45)
    n = write_csv(st["ids"])
    print(f"วันนี้ได้ {got} ชิ้น รวม {n}/{target} ชิ้น → {OUT}")
    if blocked:
        print("หยุดก่อนครบ:", blocked[:120], "— ให้เจ้าของกดยืนยันเองใน Chrome ของโปรแกรม")


if __name__ == "__main__":
    main(*(int(x) for x in sys.argv[1:3]))
