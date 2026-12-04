# Read-only views for the web UI: the home dashboard, the posting planner and the login ticks.
# Nothing here writes: catalog.db is opened read-only, and the login state comes from the cookie backup that the
# app's own "cookies" task writes (meta.save_cookies) — only cookie names and expiry dates are looked at, so no
# browser is opened and no second DevTools client is attached.
import datetime as dt, json, os, pathlib, sqlite3, time
from urllib.parse import quote

import auto, catalog, posts

NOTES = os.path.join(catalog.MEDIA, "clip_notes.json")  # {"BATCH:IDX": why the clip is on hold} from the clip checker
TIMES = ["08:30", "12:00", "15:30", "19:00", "21:30"]  # the daily posting slots (stock.TIMES)


def _ro():
    """Read-only connection, or None before the first run has created the database."""
    if not os.path.exists(catalog.DB):
        return None
    c = sqlite3.connect(pathlib.Path(catalog.DB).as_uri() + "?mode=ro", uri=True, timeout=30)
    c.row_factory = sqlite3.Row
    return c


def _rows(c, sql, args=()):
    if c is None:
        return []
    try:
        return [dict(r) for r in c.execute(sql, args)]
    except sqlite3.OperationalError:  # table not there yet on a fresh install
        return []


def _batches():
    out = {}
    if os.path.isdir(auto.BATCHES):
        for bid in os.listdir(auto.BATCHES):
            try:
                out[bid] = auto.load(bid)
            except Exception:
                pass
    return out


def _item(B, bid, idx):
    items = (B.get(bid) or {}).get("items") or []
    return items[idx] if isinstance(idx, int) and 0 <= idx < len(items) else {}


def _file(bid, name):
    """URL of a clip's file: batch files, or a drama episode's folder (its posts store full paths)."""
    if not bid or not name:
        return ""
    if bid.startswith("drama-"):
        return f"/dramafiles/{quote(bid)}/{quote(os.path.basename(name))}"
    return f"/batchfiles/{quote(bid)}/{quote(name)}"


