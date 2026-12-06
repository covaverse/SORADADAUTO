# Models (นายแบบ/นางแบบ: the person in the meta.ai shots) and pages (where Reels get posted).
# Stored in catalog.db so the user can add branches/pages later without code changes.
import os, re, sqlite3, subprocess, time

import catalog

PHOTOS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models")

MODEL_COLS = {"id": "INTEGER PRIMARY KEY AUTOINCREMENT", "name": "TEXT", "look": "TEXT",
              "face": "INTEGER DEFAULT 0", "note": "TEXT", "created": "REAL",
              "photo": "TEXT",  # file name in models/: face reference sent to meta.ai with every shot
              "voice": "TEXT",  # narration voice id for this model ("" = use the form's voice)
              "kind": "TEXT"}  # hands = hands only (no face) / presenter = นายแบบ-นางแบบ on camera / drama = drama cast
KINDS = {"hands": "มือ (ไม่โชว์หน้า)", "presenter": "นายแบบ / นางแบบ", "drama": "ตัวละคร (ละครสั้น)"}
PAGE_COLS = {"id": "INTEGER PRIMARY KEY AUTOINCREMENT", "name": "TEXT",
             "fb_name": "TEXT",  # exactly as in Facebook's profile switcher
             "model_id": "INTEGER", "per_day": "INTEGER DEFAULT 5", "day_from": "TEXT DEFAULT '10:00'",
             "day_to": "TEXT DEFAULT '21:00'", "ai_label": "INTEGER DEFAULT 1", "note": "TEXT", "created": "REAL"}
SEED_MODELS = [
    ("มือผู้หญิงไทย วัยรุ่น", "a young Thai woman, light-tan skin, short clean nude-pink nails, a thin silver ring on her right "
     "index finger, cream knit long sleeves", 0),
    ("มือผู้ชายไทย", "a Thai man in his late 20s, tan skin, short clean nails, a black smartwatch on his left wrist, "
     "navy t-shirt sleeves", 0),
    ("มือคุณแม่", "a Thai woman in her 40s, medium skin tone, short natural nails, a thin gold bracelet, light floral "
     "blouse sleeves", 0),
]


def _table(c, name, cols):
    c.execute(f"CREATE TABLE IF NOT EXISTS {name} (" + ", ".join(f"{k} {v}" for k, v in cols.items()) + ")")
    have = {r[1] for r in c.execute(f"PRAGMA table_info({name})")}
    for k, v in cols.items():
        if k not in have:
            c.execute(f"ALTER TABLE {name} ADD COLUMN {k} {v}")


def db():
    c = sqlite3.connect(catalog.DB, timeout=30)
    c.row_factory = sqlite3.Row
    _table(c, "models", MODEL_COLS)
    _table(c, "pages", PAGE_COLS)
    _set_kinds(c)
    if not c.execute("SELECT COUNT(*) FROM models").fetchone()[0]:
        c.executemany("INSERT INTO models (name, look, face, note, created) VALUES (?,?,?,'',?)",
                      [(n, l, f, time.time()) for n, l, f in SEED_MODELS])
    if not c.execute("SELECT COUNT(*) FROM pages").fetchone()[0]:
        c.execute("INSERT INTO pages (name, fb_name, model_id, created) VALUES (?,?,1,?)",
                  ("เพจหลัก", "เพจหลัก", time.time()))
    c.commit()
    return c


def _set_kinds(c):
    """Fill kind for rows made before it existed: drama cast (used in a series), else by the face flag."""
    rows = c.execute("SELECT id, face FROM models WHERE kind IS NULL OR kind=''").fetchall()
    if not rows:
        return
    cast = set()
    sdir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "series")
    if os.path.isdir(sdir):
        import json
        for f in os.listdir(sdir):
            try:
                cast |= {int(x["model_id"]) for x in json.load(open(os.path.join(sdir, f), encoding="utf-8")).get("cast", [])
                         if x.get("model_id")}
            except Exception:
                pass
    for r in rows:
        k = "drama" if r[0] in cast else ("presenter" if r[1] else "hands")
        c.execute("UPDATE models SET kind=? WHERE id=?", (k, r[0]))


