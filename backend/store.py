import hashlib
import json
import os
import time

from sqlalchemy import (
    Column,
    Float,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    select,
)
from sqlalchemy.dialects.mysql import LONGTEXT

db = create_engine(
    os.getenv("DATABASE_URL", "sqlite:///paperthread.sqlite"), pool_pre_ping=True
)
schema = MetaData()
records = Table(
    "pt_records",
    schema,
    Column("kind", String(24), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("updated", Float(53)),
    Column("payload", Text().with_variant(LONGTEXT(), "mysql")),
    mysql_charset="utf8mb4",
)


def key(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def save(kind, id, value):
    with db.begin() as con:
        data = dict(updated=time.time(), payload=json.dumps(value, ensure_ascii=False))
        if not con.execute(
            records.update()
            .where(records.c.kind == kind, records.c.id == id)
            .values(**data)
        ).rowcount:
            con.execute(records.insert().values(kind=kind, id=id, **data))


def read(kind, id, ttl=None):
    with db.connect() as con:
        row = con.execute(
            select(records).where(records.c.kind == kind, records.c.id == id)
        ).first()
        if row and (not ttl or time.time() - row.updated < ttl):
            return json.loads(row.payload)


STATUS_OPTIONS = ("未读", "在读", "已读")
META_DEFAULTS = {
    "title_zh": "",
    "category": "",
    "tags": [],
    "status": "未读",
    "importance": 0,
    "note": "",
    "progress": 0,
    "group": "",
    "pinned": False,
    "read_seconds": 0,
    "last_hb": 0.0,
}


def _title_of(raw):
    if isinstance(raw, str):
        return raw
    if isinstance(raw, dict):
        return str(raw.get("title") or "")
    return ""


def meta_fields(raw, base=None):
    """Normalize library metadata from legacy string or dict payloads."""
    data = dict(META_DEFAULTS)
    data["tags"] = []
    if base:
        data.update({k: base[k] for k in META_DEFAULTS if k in base})
    if isinstance(raw, dict):
        for k in META_DEFAULTS:
            if raw.get(k) is not None:
                data[k] = raw[k]
    raw_tags = data.get("tags")
    tags = []
    if isinstance(raw_tags, list):
        for t in raw_tags:
            if isinstance(t, dict) and str(t.get("name") or "").strip():
                tags.append({
                    "name": str(t["name"]).strip()[:24],
                    "color": str(t.get("color") or "#08776f"),
                })
            elif isinstance(t, str) and t.strip():
                tags.append({"name": t.strip()[:24], "color": "#08776f"})
    data["tags"] = tags
    data["status"] = data["status"] if data.get("status") in STATUS_OPTIONS else "未读"
    try:
        data["importance"] = max(0, min(5, int(data.get("importance") or 0)))
        data["progress"] = max(0, min(100, int(data.get("progress") or 0)))
    except (TypeError, ValueError):
        data["importance"], data["progress"] = 0, 0
    data["title_zh"] = str(data.get("title_zh") or "")
    data["category"] = str(data.get("category") or "")
    data["note"] = str(data.get("note") or "")
    data["group"] = str(data.get("group") or "").strip()[:30]
    data["pinned"] = bool(data.get("pinned"))
    try:
        data["read_seconds"] = max(0, min(10_000_000, int(data.get("read_seconds") or 0)))
    except (TypeError, ValueError):
        data["read_seconds"] = 0
    try:
        data["last_hb"] = max(0.0, float(data.get("last_hb") or 0.0))
    except (TypeError, ValueError):
        data["last_hb"] = 0.0
    return data


def target_read_seconds(root):
    """Estimate total focused reading time (seconds) from local paper length."""
    chunks = (root or {}).get("chunks") or []
    pages = [c.get("page") or 0 for c in chunks if isinstance(c, dict)]
    max_page = max(pages, default=0)
    chars = sum(len(c.get("text") or "") for c in chunks if isinstance(c, dict))
    if max_page:
        minutes = max(6.0, min(120.0, max_page * 2.2))
    elif chars:
        minutes = max(6.0, min(120.0, chars / 900.0))
    else:
        minutes = 25.0
    return int(minutes * 60)


def auto_progress(meta, root):
    """Compute automatic reading progress from effective reading time and status."""
    status = meta.get("status") or "未读"
    if status == "已读":
        return 100
    if status == "未读":
        return 0
    sec = int(meta.get("read_seconds") or 0)
    if sec <= 0:
        return max(0, min(95, int(meta.get("progress") or 0)))
    target = max(60, target_read_seconds(root))
    return max(1, min(95, round(sec / target * 100)))


def _default_category(root):
    venue = str((root or {}).get("venue") or "").lower()
    if (root or {}).get("arxiv") and not venue:
        return "预印本"
    if any(k in venue for k in ("conf", "proceedings", "neurips", "icml", "iclr", "cvpr", "acl", "aaai")):
        return "会议论文"
    return "期刊文章"


def _timestamps(raw, fallback):
    if isinstance(raw, dict):
        created = raw.get("created_at")
        read_at = raw.get("read_at")
        try:
            created = float(created) if created else float(fallback)
        except (TypeError, ValueError):
            created = float(fallback)
        try:
            read_at = float(read_at) if read_at else float(fallback)
        except (TypeError, ValueError):
            read_at = float(fallback)
        return created, read_at
    ts = float(fallback or time.time())
    return ts, ts


def record_reading(id, title, touch=True):
    """Record a reading-history open without wiping user tags/notes/status."""
    now = time.time()
    raw = read("reading", id)
    created, prev_read = _timestamps(raw, now)
    payload = meta_fields(raw)
    payload.update(
        title=title or _title_of(raw),
        created_at=created,
        read_at=now if touch else prev_read,
    )
    save("reading", id, payload)
    return payload


def save_library_meta(id, fields, create_saved=False):
    """Update metadata on saved/reading rows, keeping both views consistent."""
    now = time.time()
    with db.connect() as con:
        srow = con.execute(
            select(records.c.payload, records.c.updated).where(
                records.c.kind == "saved", records.c.id == id
            )
        ).first()
        rrow = con.execute(
            select(records.c.payload, records.c.updated).where(
                records.c.kind == "reading", records.c.id == id
            )
        ).first()
    sraw = json.loads(srow[0]) if srow else None
    rraw = json.loads(rrow[0]) if rrow else None
    merged = meta_fields(sraw, meta_fields(rraw))
    clean = meta_fields({**merged, **fields})
    parsed = read("parsed", id) or {}
    root = parsed.get("root") or {}
    fallback_title = root.get("title") or ""

    if srow or create_saved:
        s_created, _ = _timestamps(sraw, now)
        last_open = rraw if isinstance(rraw, dict) else sraw
        s_payload = dict(clean, title=_title_of(sraw) or _title_of(rraw) or fallback_title,
                         created_at=s_created,
                         read_at=last_open.get("read_at") if isinstance(last_open, dict) else None)
        save("saved", id, s_payload)
    if rrow:
        r_created, r_read = _timestamps(rraw, now)
        r_payload = dict(clean, title=_title_of(rraw) or _title_of(sraw) or fallback_title,
                         created_at=r_created, read_at=r_read)
        save("reading", id, r_payload)


def reading_items(saved=False):
    kind = "saved" if saved else "reading"
    with db.connect() as con:
        rows = con.execute(
            select(records.c.id, records.c.updated, records.c.payload).where(
                records.c.kind == kind
            )
        ).all()
        saved_rows = con.execute(
            select(records.c.id, records.c.updated, records.c.payload).where(
                records.c.kind == "saved"
            )
        ).all()
    saved_map = {r[0]: (json.loads(r[2]), r[1]) for r in saved_rows}
    ids = [r[0] for r in rows]
    parsed_map = {}
    if ids:
        with db.connect() as con:
            prows = con.execute(
                select(records.c.id, records.c.payload).where(
                    records.c.kind == "parsed", records.c.id.in_(ids)
                )
            ).all()
        for pid, ppayload in prows:
            try:
                parsed_map[pid] = (json.loads(ppayload).get("root") or {})
            except Exception:
                pass

    items = []
    for id, updated, payload_str in rows:
        raw = json.loads(payload_str)
        s_entry = saved_map.get(id)
        sraw, supdated = s_entry if s_entry else (None, None)
        base = meta_fields(raw)
        meta = meta_fields(sraw, base) if sraw is not None else base
        created, r_read = _timestamps(raw, updated)
        s_created = _timestamps(sraw, supdated or created)[0] if sraw is not None else created
        root = parsed_map.get(id) or {}
        title = _title_of(raw) or _title_of(sraw) or root.get("title") or "未命名文献"
        cat = meta["category"] or _default_category(root)
        items.append(dict(
            id=id,
            title=title,
            title_zh=meta["title_zh"],
            category=cat,
            tags=meta["tags"],
            status=meta["status"],
            importance=meta["importance"],
            note=meta["note"],
            progress=auto_progress(meta, root),
            read_seconds=meta["read_seconds"],
            group=meta["group"],
            pinned=meta["pinned"],
            read_at=raw.get("read_at") if saved and isinstance(raw, dict) else r_read,
            created_at=s_created if saved else _timestamps(raw, updated)[0],
            saved=s_entry is not None,
            venue=root.get("venue") or "",
            year=root.get("year") or "",
            authors=(root.get("authors") or [])[:3],
            doi=root.get("doi") or "",
            arxiv=root.get("arxiv") or "",
        ))
    items.sort(key=(lambda x: x["created_at"]) if saved else (lambda x: x["read_at"]), reverse=True)
    return items


GROUP_LIST_ID = "all"


def get_groups():
    data = read("group_list", GROUP_LIST_ID)
    raw = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        return []
    seen, out = set(), []
    for g in raw:
        name = str(g or "").strip()[:30]
        if name and name != "所有" and name not in seen:
            seen.add(name)
            out.append(name)
    return out


def save_groups(groups):
    clean = list(groups)
    save("group_list", GROUP_LIST_ID, {"groups": clean})
    return clean


def add_reading_time(id, seconds):
    """Add effective active reading seconds and return updated auto progress."""
    now = time.time()
    rraw, sraw = read("reading", id), read("saved", id)
    root = (read("parsed", id) or {}).get("root") or {}
    meta = meta_fields(sraw, meta_fields(rraw))
    last_hb = float(meta.get("last_hb") or 0)
    allowed = max(0, min(int(seconds), 120))
    if last_hb:
        allowed = min(allowed, max(0, int(now - last_hb) + 5))
    prev_sec = int(meta.get("read_seconds") or 0)
    if prev_sec == 0 and int(meta.get("progress") or 0) > 0 and meta["status"] != "未读":
        prev_sec = int(target_read_seconds(root) * int(meta["progress"]) / 100)
    sec = prev_sec + allowed
    status = meta["status"]
    if status == "未读" and sec > 0:
        status = "在读"
    m = {**meta, "read_seconds": sec, "status": status}
    prog = auto_progress(m, root)
    fields = {"read_seconds": sec, "last_hb": now, "status": status, "progress": prog}
    save_library_meta(id, fields, create_saved=False)
    return {"progress": prog, "status": status, "read_seconds": sec}


def reassign_group(old, new):
    """Move saved papers from group `old` to `new` (empty string clears group)."""
    with db.connect() as con:
        rows = con.execute(
            select(records.c.id, records.c.payload).where(
                records.c.kind == "saved"
            )
        ).all()
    count = 0
    for rid, payload_str in rows:
        try:
            raw = json.loads(payload_str)
        except Exception:
            continue
        if isinstance(raw, dict) and str(raw.get("group") or "") == old:
            save_library_meta(rid, {"group": new})
            count += 1
    return count