def _notes():
    try:
        return json.load(open(NOTES, encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _state(p, nowk):
    s = p.get("status")
    if s == posts.P_DONE:
        return "live"
    if s == posts.P_SCHED:
        return "live" if (p.get("when_at") or "") <= nowk else "scheduled"
    return {posts.P_CHECK: "check", posts.P_WAIT: "waiting", posts.P_FAIL: "failed", posts.P_TEST: "test"}.get(s, "other")


def _comment(p):
    v = p.get("commented") or ""
    return "ok" if v in ("ok", "exists") else "skip" if v == "skip" else "err" if v.startswith("err") else ""


def _post(p, nowk, B):
    it = _item(B, p.get("batch"), p.get("idx"))
    name = ""
    if it:
        try:
            name = posts.short_name(it)
        except Exception:
            name = ""
    w = p.get("when_at") or ""
    return {"id": p["id"], "when": w, "date": w[:10], "time": w[11:16], "state": _state(p, nowk), "status": p.get("status"),
            "comment": _comment(p), "comment_error": (p.get("commented") or "")[5:200] if _comment(p) == "err" else "",
            "cart": p.get("cart"), "name": name or (p.get("title") or "")[:30], "title": p.get("title") or "",
            "page": p.get("page") or "", "page_id": p.get("page_id") or 1,
            "cover": _file(p.get("batch"), p.get("cover") or it.get("cover")),
            "video": _file(p.get("batch"), p.get("video") or it.get("video")),
            "fb_url": p.get("fb_url") or "", "batch": p.get("batch"), "idx": p.get("idx"),
            "error": (p.get("error") or "")[:200]}


def _queue_summary(rows, pages, nowk):
    """Scheduled reels still to come, how far ahead each page is booked, and link comments on live reels."""
    out = {"scheduled": 0, "until": None, "live": 0, "commented": 0, "comment_errors": 0, "waiting": 0, "pages": []}
    per = {}
    for p in rows:
        st = _state(p, nowk)
        pid = p.get("page_id") or 1
        g = per.setdefault(pid, {"id": pid, "name": p.get("page") or "", "scheduled": 0, "until": None})
        if st == "scheduled":
            out["scheduled"] += 1
            g["scheduled"] += 1
        if st in ("scheduled", "waiting") and p.get("when_at"):
            out["until"] = max(out["until"] or "", p["when_at"])
            g["until"] = max(g["until"] or "", p["when_at"])
        if st == "waiting":
            out["waiting"] += 1
        if st == "live":
            out["live"] += 1
            c = _comment(p)
            out["commented"] += c == "ok"
            out["comment_errors"] += c == "err"
    names = {g["id"]: g for g in pages}
    for pid, g in sorted(per.items()):
        g["name"] = (names.get(pid) or {}).get("name") or g["name"] or f"เพจ {pid}"
        out["pages"].append(g)
    if out["until"]:
        out["days_left"] = (dt.datetime.strptime(out["until"][:10], "%Y-%m-%d").date() - dt.date.today()).days
    return out


def _held(B, booked):
    """Finished clips nobody has booked yet: on hold (with the checker's reason) or still waiting to be booked."""
    notes = _notes()
    held, ready, per_batch = [], 0, {}
    for bid, b in B.items():
        for i, it in enumerate(b.get("items") or []):
            if it.get("status") != "เสร็จ" or not it.get("video") or (bid, i) in booked:
                continue
            key = f"{bid}:{i}"
            g = per_batch.setdefault(bid, {"batch": bid, "name": b.get("name", bid), "ready": 0, "held": 0, "ready_idx": []})
            if key in notes:
                g["held"] += 1
                try:
                    name = posts.short_name(it)
                except Exception:
                    name = (it.get("title") or "")[:30]
                held.append({"key": key, "batch": bid, "idx": i, "reason": notes[key], "decide": "ตัดสินใจ" in notes[key],
                             "name": name, "title": it.get("title") or "", "cover": _file(bid, it.get("cover")),
                             "video": _file(bid, it.get("video"))})
            else:
                g["ready"] += 1
                g["ready_idx"].append(i)  # what the page's schedule button books (/api/stock/schedule idxs)
                ready += 1
    held.sort(key=lambda h: h["key"], reverse=True)
    return {"items": held, "decide": sum(h["decide"] for h in held), "ready": ready, "has_checker": bool(notes),
            "batches": sorted(per_batch.values(), key=lambda g: g["batch"], reverse=True)}


def _int(v, default, lo, hi):
    try:
        return max(lo, min(int(v), hi))
    except (TypeError, ValueError):
        return default


def dashboard(days=28):
    days = _int(days, 28, 7, 365)
    now = dt.datetime.now()
    nowk, today = now.strftime("%Y-%m-%d %H:%M"), now.date()
    start = today - dt.timedelta(days=days - 1)
    c = _ro()
    rows = _rows(c, "SELECT * FROM posts")
    pages = _rows(c, "SELECT id, name, fb_name, per_day FROM pages ORDER BY id")
    st = {r["post_id"]: r for r in _rows(c, "SELECT * FROM post_stats")}
    prod = {r["status"]: r["n"] for r in _rows(c, "SELECT status, COUNT(*) AS n FROM products GROUP BY status")}
    aff = _rows(c, "SELECT v FROM aff_summary WHERE k='latest'")
    if c is not None:
        c.close()
    money = json.loads(aff[0]["v"]) if aff else None
    if money:
        money.pop("list", None)  # order details stay on the stats page
    B = _batches()

    # views, attributed to the day each reel went live (Business Suite gives totals per reel, not per day)
    have_stats = any(s.get("fb_updated") for s in st.values())
    daily = {(start + dt.timedelta(days=i)).isoformat(): {"views": 0, "posts": 0, "inter": 0} for i in range(days)}
    prev_from = (start - dt.timedelta(days=days)).isoformat()
    views = prev = inter = 0
    for p in rows:
        if _state(p, nowk) != "live":
            continue
        d = (p.get("when_at") or "")[:10] or time.strftime("%Y-%m-%d", time.localtime(p.get("posted_at") or 0))
        s = st.get(p["id"]) or {}
        if d in daily:
            daily[d]["posts"] += 1
            daily[d]["views"] += s.get("views") or 0
            daily[d]["inter"] += s.get("interactions") or 0
            views += s.get("views") or 0
            inter += s.get("interactions") or 0
        elif prev_from <= d < start.isoformat():
            prev += s.get("views") or 0
    fb_updated = max((s.get("fb_updated") or 0 for s in st.values()), default=0) or None

    booked = {(p.get("batch"), p.get("idx")) for p in rows}
    today_rows = sorted((p for p in rows if (p.get("when_at") or "").startswith(today.isoformat())), key=lambda p: p["when_at"])
    return {
        "now": nowk, "days": days, "from": start.isoformat(), "to": today.isoformat(),
        "views": {"total": views if have_stats else None, "prev": prev if have_stats else None,
                  "interactions": inter if have_stats else None, "updated": fb_updated},
        "daily": [{"date": k, **v} for k, v in daily.items()],
        "queue": _queue_summary(rows, pages, nowk),
        "money": money,
        "stock": {"ready": prod.get(catalog.S_OK, 0), "fetching": prod.get(catalog.S_NEW, 0),
                  "failed": prod.get(catalog.S_FAIL, 0) + prod.get(catalog.S_BAD, 0)},
        "today": [_post(p, nowk, B) for p in today_rows],
        "held": _held(B, booked),
        "pages": pages,
    }


def planner(start="", days=7, page=""):
    """Reels booked from `start` (default today) for `days` days, every page or one page id."""
    now = dt.datetime.now()
    nowk = now.strftime("%Y-%m-%d %H:%M")
    try:
        d0 = dt.datetime.strptime(start, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        d0 = now.date()
    days = _int(days, 7, 1, 42)
    d1 = d0 + dt.timedelta(days=days)
    c = _ro()
    rows = _rows(c, "SELECT * FROM posts")
    pages = _rows(c, "SELECT id, name, fb_name, per_day FROM pages ORDER BY id")
    if c is not None:
        c.close()
    pid = int(page) if str(page).isdigit() else None
    mine = [p for p in rows if pid is None or (p.get("page_id") or 1) == pid]
    B = _batches()
    inside = sorted((p for p in mine if d0.isoformat() <= (p.get("when_at") or "")[:10] < d1.isoformat()),
                    key=lambda p: (p.get("when_at") or "", p["id"]))
    return {"now": nowk, "start": d0.isoformat(), "days": days, "page": pid, "times": TIMES,
            "posts": [_post(p, nowk, B) for p in inside],
            "unscheduled": [_post(p, nowk, B) for p in mine if _state(p, nowk) in ("waiting", "failed", "check", "test")
                            and not (p.get("when_at") or "")],
            "summary": _queue_summary(mine, pages, nowk), "pages": pages,
            "held": _held(B, {(p.get("batch"), p.get("idx")) for p in rows})}


# ---------- login ticks ----------
SITES = [  # key, label, cookie domain suffix, cookies that only exist while logged in (any group may match)
    ("shopee", "Shopee", "shopee.co.th", [("SPC_U", "SPC_ST")]),
    ("facebook", "Facebook", "facebook.com", [("c_user", "xs")]),
    ("meta", "meta.ai", "meta.ai", [("ecto_1_sess",), ("abra_sess",)]),
    ("google", "Google (AI Studio)", "google.com", [("SID",), ("__Secure-1PSID",)]),
]


def logins():
    import meta
    try:
        bk = json.load(open(meta.COOKIE_BACKUP, encoding="utf-8"))
    except (OSError, ValueError):
        return {"checked": None, "sites": [{"key": k, "label": n, "ok": None} for k, n, _, _ in SITES]}
    now = time.time()
    live = {}
    for ck in bk.get("cookies") or []:
        exp = ck.get("expires", -1)
        if exp not in (-1, None) and exp <= now:
            continue
        if ck.get("name") == "SPC_U" and str(ck.get("value", "")).strip() in ("", "-", "0"):
            continue  # Shopee's guest value
        live.setdefault(ck.get("domain", "").lstrip("."), {})[ck.get("name")] = exp
    sites = []
    for key, label, dom, groups in SITES:
        got = {}
        for d, names in live.items():
            if d == dom or d.endswith("." + dom):
                got.update(names)
        hit = next((g for g in groups if all(n in got for n in g)), None)
        exps = [got[n] for n in hit if got[n] not in (-1, None)] if hit else []
        sites.append({"key": key, "label": label, "ok": bool(hit), "expires": min(exps) if exps else None})
    return {"checked": bk.get("t"), "sites": sites}
