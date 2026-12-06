# Shopee: resolve any product link, read product info/media, and make the user's own affiliate link.
# Runs on the app worker thread through meta._context() (one CDP connection only).
import json, os, re, time, urllib.error, urllib.parse, urllib.request

import meta

IMG = "https://down-th.img.susercontent.com/file/"


def resolve(url):
    """Return (shop_id, item_id) from any Shopee link, following s.shopee short links."""
    url = url.strip()
    for _ in range(5):
        m = re.search(r"(?:-i\.|/product/|/opaanlp/|/universal-link/product/)(\d+)[./](\d+)", url)
        if m:
            return m.group(1), m.group(2)
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0"})

        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        try:
            urllib.request.build_opener(NoRedirect).open(req, timeout=15)
            break
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location")
            if not loc:
                break
            url = urllib.parse.urljoin(url, loc)
    raise RuntimeError("อ่านรหัสสินค้าจากลิงก์นี้ไม่ได้ — ใช้ลิงก์หน้าสินค้า Shopee")


def clean_url(shop, item):
    return f"https://shopee.co.th/product/{shop}/{item}"


def _tab(ctx):
    p = ctx.new_page()
    p.set_default_timeout(45000)
    return p


def product(shop, item, raw=False):
    """Open the product page in a new tab, capture Shopee's own product API response.
    raw=True also returns the whole page JSON under "raw" (the catalog keeps it for later checks)."""
    ctx = meta._context()
    p = _tab(ctx)
    got = []
    p.on("response", lambda r: got.append(r) if "/api/v4/pdp/get_pc" in r.url else None)
    keep = False
    try:
        p.goto(clean_url(shop, item), wait_until="commit", timeout=45000)
        end = time.time() + 30
        data = None
        while time.time() < end and data is None:
            p.wait_for_timeout(1000)
            if "/verify/" in p.url or "/buyer/login" in p.url:
                # Leave the tab open so the user can pass Shopee's check by hand.
                keep = True
                p.bring_to_front()
                kind = "ล็อกอิน" if "login" in p.url else "ยืนยันว่าไม่ใช่บอต"
                raise RuntimeError(f"Shopee ขอให้{kind} — ทำในหน้าต่าง Chrome ที่เปิดอยู่ แล้วกดใหม่ ({p.url[:80]})")
            for r in got:
                try:
                    data = (r.json().get("data") or {})
                    break
                except Exception:
                    pass
        videos = [v for v in p.evaluate("[...document.querySelectorAll('video')].map(v=>v.currentSrc||v.src)")
                  if v.startswith("http")]
        title = p.title()
    finally:
        if not keep:
            p.close()
    item_d = (data or {}).get("item") or {}
    pi = (data or {}).get("product_images") or {}
    if not item_d and not videos:
        raise RuntimeError("อ่านข้อมูลสินค้าไม่ได้ (หน้าโหลดไม่ขึ้น)")
    for v in (pi.get("video") and [pi["video"]] or []) + (item_d.get("video_info_list") or []):
        for f in (v.get("formats") or []) + [v]:
            u = f.get("url") or f.get("default_format", {}).get("url") if isinstance(f, dict) else None
            if u and u.startswith("http") and u not in videos:
                videos.append(u)
    imgs = [IMG + i for i in (item_d.get("images") or pi.get("images") or [])][:6]
    # Only a single-price product gets a price: price_min of a multi-variant item is often a spare part
    # (here a ฿255 filter on a ฿1,187 fountain), and a script quoting it would mislead buyers.
    lo, hi = item_d.get("price_min"), item_d.get("price_max")
    price = lo if lo and lo == hi else (item_d.get("price") if not lo else None)
    rating, sold, reviews = _find(data, "rating_star"), _find(data, "historical_sold", "global_sold", "sold"), \
        _find(data, "total_rating_count", "rating_count")
    if isinstance(reviews, list):
        reviews = reviews[0] if reviews else None
    out = {
        "shop": shop, "item": item, "url": clean_url(shop, item),
        "title": item_d.get("title") or item_d.get("name") or re.sub(r"\s*\|\s*Shopee.*$", "", title),
        "description": (item_d.get("description") or "")[:1500],
        "price": f"{price / 100000:,.0f}" if isinstance(price, int) else "",
        "rating": round(float(rating), 1) if isinstance(rating, (int, float)) and rating > 0 else None,
        "reviews": reviews if isinstance(reviews, int) else None,
        "sold": sold if isinstance(sold, int) and sold > 0 else None,
        "images": imgs, "videos": videos,
    }
    if raw:
        out["raw"] = data
    return out