def models(kind=None):
    """All models, or one kind: hands / presenter / drama."""
    with db() as c:
        rows = [dict(r) for r in c.execute("SELECT * FROM models ORDER BY id")]
    return [r for r in rows if not kind or r.get("kind") == kind]


def pages():
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM pages ORDER BY id")]


def get(kind, i):
    with db() as c:
        r = c.execute(f"SELECT * FROM {'models' if kind == 'model' else 'pages'} WHERE id=?", (i,)).fetchone()
        return dict(r) if r else None


def save(kind, row):
    """Insert (no id) or update; returns the id."""
    table, cols = ("models", MODEL_COLS) if kind == "model" else ("pages", PAGE_COLS)
    data = {k: row[k] for k in cols if k in row and k not in ("id", "created")}
    if not (data.get("name") or "").strip():
        raise ValueError("ใส่ชื่อก่อน")
    if kind == "model" and not (data.get("look") or "").strip():
        raise ValueError("ใส่รายละเอียดหน้าตา/การแต่งตัว (ภาษาอังกฤษ)")
    if kind == "model" and not data.get("kind") and not row.get("id"):
        data["kind"] = "presenter" if data.get("face") else "hands"
    if kind == "page" and not (data.get("fb_name") or "").strip():
        data["fb_name"] = data["name"]
    c = db()
    if row.get("id"):
        c.execute(f"UPDATE {table} SET " + ", ".join(f"{k}=?" for k in data) + " WHERE id=?", [*data.values(), row["id"]])
        i = int(row["id"])
    else:
        data["created"] = time.time()
        i = c.execute(f"INSERT INTO {table} (" + ", ".join(data) + ") VALUES (" + ",".join("?" * len(data)) + ")",
                      list(data.values())).lastrowid
    c.commit()
    c.close()
    return i


def delete(kind, i):
    c = db()
    c.execute(f"DELETE FROM {'models' if kind == 'model' else 'pages'} WHERE id=?", (i,))
    c.commit()
    c.close()


def shot_text(shot, model):
    """Apply a model to one meta.ai shot prompt. Hands-only models keep the old wording; face models drop the
    "no faces" rule and ask for the same presenter on camera."""
    shot = shot.rstrip(". ")
    if not model:
        return shot
    if model.get("face"):
        for s in (", no faces", " no faces", "no faces,", "No faces", "no faces"):
            shot = shot.replace(s, "")
        # The script writer sometimes calls the presenter a woman when the model is a man (or the reverse):
        # meta.ai then got a woman in the text with a man's photo and failed with "Something went wrong" (5 Dec 2026).
        look = (model.get("look") or "").lower()
        if re.search(r"\bman\b", look) and not re.search(r"\bwoman\b", look):
            shot = re.sub(r"\b(young )?(Thai )?(woman|girl|lady|female)\b", "Thai man", shot, flags=re.I)
            shot = re.sub(r"\b(she|her|hers|herself)\b", lambda m: {"she": "he", "her": "his", "hers": "his",
                          "herself": "himself"}[m.group(1).lower()], shot, flags=re.I)
        elif re.search(r"\bwoman\b", look):
            shot = re.sub(r"\b(young )?(Thai )?(man|guy|male)\b", "Thai woman", shot, flags=re.I)
        return (shot.rstrip(" ,.") + f". The presenter appears on camera with their face clearly visible: {model['look']}."
                " Same face, hair, outfit and accessories in every shot, natural friendly expression")
    return (shot + f". The person is always the same: {model['look']}."
            " Keep their hands, skin tone, nails, accessories and sleeves identical in every shot")


def set_photo(i, data, ext):
    """Store a model's reference photo as models/<id>.jpg (any image type in, JPEG out for meta.ai)."""
    os.makedirs(PHOTOS, exist_ok=True)
    tmp = os.path.join(PHOTOS, f"{i}_upload{ext}")
    open(tmp, "wb").write(data)
    out = os.path.join(PHOTOS, f"{i}.jpg")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-vf", "scale='min(1080,iw)':-2", "-q:v", "3", out],
                   check=True)
    os.remove(tmp)
    save("model", {**get("model", i), "photo": f"{i}.jpg"})
    return f"{i}.jpg"


def photo_path(model):
    p = model and model.get("photo") and os.path.join(PHOTOS, model["photo"])
    return p if p and os.path.exists(p) else None
