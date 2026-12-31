import hashlib
import json
import os
import re
import time
import unicodedata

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
    "groups": [],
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
    # 旧记录只存 group，保留首组供旧客户端读取。
    groups = data["groups"] if isinstance(data["groups"], list) else []
    data["groups"] = list(dict.fromkeys(groups or ([data["group"]] if data["group"] else [])))
    data["group"] = next(iter(data["groups"]), "")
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


def _norm_title(s):
    s = (s or "").replace("×", "x")
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())


def same_paper_entry(root_a, title_a, root_b, title_b):
    """判断两条文献记录是否指向同一篇论文（优先比稳定标识，其次比规范化标题）。"""
    ra = root_a if isinstance(root_a, dict) else {}
    rb = root_b if isinstance(root_b, dict) else {}
    shared = []
    for k in ("doi", "arxiv", "openalex", "s2"):
        va = str(ra.get(k) or "").strip().casefold()
        vb = str(rb.get(k) or "").strip().casefold()
        if va and vb:
            if va != vb:
                return False
            shared.append(k)
    if shared:
        return True
    na = _norm_title(title_a or ra.get("title") or "")
    nb = _norm_title(title_b or rb.get("title") or "")
    return len(na) >= 4 and na == nb


def record_reading(id, title, touch=True):
    """Record a reading-history open without wiping user tags/notes/status, deduplicating same paper."""
    now = time.time()
    raw = read("reading", id)
    created, prev_read = _timestamps(raw, now)
    payload = meta_fields(raw)
    cur_title = title or _title_of(raw)
    cur_root = (read("parsed", id) or {}).get("root") or {}

    if touch:
        with db.begin() as con:
            others = con.execute(
                select(records.c.id, records.c.payload).where(
                    records.c.kind == "reading", records.c.id != id
                )
            ).all()
            if others:
                other_ids = [o[0] for o in others]
                prows = con.execute(
                    select(records.c.id, records.c.payload).where(
                        records.c.kind == "parsed", records.c.id.in_(other_ids)
                    )
                ).all()
                pmap = {}
                for pid, pp in prows:
                    try:
                        pmap[pid] = (json.loads(pp).get("root") or {})
                    except Exception:
                        pass
                dup_ids = []
                for oid, opayload in others:
                    try:
                        oraw = json.loads(opayload)
                    except Exception:
                        continue
                    otitle = _title_of(oraw)
                    oroot = pmap.get(oid) or {}
                    if same_paper_entry(cur_root, cur_title, oroot, otitle):
                        ometa = meta_fields(oraw)
                        if ometa["read_seconds"] > payload["read_seconds"]:
                            payload["read_seconds"] = ometa["read_seconds"]
                        if not payload["note"] and ometa["note"]:
                            payload["note"] = ometa["note"]
                        if not payload["tags"] and ometa["tags"]:
                            payload["tags"] = ometa["tags"]
                        dup_ids.append(oid)
                if dup_ids:
                    con.execute(
                        records.delete().where(
                            records.c.kind == "reading", records.c.id.in_(dup_ids)
                        )
                    )

    payload.update(
        title=cur_title,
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
    if "group" in fields:
        fields = {**fields, "groups": [fields["group"]] if fields["group"] else []}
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
        reading_rows = con.execute(
            select(records.c.id, records.c.payload).where(
                records.c.kind == "reading"
            )
        ).all() if saved else []
    saved_map = {r[0]: (json.loads(r[2]), r[1]) for r in saved_rows}
    reading_map = {}
    for rid, rpayload in reading_rows:
        try:
            reading_map[rid] = json.loads(rpayload)
        except Exception:
            pass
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
        if saved:
            raw_r = raw.get("read_at") if isinstance(raw, dict) else None
            rrec = reading_map.get(id)
            rec_r = rrec.get("read_at") if isinstance(rrec, dict) else None
            read_at = max(float(raw_r or 0), float(rec_r or 0)) or None
        else:
            read_at = r_read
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
            groups=meta["groups"],
            pinned=meta["pinned"],
            read_at=read_at,
            created_at=s_created if saved else _timestamps(raw, updated)[0],
            saved=s_entry is not None,
            pdf_url=root.get("pdf") or "",
            oa=root.get("oa") or [],
            venue=root.get("venue") or "",
            year=root.get("year") or "",
            authors=root.get("authors") or [],
            doi=root.get("doi") or "",
            arxiv=root.get("arxiv") or "",
        ))
    if saved:
        # 默认按最近点击打开或加入时间倒序，点击旧文献后自动排到最前。
        items.sort(key=lambda x: max(float(x["read_at"] or 0), float(x["created_at"] or 0)), reverse=True)
    else:
        items.sort(key=lambda x: float(x["read_at"] or 0), reverse=True)
        deduped, dup_ids = [], []
        for item in items:
            if any(same_paper_entry(parsed_map.get(prev["id"]), prev["title"], parsed_map.get(item["id"]), item["title"]) for prev in deduped):
                dup_ids.append(item["id"])
            else:
                deduped.append(item)
        if dup_ids:
            with db.begin() as con:
                con.execute(records.delete().where(records.c.kind == "reading", records.c.id.in_(dup_ids)))
        items = deduped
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
    if prev_sec == 0 and int(meta.get("progress") or 0) > 0 and meta["status"] == "在读":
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


def group_tree():
    data = read("group_list", GROUP_LIST_ID) or {}
    return {"groups": get_groups(), "parents": data.get("parents", {})}


def update_members(con, change, ids=None):
    # 批量操作和层级变更同时更新书架与历史，避免移除后重新加入时出现已删分组。
    query = select(records.c.kind, records.c.id, records.c.payload).where(
        records.c.kind.in_(["saved", "reading"]))
    if ids is not None:
        query = query.where(records.c.id.in_(ids))
    rows = con.execute(query).all()
    if ids is not None and {rid for kind, rid, _ in rows if kind == "saved"} != set(ids):
        raise ValueError("部分文献已移出书架，请刷新后重试")
    for kind, rid, payload in rows:
        raw = json.loads(payload)
        if not isinstance(raw, dict):
            raw = {"title": raw}
        before = meta_fields(raw)["groups"]
        after = list(dict.fromkeys(change(before)))
        if after == before:
            continue
        raw.update(groups=after, group=next(iter(after), ""))
        con.execute(records.update().where(records.c.kind == kind, records.c.id == rid)
                    .values(payload=json.dumps(raw, ensure_ascii=False)))


def save_tree(groups, parents, old=None, new=None):
    tree = {"groups": groups, "parents": parents}
    with db.begin() as con:
        if old:
            update_members(con, lambda names: [new if g == old else g for g in names if g != old or new])
        where = (records.c.kind == "group_list", records.c.id == GROUP_LIST_ID)
        con.execute(records.delete().where(*where))
        con.execute(records.insert().values(kind="group_list", id=GROUP_LIST_ID,
                    updated=time.time(), payload=json.dumps(tree, ensure_ascii=False)))
    return tree if parents else {"groups": groups}
