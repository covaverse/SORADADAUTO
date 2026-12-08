"""The genres of story engine v2, one JSON file each in studio/story/genres/. Series made before v2 keep their old
genre keys; OLD maps them onto this set."""
import json, os

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "genres")
GROUPS = ("จีน", "ไทย", "เกาหลี", "อื่นๆ")
OLD = {"thai": "th_drama", "thai_soap": "th_drama", "korean": "kr_romance", "wuxia": "cn_xianxia",
       "thai_horror": "th_horror"}
_cache = {}


def _load_all():
    if not _cache:
        for fn in sorted(os.listdir(DIR)):
            if fn.endswith(".json"):
                with open(os.path.join(DIR, fn), encoding="utf-8") as f:
                    g = json.load(f)
                _cache[g["id"]] = g
    return _cache


def all_genres():
    gs = list(_load_all().values())
    return sorted(gs, key=lambda g: (GROUPS.index(g["group"]) if g["group"] in GROUPS else 9, g["label"]))


def get(gid):
    gs = _load_all()
    gid = OLD.get(gid, gid)
    if gid not in gs:
        raise KeyError(gid)
    return gs[gid]


def voice_for(g, role, gender=""):
    """An English voice line for a character, from the genre's voices by what the role says."""
    v = g.get("voices") or {}
    r = role or ""
    if any(k in r for k in ("เด็ก", "ลูกชาย", "ลูกสาว", "ขวบ")) and v.get("child"):
        return v["child"]
    if any(k in r for k in ("อาจารย์", "แม่ยาย", "แม่สามี", "แม่เลี้ยง", "ยาย", "ตา", "พ่อ", "แม่", "คุณนาย", "ผู้อาวุโส")):
        if v.get("elder"):
            return v["elder"]
    if any(k in r for k in ("ร้าย", "ทรยศ", "ตัวปลอม", "คู่แข่ง", "เจ้าเล่ห์")):
        key = "villain_f" if gender == "f" or any(k in r for k in ("หญิง", "นาง", "น้องสาว", "สนม", "ฮองเฮา", "ตัวปลอม")) else "villain_m"
        if v.get(key):
            return v[key]
    if gender == "f" or any(k in r for k in ("นางเอก", "หญิง", "ภรรยา", "แม่", "สาว")):
        return v.get("lead_f") or v.get("default") or "natural voice"
    if gender == "m" or any(k in r for k in ("พระเอก", "ชาย", "อ๋อง", "ประธาน", "ฮ่องเต้", "หมอ")):
        return v.get("lead_m") or v.get("default") or "natural voice"
    return v.get("default") or "natural voice, clear Thai diction"
