"""Words the studio draws on a product reel (headline, stickers, end card, subtitles of what meta.ai said) follow the
classic pipeline's hard rules: no prices or promotions, no health claims, no stage directions read aloud, no "got
the product" claims, never the "yellow cart". A rating or sales claim is drawn only when its numbers are in the
product's own data (shopee.json)."""
import re

YELLOW_CART = re.compile(r"ต(?:ระ|ะ)กร้า(?:สี)?เหลือง")
SOCIAL = re.compile(r"★|รีวิว|ขายแล้ว|ขายไป|ยอดขาย|คะแนน")
# used only when the app's own list (auto.BANNED) cannot be imported (tests, tools)
_FALLBACK = [(r"ราคา|บาท|ลดราคา|โปรโมชัน|ส่วนลด|ฟรีค่าส่ง", "พูดถึงราคา/โปร"),
             (r"รักษา|หายขาด|ลดน้ำหนัก|ผอม|ปลอดภัย 100|ดีต่อสุขภาพ|ลดปวด|ภูมิแพ้", "อ้างเรื่องสุขภาพ"),
             (r"(?i)\bpov\b|พีโอวี|speaking style|สไตล์การพูด", "คำกำกับฉากถูกอ่านออกเสียง"),
             (r"ได้รับของแล้ว|แกะกล่อง(?:แล้ว|มา)", "อ้างว่าได้ของจริง")]
THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
MULT = {"k": 1e3, "K": 1e3, "พัน": 1e3, "หมื่น": 1e4, "แสน": 1e5, "ล้าน": 1e6, "m": 1e6, "M": 1e6}


def banned():
    try:
        import auto
        return auto.BANNED
    except Exception:
        return _FALLBACK


def problems(text):
    """Why a piece of on-screen text may not be drawn ([] = fine)."""
    text = text or ""
    out = [why for pat, why in banned() if re.search(pat, text)]
    if YELLOW_CART.search(text):
        out.append("ตะกร้าเหลือง")
    return out


def numbers(text):
    """Numbers in a claim, with Thai/English multipliers: "★ 4.9 ขาย 10พัน+" -> [4.9, 10000.0]."""
    t = (text or "").translate(THAI_DIGITS).replace(",", "")
    out = []
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(พัน|หมื่น|แสน|ล้าน|[kKmM](?![a-zA-Z]))?", t):
        out.append(float(m.group(1)) * MULT.get(m.group(2) or "", 1.0))
    return out


def social_ok(text, shop):
    """A rating/review/sales claim may be drawn only if every number in it is backed by shopee.json."""
    if not SOCIAL.search(text or ""):
        return True
    shop = shop or {}
    rating = shop.get("rating")
    sold = shop.get("sold")
    reviews = shop.get("reviews")

    def num(x):
        try:
            return float(str(x).replace(",", "").replace("+", ""))
        except (TypeError, ValueError):
            return None
    rating, sold, reviews = num(rating), num(sold), num(reviews)
    says_sold = re.search(r"ขาย|ยอดขาย", text)
    says_reviews = "รีวิว" in text
    for n in numbers(text):
        if rating is not None and n <= 5 and abs(n - rating) < 0.051:
            continue
        if says_sold and sold is not None and n <= sold:
            continue
        if says_reviews and reviews is not None and n <= reviews:
            continue
        return False
    return True


def check(text, shop=None):
    """(ok, reasons) for one drawn text."""
    why = problems(text)
    if not social_ok(text, shop):
        why.append("ตัวเลขรีวิว/ยอดขายไม่ตรงกับข้อมูลสินค้า")
    return not why, why
