# Write "รายการสินค้าและคลิป.md": every stocked product, the clips made from it (format, status, posting time) and what is
# left to make. Rebuilt from the database and the batches each time, so it can't drift from what really happened.
#   python -X utf8 tools/clip_list.py
# catalog/clip_notes.json {"BATCH:IDX": "why it is on hold"} holds the checker's verdicts.
import datetime as dt, glob, json, os, sqlite3, sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import catalog

OUT = os.path.join(HERE, "รายการสินค้าและคลิป.md")
DESK = "C:/Users/com/Desktop/AI_VIDEO"  # the owner reads the list here; the app folder is out of sight
NOTES = os.path.join(HERE, "catalog", "clip_notes.json")
PLAN = os.path.join(HERE, "catalog", "plan.md")  # hand-written plan, copied in at the top
TH = {"problem": "ปัญหา/ทางแก้", "story": "เรื่องสั้น", "top3": "3 เหตุผล", "news": "ข่าวด่วน", "quiz": "ทายคำถาม",
      "trailer": "ตัวอย่างหนัง", "who": "เหมาะกับใคร", "talking": "สินค้าพูดเอง", "qa": "ถาม-ตอบ", "tour": "พาทัวร์",
      "ideas": "ไอเดียใช้", "makeover": "แปลงร่างพื้นที่", "character": "ตัวละครยาย+แปลงร่าง", "timelapse": "ไทม์แลปส์",
      "oneshot": "ช็อตเดียว"}
MERGED = "20261206-185300"  # batches before the 1.1.1 merge used "character" for the talking-product format (now "talking")


def main():
    notes = json.load(open(NOTES, encoding="utf-8")) if os.path.exists(NOTES) else {}
    c = sqlite3.connect(catalog.DB, timeout=30)
    c.row_factory = sqlite3.Row
    products = [dict(r) for r in c.execute("SELECT * FROM products WHERE title IS NOT NULL AND title<>'' ORDER BY added_at")]
    posts = {(r["batch"], r["idx"]): dict(r) for r in c.execute("SELECT * FROM posts ORDER BY id")}
    clips = {}
    for f in sorted(glob.glob(os.path.join(HERE, "batches", "*", "batch.json"))):
        b = json.load(open(f, encoding="utf-8"))
        for i, it in enumerate(b["items"]):
            post = posts.get((b["id"], i))
            if it.get("status") != "เสร็จ" and not post:
                continue  # never finished: nothing to reuse
            angle = it.get("angle") or (it.get("st") or {}).get("angle") or (b.get("settings") or {}).get("angle") or ""
            if angle == "character" and b["id"] < MERGED:
                angle = "talking"
            key = f"{b['id']}:{i}"
            if post:
                state = f"{post['status']} {post['when_at'] or ''}".strip()
            elif key in notes:
                state = "พักไว้: " + notes[key]
            else:
                state = "เสร็จ รอตรวจ"
            clips.setdefault(it.get("catalog"), []).append((TH.get(angle, angle or "-"), state, key))
    cell = lambda s: str(s or "").replace("|", "/").replace("\n", " ")
    every = [x for v in clips.values() for x in v]
    count = lambda w: sum(x[1].startswith(w) for x in every)
    L = ["# รายการสินค้าและคลิป", "", f"อัปเดต {dt.datetime.now():%d/%m/%Y %H:%M} (สร้างโดย `tools/clip_list.py` ไม่ต้องแก้มือ)", "",
         *([open(PLAN, encoding="utf-8").read().strip(), ""] if os.path.exists(PLAN) else []),
         "## สินค้าและคลิป", "",
         f"- สินค้าในรายการ {len(products)} ชิ้น · ดึงข้อมูลแล้ว {sum(p['status'] not in (catalog.S_NEW, catalog.S_SKIP, catalog.S_FAIL) for p in products)}"
         f" · รอดึง {sum(p['status'] == catalog.S_NEW for p in products)} · ข้าม {sum(p['status'] == catalog.S_SKIP for p in products)}",
         f"- คลิป: โพสต์แล้ว {count('โพสต์แล้ว')} · ตั้งเวลาแล้ว {count('ตั้งเวลาแล้ว')} · รอตรวจ {count('เสร็จ รอตรวจ')} · พักไว้ {count('พักไว้')}", "",
         "| # | สินค้า | คะแนน | แนวคลิป | สถานะ | รหัสคลิป |", "|---|---|---|---|---|---|"]
    for n, p in enumerate(products, 1):
        idle = {catalog.S_SKIP: p.get("error") or "ข้าม", catalog.S_NEW: "รอดึงรูปและรายละเอียด",
                catalog.S_FAIL: "ดึงข้อมูลไม่ได้"}.get(p["status"], "**ยังไม่มีคลิป**")
        rows = clips.get(p["id"]) or [("-", idle, "")]
        for k, (a, s, key) in enumerate(rows):
            L.append(f"| {n if not k else ''} | {cell(p['title'])[:45] if not k else ''} | {p['rating'] or '' if not k else ''} | {a} | {cell(s)} | {key} |")
    for f in [OUT] + ([os.path.join(DESK, os.path.basename(OUT))] if os.path.isdir(DESK) else []):
        open(f, "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
