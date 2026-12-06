# Reel numbers straight from the Facebook Graph API (no browser): seconds instead of minutes, matched by reel id,
# and it never waits in the clip/upload queue. Falls back to the Business Suite reader (fb.page_stats) for any
# page without a token.
#
# Setup (once, by the user, see docs/facebook-api.md): a Meta developer app, a user token with
# pages_show_list + pages_read_engagement + read_insights, extended to 60 days in the Access Token Debugger,
# pasted into the views page. connect() swaps it for one Page token per page (/me/accounts). Meta doesn't
# promise how long Page tokens last, so an expired token (error 190) shows on the views page and the browser
# reader takes over until the user connects again. Tokens live only in catalog.db (never committed).
import datetime as dt, json, time, urllib.error, urllib.parse, urllib.request

GRAPH = "https://graph.facebook.com/v27.0/"
# Reels metrics (video_insights docs, "Reels Metrics", lifetime): asked for by name, the docs don't promise
# that leaving `metric` out returns them all.
# (post_impressions_unique is in the docs' table but rejected for reels: "(#100) must be a valid insights metric",
#  tried 5 Dec 2026, so there is no reach/viewers number from the API; the browser reader's stays.)
REEL_METRICS = ("blue_reels_play_count,fb_reels_total_plays,fb_reels_replay_count,"
                "post_video_avg_time_watched,post_video_followers,post_video_likes_by_reaction_type,"
                "post_video_social_actions,post_video_view_time,post_video_retention_graph")


def _db():
    import stats
    c = stats.db()
    c.execute("""CREATE TABLE IF NOT EXISTS fb_api (page_id INTEGER PRIMARY KEY, fb_page_id TEXT, fb_name TEXT,
                 token TEXT, connected REAL, last_ok REAL, last_error TEXT)""")
    return c


def _get(path, token, **params):
    q = urllib.parse.urlencode({**params, "access_token": token})
    url = path if path.startswith("http") else GRAPH + path + "?" + q
    try:
        with urllib.request.urlopen(url, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read()).get("error", {})
        except Exception:
            err = {}
        if err.get("code") == 190:  # token expired / revoked: the user has to connect again
            raise RuntimeError("token หมดอายุหรือถูกยกเลิก — ขอ token ใหม่แล้วกดเชื่อมต่ออีกครั้ง") from None
        raise RuntimeError(f"Facebook API: {err.get('message') or e}") from None


def _all(path, token, **params):
    """Follow paging.next until the list ends."""
    out, page = [], _get(path, token, **params)
    while True:
        out += page.get("data", [])
        nxt = (page.get("paging") or {}).get("next")
        if not nxt or len(out) > 2000:
            return out
        with urllib.request.urlopen(nxt, timeout=30) as r:
            page = json.loads(r.read())


def connect(user_token):
    """User token → Page tokens for the pages in the app's page list (matched by name). Returns what got linked."""
    import library
    pages = _all("me/accounts", user_token, fields="id,name,access_token,tasks", limit=100)
    if not pages:
        raise RuntimeError("token นี้ไม่เห็นเพจไหนเลย — ตอนขอ token ต้องติ๊กเลือกเพจทั้ง 3 เพจ และให้สิทธิ์ pages_show_list")
    ours = library.pages()
    c, linked, other = _db(), [], []
    for fp in pages:
        mine = next((p for p in ours if (p.get("fb_name") or "").strip() == fp["name"].strip()), None)
        if not mine:
            other.append(fp["name"])
            continue
        c.execute("INSERT OR REPLACE INTO fb_api (page_id, fb_page_id, fb_name, token, connected, last_ok, last_error) "
                  "VALUES (?,?,?,?,?,NULL,NULL)", (mine["id"], fp["id"], fp["name"], fp["access_token"], time.time()))
        linked.append(fp["name"])
    c.commit()
    missing = [p["fb_name"] for p in ours if p.get("fb_name") and p["fb_name"] not in linked]
    return {"linked": linked, "missing": missing, "other": other}


def status():
    """Per page: connected or not, last good read, last error. Never returns the tokens."""
    import library
    c = _db()
    rows = {r["page_id"]: dict(r) for r in c.execute("SELECT * FROM fb_api")}
    return [{"page_id": p["id"], "page": p.get("fb_name") or "", "connected": p["id"] in rows,
             "last_ok": (rows.get(p["id"]) or {}).get("last_ok"), "error": (rows.get(p["id"]) or {}).get("last_error")}
            for p in library.pages() if p.get("fb_name")]


