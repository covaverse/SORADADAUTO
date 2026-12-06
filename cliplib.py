# Clip library: every finished clip across all batches, joined with its product and its Facebook posts.
# Read-only; backs the /clips page.
import datetime as dt, json, os, sqlite3

import auto, catalog, library, posts, stats


def _style(st):
    """Short label for how the clip was made (hands / presenter, narration / meta voice)."""
    m = library.get("model", int(st["model_id"])) if st.get("model_id") else None
    who = m["name"] if m else "มือล้วน"
    voice = "นายแบบพูดเอง" if st.get("voice") == "meta" else "เสียงบรรยาย"
    return f"{who} · {voice}", ("presenter" if m and m.get("face") else "hands")


def clips():
    c = catalog.db()
    prod = {r["id"]: dict(r) for r in c.execute("SELECT id, title, rating, reviews, url, affiliate FROM products")}
    plist = {}
    for r in posts.db().execute("SELECT * FROM posts ORDER BY id"):
        plist.setdefault((r["batch"], r["idx"]), []).append(dict(r))
    c.close()
    st = {r["post_id"]: dict(r) for r in stats.db().execute("SELECT * FROM post_stats")}
    out = []
    for bid in sorted(os.listdir(auto.BATCHES) if os.path.isdir(auto.BATCHES) else [], reverse=True):
        try:
            b = auto.load(bid)
        except Exception:
            continue
        style, kind = _style(b.get("settings") or {})
        for i, it in enumerate(b.get("items", [])):
            if it.get("status") != "เสร็จ" or not it.get("video"):
                continue
            if not os.path.exists(os.path.join(auto.BATCHES, bid, it["video"])):
                continue
            p = prod.get(it.get("catalog")) or {}
            ps = plist.get((bid, i), [])
            live = [x for x in ps if x["status"] in (posts.P_SCHED, posts.P_DONE, posts.P_CHECK)]
            last = live[-1] if live else None
            if last and last["status"] == posts.P_DONE:
                state = "posted"
            elif last and last["status"] == posts.P_SCHED:
                state = "posted" if (last["when_at"] or "") <= dt.datetime.now().strftime("%Y-%m-%d %H:%M") else "scheduled"
            elif last:
                state = "check"
            else:
                state = "new"
            out.append({
                "batch": bid, "batch_name": b.get("name", ""), "idx": i, "made": bid[:8],
                "title": it.get("title") or p.get("title") or "", "name": posts.short_name(it),
                "video": f"/batchfiles/{bid}/{it['video']}",
                "cover": f"/batchfiles/{bid}/{it['cover']}" if it.get("cover") else "",
                "rating": p.get("rating"), "reviews": p.get("reviews"),
                "shop_url": p.get("url") or it.get("product_url") or "", "affiliate": it.get("affiliate") or p.get("affiliate") or "",
                "style": style, "kind": kind, "state": state,
                "page": (last or {}).get("page") or "", "when": (last or {}).get("when_at") or "",
                "fb_url": (last or {}).get("fb_url") or "", "cart": (last or {}).get("cart"),
                "commented": (last or {}).get("commented") in ("ok", "exists"),
                # results across every page this clip went to (Business Suite numbers + Shopee orders of this product)
                "views": sum((st.get(x["id"]) or {}).get("views") or 0 for x in live) if live else None,
                "viewers": sum((st.get(x["id"]) or {}).get("viewers") or 0 for x in live) if live else None,
                "interactions": sum((st.get(x["id"]) or {}).get("interactions") or 0 for x in live) if live else None,
                "orders": sum((st.get(x["id"]) or {}).get("orders") or 0 for x in live[-1:]) if live else 0,
            })
    return out


def prompts(bid, idx):
    """Ready-to-copy prompts for one clip: orders to give Claude for a clip like this one, and the meta.ai
    footage prompt / product look that this clip was actually made with."""
    import ast
    b = auto.load(bid)
    it = b["items"][int(idx)]
    st = b.get("settings") or {}
    if isinstance(st, str):
        try:
            st = ast.literal_eval(st)
        except Exception:
            st = {}
    sc = {}
    if it.get("job"):
        try:
            sc = json.load(open(os.path.join(auto.HERE, "jobs", it["job"], "script.json"), encoding="utf-8"))
        except Exception:
            sc = {}
    label, _ = _style(st)
    page = library.get("page", int(st["page_id"])) if str(st.get("page_id") or "").isdigit() else None
    pname = (page or {}).get("name") or ""
    key = st.get("style") or ""
    link = it.get("affiliate") or it.get("product_url") or it.get("url") or ""
    sec = st.get("seconds")
    style_txt = f"แนว {key} ({label})" if key else f"แบบ {label}"
    to_page = f" แล้วตั้งเวลาลงเพจ {pname}" if pname else " แล้วตั้งเวลาลงเพจที่เหมาะ"
    out = {
        "style": key, "label": label, "page": pname,
        "claude": [
            {"title": "ทำคลิปแบบนี้กับสินค้าเดียวกัน",
             "text": f"ทำคลิป{style_txt} จากสินค้านี้ {link}" + (f" ยาวประมาณ {sec} วิ" if sec else "")
                     + f" โทน{st.get('tone') or 'เป็นกันเอง'} เช็กคลิปให้ก่อน{to_page}"},
            {"title": "ทำแนวนี้กับสินค้าอื่นในคลัง",
             "text": f"ทำคลิป{style_txt} อีก 3 คลิป เลือกสินค้าในคลังที่เข้ากับแนวนี้ (รีวิวเยอะ ยังไม่เคยทำ) "
                     f"เช็กทุกคลิป{to_page}"},
        ],
        "meta": sc.get("prompt") or "",
        "look": sc.get("look") or "",
        "hook": sc.get("hook") or it.get("hook") or "",
        "vstyle": st.get("vstyle") or "",
        "voice_style": st.get("voice_style") or "",
    }
    return out
