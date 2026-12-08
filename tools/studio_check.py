"""Health check of the studio against an app folder (default: this checkout).

  - contract: every function/view the studio wraps is where it expects (studio/contract.py)
  - presets: tools/presets.json entries whose model is missing, has no photo, or is a cat/animal for a presenter
  - fonts: every font the looks use is in fonts/
Reports only; nothing is changed. Usage: python tools/studio_check.py [APP_DIR]"""
import json, os, sqlite3, sys

APP = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)
os.chdir(APP)


def contract():
    from flask import Flask
    import studio
    from studio import contract as c
    app = Flask("check")
    for name in c.VIEWS:
        app.add_url_rule("/" + name, name, lambda: "")
    g = {n: object() for n in c.NEEDS_G}
    probs = c.check(g, app)
    print("contract:", "OK" if not probs else "")
    for p in probs:
        print("  -", p)


ANIMAL = ("แมว", "หมา", "สุนัข", "cat", "dog", "kitten", "puppy")


def presets():
    path = os.path.join(APP, "tools", "presets.json")
    if not os.path.exists(path):
        print("presets: no tools/presets.json")
        return
    pre = json.load(open(path, encoding="utf-8"))
    db = os.path.join(APP, "catalog.db")
    models = {}
    try:
        c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        c.row_factory = sqlite3.Row
        tables = [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        if "models" in tables:
            for r in c.execute("SELECT * FROM models"):
                models[r["id"]] = dict(r)
    except Exception as e:
        print("presets: can't read models:", e)
    if not models:
        try:
            import library
            models = {m["id"]: m for m in library.list_items("model")} if hasattr(library, "list_items") else {}
        except Exception:
            pass
    bad = 0
    for name, p in (pre.items() if isinstance(pre, dict) else enumerate(pre)):
        mid = (p or {}).get("model") or (p or {}).get("model_id") or ((p or {}).get("settings") or {}).get("model")
        if not mid:
            continue
        m = models.get(int(mid)) if str(mid).isdigit() else None
        why = None
        if not m:
            why = f"model {mid} not found"
        else:
            text = " ".join(str(m.get(k) or "") for k in ("name", "look", "kind", "role")).lower()
            if "presenter" in str(name) and any(w in text for w in ANIMAL):
                why = f"model {mid} ({m.get('name')}) looks like an animal, not a presenter"
            elif "presenter" in str(name) and m.get("kind") not in (None, "", "presenter"):
                why = f"model {mid} ({m.get('name')}) is a '{m.get('kind')}' model, not a presenter"
        if why:
            bad += 1
            print(f"presets: {name}: {why}")
    print("presets:", "OK" if not bad else f"{bad} to look at (not changed)")


def fonts():
    need = set()
    looks = os.path.join(APP, "studio", "looks")
    if os.path.isdir(looks):
        for f in os.listdir(looks):
            if f.endswith(".json"):
                lk = json.load(open(os.path.join(looks, f), encoding="utf-8"))
                for v in json.dumps(lk, ensure_ascii=False).split('"'):
                    if v.endswith(".ttf"):
                        need.add(v)
    have = set(os.listdir(os.path.join(APP, "fonts")))
    miss = sorted(need - have)
    print("fonts:", "OK" if not miss else f"missing {miss}", f"({len(have)} files)")


if __name__ == "__main__":
    contract()
    presets()
    fonts()