def _find(obj, *keys):
    """First value for any of keys anywhere in Shopee's nested product JSON (field placement varies)."""
    stack = [obj]
    while stack:
        o = stack.pop(0)
        if isinstance(o, dict):
            for k in keys:
                if k in o and o[k] not in (None, "", 0):
                    return o[k]
            stack += list(o.values())
        elif isinstance(o, list):
            stack += o[:20]
    return None


def social_line(info):
    """Shop-verified social proof for the script, e.g. 'คะแนนรีวิว 4.9 จาก 1,300 รีวิว ขายแล้ว 10,000 ชิ้น'."""
    parts = []
    if info.get("rating"):
        parts.append(f"คะแนนรีวิว {info['rating']}" + (f" จาก {info['reviews']:,} รีวิว" if info.get("reviews") else ""))
    if info.get("sold"):
        parts.append(f"ขายแล้ว {info['sold']:,} ชิ้น")
    elif info.get("sold_text"):
        parts.append(f"ขายแล้ว {info['sold_text']} ชิ้น")
    return " ".join(parts)


def product_links(url="https://affiliate.shopee.co.th/offer/product_offer", limit=30):
    """List product links (with their card text) on a Shopee/affiliate page, e.g. the affiliate offer list."""
    ctx = meta._context()
    p = _tab(ctx)
    try:
        p.goto(url, wait_until="commit", timeout=45000)
        p.wait_for_timeout(6000)
        for _ in range(4):  # product grids load as you scroll
            p.mouse.wheel(0, 2500)
            p.wait_for_timeout(1500)
        print("product_links page:", p.url[:120], "anchors:", p.evaluate("document.querySelectorAll('a[href]').length"), flush=True)
        items = p.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a => ({href: a.href,
            text: (a.closest('[class*=card],[class*=item],li,div') || a).innerText.trim().replace(/\\s+/g,' ').slice(0,160)}))""")
    finally:
        p.close()
    out, seen = [], set()
    for it in items:
        m = re.search(r"(?:-i\.|/product/)(\d+)[./](\d+)", it["href"])
        if m and m.groups() not in seen:
            seen.add(m.groups())
            out.append({"url": clean_url(*m.groups()), "text": it["text"]})
    return out[:limit]


def peek_video(url, out_dir, seconds=40):
    """Open a reference reel (e.g. Facebook) in the logged-in Chrome: screenshots over time, on-page text, and
    the media tracks the player streams (byte-range params stripped so each track downloads whole)."""
    os.makedirs(out_dir, exist_ok=True)
    ctx = meta._context()
    p = _tab(ctx)
    media = {}

    def on_resp(r):
        u = r.url
        if ("fbcdn" in u or "cdninstagram" in u) and (".mp4" in u or "video" in (r.headers.get("content-type") or "")):
            base = re.sub(r"&?(bytestart|byteend)=\d+", "", u)
            media.setdefault(base.split("?")[0], base)
    p.on("response", on_resp)
    shots = []
    try:
        p.goto(url, wait_until="commit", timeout=45000)
        p.wait_for_timeout(5000)
        try:  # start playback with sound; reels autoplay muted
            p.mouse.click(640, 400)
        except Exception:
            pass
        t0 = time.time()
        k = 0
        while time.time() - t0 < seconds:
            path = os.path.join(out_dir, f"shot_{k:02d}.png")
            p.screenshot(path=path)
            shots.append(path)
            k += 1
            p.wait_for_timeout(2500)
        text = p.inner_text("body")[:3000]
    finally:
        p.close()
    files = []
    for i, full in enumerate(list(media.values())[:6]):
        try:
            r = ctx.request.get(full, timeout=120000)
            if r.ok and len(r.body()) > 50000:
                f = os.path.join(out_dir, f"track_{i}.mp4")
                open(f, "wb").write(r.body())
                files.append(f)
        except Exception as e:
            print("track fail", e, flush=True)
    return {"shots": shots, "text": text, "tracks": files}


def download(url, out):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://shopee.co.th/"})
    with urllib.request.urlopen(req, timeout=120) as r, open(out, "wb") as f:
        f.write(r.read())
    return out


def affiliate_link(product_url):
    """Paste the clean product URL into Shopee Affiliate's custom-link tool and read back the short link."""
    ctx = meta._context()
    p = _tab(ctx)
    try:
        p.goto("https://affiliate.shopee.co.th/offer/custom_link", wait_until="commit", timeout=45000)
        box = p.locator("textarea").first
        box.wait_for(state="visible", timeout=30000)
        box.fill(product_url)
        p.wait_for_timeout(800)
        # The submit button sits right after the textarea; pick the nearest visible enabled button whose text mentions a link.
        clicked = p.evaluate("""() => {
            const ta = document.querySelector('textarea');
            const btns = [...document.querySelectorAll('button')].filter(b => b.offsetParent && !b.disabled);
            const pick = btns.find(b => /ลิงก์|ลิ้งก์|link/i.test(b.innerText) && (ta.compareDocumentPosition(b) & 4));
            if (pick) { pick.click(); return pick.innerText.trim(); }
            return null; }""")
        if not clicked:
            raise RuntimeError("หาปุ่มรับลิงก์ไม่เจอ")
        end = time.time() + 30
        while time.time() < end:
            p.wait_for_timeout(1000)
            vals = p.evaluate("""() => [...document.querySelectorAll('textarea,input')].map(e=>e.value)
                                 .concat([document.body.innerText])""")
            for v in vals:
                m = re.search(r"https://s\.shopee\.co\.th/\w+", v or "")
                if m:
                    return m.group(0)
        p.screenshot(path=os.path.join(meta.HERE, "affiliate-debug.png"))
        raise RuntimeError("ไม่เห็นลิงก์ที่ได้จาก Shopee Affiliate (ดูภาพ autoclip/affiliate-debug.png)")
    except Exception:
        try:
            p.screenshot(path=os.path.join(meta.HERE, "affiliate-debug.png"))
            json.dump(p.evaluate("[...document.querySelectorAll('button,textarea,input')].filter(e=>e.offsetParent)"
                                 ".map(e=>e.tagName+' | '+(e.innerText||e.placeholder||e.value||'').trim().slice(0,60))"),
                      open(os.path.join(meta.HERE, "affiliate-debug.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=0)
        except Exception:
            pass
        raise
    finally:
        p.close()


REPORTS = {"orders": "https://affiliate.shopee.co.th/report/conversion_report",
           "clicks": "https://affiliate.shopee.co.th/report/click_report"}


def report_text(kind="orders", pages=5):
    """Read an Affiliate report page as text (no download): closes pop-ups with Escape, walks a few result pages."""
    ctx = meta._context()
    p = _tab(ctx)
    try:
        p.goto(REPORTS[kind], wait_until="domcontentloaded", timeout=45000)
        p.wait_for_timeout(8000)
        out = []
        for i in range(pages):
            p.keyboard.press("Escape")
            p.wait_for_timeout(800)
            out.append(p.evaluate(r"""() => ({text: document.body.innerText,
                rows: [...document.querySelectorAll('tr')].map(r => [...r.children].map(td => td.innerText.trim()))})"""))
            nxt = p.locator("button.shopee-icon-button--right, li.eds-pager__button-next, button[aria-label*=next i]")
            if not nxt.count() or not nxt.first.is_enabled():
                break
            try:
                nxt.first.click(timeout=3000)
            except Exception:
                break
            p.wait_for_timeout(4000)
        return out
    finally:
        p.close()


# ---------- one Shopee job at a time ----------
# app.py runs the Shopee lane (harvest, reports) and the clip lane (affiliate link inside a batch) at the same
# time. Each call uses its own tab, but two at once look like a bot to Shopee, so they take turns per call.
import functools, threading  # noqa: E402
_LOCK = threading.RLock()


def _one_at_a_time(f):
    @functools.wraps(f)
    def run(*a, **k):
        with _LOCK:
            return f(*a, **k)
    return run


for _name in ("product", "product_links", "peek_video", "affiliate_link", "report_text"):
    globals()[_name] = _one_at_a_time(globals()[_name])