def disconnect():
    c = _db()
    c.execute("DELETE FROM fb_api")
    c.commit()


def has_token(page_id):
    return bool(_db().execute("SELECT 1 FROM fb_api WHERE page_id=?", (page_id,)).fetchone())


def _num(v):
    """Insight values are numbers, or {key: number} breakdowns (reactions by type, comments/shares)."""
    if isinstance(v, dict):
        return sum(x for x in v.values() if isinstance(x, (int, float)))
    return v if isinstance(v, (int, float)) else 0


def reel_numbers(reel_id, token):
    """All insights Facebook has for one reel → views / viewers / interactions (+ raw, for the record)."""
    data = _get(f"{reel_id}/video_insights", token, metric=REEL_METRICS).get("data", [])
    raw = {m["name"]: (m.get("values") or [{}])[-1].get("value") for m in data}
    # "views" = plays incl. replays: equals Business Suite's Views column (checked on 8 reels, 5 Dec 2026)
    views = next((raw[k] for k in ("fb_reels_total_plays", "blue_reels_play_count")
                  if isinstance(raw.get(k), (int, float))), None)
    viewers = None
    avg = raw.get("post_video_avg_time_watched")
    curve = raw.get("post_video_retention_graph") or {}
    # share of viewers still watching at the last second Facebook reports (≈ watched to the end)
    hold = curve[max(curve, key=lambda k: int(k))] if isinstance(curve, dict) and curve else None
    social = raw.get("post_video_social_actions") or {}
    likes = _num(raw.get("post_video_likes_by_reaction_type"))
    comments = social.get("COMMENT", 0) if isinstance(social, dict) else 0
    shares = social.get("SHARE", 0) if isinstance(social, dict) else 0
    return {"views": views, "viewers": viewers, "interactions": likes + _num(social),
            "comments": comments, "shares": shares, "follows": raw.get("post_video_followers"),
            "avg_watch": round(avg / 1000, 1) if isinstance(avg, (int, float)) else None,
            "hold": round(hold * 100) if isinstance(hold, (int, float)) else None, "raw": raw}


def read_page(page_id, log=print, days=60):
    """Every reel the page published in the last `days` days, with its numbers, as stats.save_api rows."""
    c = _db()
    r = c.execute("SELECT * FROM fb_api WHERE page_id=?", (page_id,)).fetchone()
    if not r:
        return None
    since = int(time.time() - days * 86400)
    try:
        try:
            reels = _all(f"{r['fb_page_id']}/video_reels", r["token"],
                         fields="id,description,created_time,permalink_url", since=since, limit=50)
        except RuntimeError as e:
            if "หมดอายุ" in str(e):
                raise
            # the docs only show id/description/updated_time for this list; fall back to those
            reels = _all(f"{r['fb_page_id']}/video_reels", r["token"], fields="id,description,updated_time",
                         since=since, limit=50)
        out = []
        for v in reels:
            try:
                try:
                    n = reel_numbers(v["id"], r["token"])
                except RuntimeError as e:
                    if "unexpected error" not in str(e) and "retry" not in str(e):
                        raise
                    time.sleep(3)  # Facebook's "unexpected error, retry later" usually passes on a second try
                    n = reel_numbers(v["id"], r["token"])
            except RuntimeError as e:
                log(f"{r['fb_name']}: อ่านตัวเลขรีล {v['id']} ไม่ได้ ({e})")
                continue
            ct = v.get("created_time") or v.get("updated_time") or ""
            try:  # "2026-12-03T14:30:00+0000" → local "2026-12-03 21:30"
                local = dt.datetime.strptime(ct, "%Y-%m-%dT%H:%M:%S%z").astimezone().strftime("%Y-%m-%d %H:%M")
            except ValueError:
                local = ""
            url = v.get("permalink_url") or f"https://www.facebook.com/reel/{v['id']}"
            if url.startswith("/"):
                url = "https://www.facebook.com" + url
            out.append({"id": v["id"], "caption": v.get("description") or "", "date": local, "url": url, **n})
        if reels and not out:
            raise RuntimeError(f"Facebook ไม่ส่งตัวเลขของรีลไหนเลย ({len(reels)} รีล)")
        c.execute("UPDATE fb_api SET last_ok=?, last_error=NULL WHERE page_id=?", (time.time(), page_id))
        c.commit()
        log(f"{r['fb_name']}: อ่านจาก API {len(out)} รีล")
        return out
    except Exception as e:
        c.execute("UPDATE fb_api SET last_error=? WHERE page_id=?", (str(e)[:300], page_id))
        c.commit()
        raise
