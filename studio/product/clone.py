"""Clone: make other products exactly the way a clip that did well was made — the same story angle, length,
headline style, presenter, voice, tone and look — as a new batch. This makes new clips, so it uses meta.ai quota
like any batch; it is only ever started by the owner's click."""
from .. import g


def plan(bid, idx, look=None):
    """The settings and per-item style a clone batch gets (nothing is created)."""
    import auto
    b = auto.load(bid)
    idx = int(idx)
    if not 0 <= idx < len(b["items"]):
        raise ValueError("ไม่พบคลิปต้นแบบ")
    it = b["items"][idx]
    if it.get("status") != "เสร็จ":
        raise ValueError("คลิปต้นแบบยังทำไม่เสร็จ")
    settings = dict(b.get("settings") or {})
    if look:
        settings["look"] = look
    settings["clone_of"] = {"batch": bid, "idx": idx, "title": (it.get("title") or "")[:60]}
    st = it.get("st") if isinstance(it.get("st"), dict) else {}
    return settings, dict(st), it.get("angle")


def clone(bid, idx, product_ids, look=None, start=True):
    """A new batch of product_ids (stock ids) made like clip idx of batch bid. Returns (batch id, task id)."""
    import auto, catalog
    ids = [str(x) for x in (product_ids or []) if str(x).strip()]
    if not ids:
        raise ValueError("เลือกสินค้าที่จะทำก่อน")
    if len(ids) > 20:
        raise ValueError("ทำได้ครั้งละไม่เกิน 20 สินค้า")
    settings, st, angle = plan(bid, idx, look)
    src = auto.load(bid)["items"][int(idx)]
    nb = catalog.to_batch(ids, settings, f"Clone · {(src.get('title') or '')[:28]}")
    for x in nb["items"]:
        if st:
            x["st"] = dict(st)
        if angle:
            x["angle"] = angle
    auto.save(nb)
    tid = None
    q = g("_queue")
    if start and q:
        tid = q("batch", {"id": nb["id"]})
    return nb["id"], tid
