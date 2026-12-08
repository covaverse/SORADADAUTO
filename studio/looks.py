"""Looks: edit styles as JSON (studio/looks/*.json). A look may extend another; its keys are merged over the
parent's, and null switches a part off (e.g. "cards": {"title": null})."""
import json, os

from . import previews

HERE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(HERE, "looks")


def _merge(base, over):
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            out[k] = _merge(base[k], v)
        else:
            out[k] = v
    return out


def raw(lid):
    p = os.path.join(DIR, f"{lid}.json")
    if not os.path.exists(p) or not lid.replace("_", "").isalnum():
        raise KeyError(lid)
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def load(lid):
    own = raw(lid)
    lk = own
    seen = {lid}
    while lk.get("extends"):
        parent = lk["extends"]
        if parent in seen:
            break
        seen.add(parent)
        base = raw(parent)
        lk = _merge(base, {k: v for k, v in lk.items() if k != "extends"}) | {"extends": base.get("extends")}
    lk["id"] = lid
    lk["hidden"] = bool(own.get("hidden"))  # a hidden base look must not hide the looks built on it
    return lk


def all_looks(kind=None):
    out = []
    for f in sorted(os.listdir(DIR)):
        if f.endswith(".json"):
            try:
                lk = load(f[:-5])
            except Exception:
                continue
            if lk.get("hidden") or (kind and lk.get("kind") != kind):
                continue
            out.append({"id": lk["id"], "kind": lk.get("kind"), "label": lk.get("label"), "desc": lk.get("desc", ""),
                        "variant": lk.get("variant"), "theme": lk.get("theme", {}), "preview": previews.has(lk["id"])})
    return out


# genre (old drama.GENRES keys and story-engine genres) -> default look
GENRE_LOOK = {"thai": "drama_lakorn", "thai_soap": "drama_lakorn", "korean": "drama_kdrama", "wuxia": "drama_palace",
              "thai_horror": "drama_horror", "cn_rebirth": "drama_palace", "cn_ceo": "drama_cn_power",
              "cn_wargod": "drama_cn_power", "cn_heiress": "drama_cn_power", "cn_palace": "drama_palace",
              "cn_transmigration": "drama_palace", "cn_xianxia": "drama_palace", "cn_doctor": "drama_cn_power",
              "cn_cutebaby": "drama_comedy", "animal_comedy": "drama_comedy", "mystery": "drama_mystery",
              "comedy": "drama_comedy"}


def for_genre(genre, style=""):
    if genre in GENRE_LOOK:
        return GENRE_LOOK[genre]
    st = (style or "").lower()
    if "cat" in st or "animal" in st or "comedy" in st:
        return "drama_comedy"
    if "horror" in st:
        return "drama_horror"
    if "wuxia" in st or "ancient chin" in st or "palace" in st:
        return "drama_palace"
    return "drama_lakorn"
