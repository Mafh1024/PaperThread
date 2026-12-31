import asyncio
import json
import os
import re
import shutil
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field, HttpUrl, TypeAdapter

from .chat import router as chat_router
from .analysis import analyze, deepseek_key
from .sources import Fetch, env_setting, reason, OpenAlexClient, alex
from .graph import identity
from .papers import LocalFallback, contexts
from .store import (
    STATUS_OPTIONS,
    add_reading_time,
    auto_progress,
    db,
    get_groups,
    key,
    meta_fields,
    read,
    reading_items,
    reassign_group,
    record_reading,
    records,
    save,
    save_groups,
    save_library_meta,
    schema,
    select,
)


@asynccontextmanager
async def lifespan(app):
    schema.create_all(db)
    # A single local worker owns all jobs. Mark interrupted jobs on restart.
    with db.connect() as con:
        ids = (
            con.execute(select(records.c.id).where(records.c.kind == "job"))
            .scalars()
            .all()
        )
    for id in ids:
        if read("job", id)["status"] in ("queued", "running"):
            save("job", id, dict(status="failed", message="服务重启，请重新提交"))
    app.state.queue = asyncio.Queue(maxsize=8)
    # 单请求连接 5s / 单次读写 12s 硬上限，避免慢响应长期占用连接与协程；外层阶段另有总预算兜底。
    async with httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=5.0)) as client:
        fetch = app.state.fetch = Fetch(client)

        pending = set()

        async def auto_analyze(id):
            try:
                await contributions(id)
            except Exception:
                # 生成失败不影响已完成的解析，详情页仍可手动重试。
                pass
            finally:
                save("ai_pending", id, False)

        async def worker():
            while True:
                id, args = await app.state.queue.get()

                def progress(message):
                    save("job", id, dict(status="running", message=message))

                try:
                    progress("提取正文和参考文献")
                    status = await analyze(id, *args, progress, fetch)
                    _, upload, _, _, online = args
                    if upload and online:
                        save("ai_pending", id, True)
                        analysis = asyncio.create_task(auto_analyze(id))
                        pending.add(analysis)
                        analysis.add_done_callback(pending.discard)
                    save("job", id, dict(status=status, message="分析完成"))
                except Exception as e:
                    save("job", id, dict(status="failed", message=reason(e)))
                finally:
                    app.state.queue.task_done()

        task = asyncio.create_task(worker())
        try:
            yield
        finally:
            task.cancel()
            for analysis in pending:
                analysis.cancel()
            await asyncio.gather(task, *pending, return_exceptions=True)


app = FastAPI(title="PaperThread", lifespan=lifespan)
app.include_router(chat_router)


@app.post("/api/jobs", status_code=202)
async def submit(
    file: UploadFile | None = File(None),
    query: str = Form("", max_length=500),
    links: str = Form("", max_length=2000),
    k: int = Form(6, ge=1, le=8),
    online: bool = Form(True),
):
    data = await file.read(25 * 1024**2 + 1) if file else None
    if file and (not data.startswith(b"%PDF") or len(data) > 25 * 1024**2):
        raise HTTPException(422, "请上传 25 MB 以内的 PDF")
    if not file and not (online and query.strip()):
        raise HTTPException(422, "请上传 PDF 或开启联网检索")
    try:
        urls = [str(TypeAdapter(HttpUrl).validate_python(x)) for x in links.split()]
    except ValueError:
        raise HTTPException(422, "请输入有效的 HTTP 或 HTTPS 链接")
    query = query.strip()
    try:
        root = LocalFallback.parse(data) if data else read("candidate", key(query), 86400)
    except Exception as e:
        raise HTTPException(422, reason(e)) from e
    if app.state.queue.full():
        raise HTTPException(503, "队列已满")
    id = uuid4().hex
    if data:
        save_local_pdf(id, data)
    if root:
        refs = root.pop("refs", [])
        save("parsed", id, dict(root=root, refs=refs))
        record_reading(id, root["title"])
        if data:
            save("online", id, online)
            save_library_meta(id, {}, create_saved=True)
    save("job", id, dict(status="queued", message="等待分析"))
    app.state.queue.put_nowait((id, (query, data, urls, k, online)))
    return {"id": id}


@app.post("/api/jobs/{id}/retry", status_code=202)
async def retry(id: str):
    if status(id)["status"] != "partial":
        raise HTTPException(409, "仅可重新获取部分完成的任务")
    if app.state.queue.full():
        raise HTTPException(503, "队列已满")
    # 新任务沿用原题录与已取得的摘要、全文，保留原报告供核对。
    parsed = read("parsed", id)
    count = len(read("report", id)["cards"]) or 6
    new_id = uuid4().hex
    old_pdf = local_pdf_path(id)
    if old_pdf and old_pdf.is_file():
        save_local_pdf(new_id, old_pdf.read_bytes())
    save("parsed", new_id, parsed)
    record_reading(new_id, parsed["root"]["title"])
    save("job", new_id, dict(status="queued", message="等待补全"))
    app.state.queue.put_nowait((new_id, ("", None, [], count, True)))
    return {"id": new_id}


@app.get("/api/jobs/{id}")
def status(id: str):
    row = read("job", id)
    if not row:
        raise HTTPException(404, "任务不存在")
    return row


@app.get("/api/jobs/{id}/{kind}")
def result(id: str, kind: str):
    if kind not in ("graph", "report", "parsed"):
        raise HTTPException(404)
    if status(id)["status"] not in ("done", "partial"):
        raise HTTPException(409, "任务尚未完成")
    return read(kind, id)


@app.get("/api/search")
async def lookup(q: str, topic: bool = False):
    from .search import search

    if not q.strip() or len(q) > 500:
        raise HTTPException(422, "请检查检索词")
    return await search(app.state.fetch, q, topic)


@app.get("/api/reading")
def reading(saved: bool = False):
    return reading_items(saved)


class TagItem(BaseModel):
    name: str = Field(..., min_length=1, max_length=24)
    color: str = "#08776f"


class LibraryMetaUpdate(BaseModel):
    title_zh: str | None = Field(None, max_length=500)
    category: str | None = Field(None, max_length=40)
    tags: list[TagItem] | None = None
    status: str | None = None
    importance: int | None = Field(None, ge=0, le=5)
    note: str | None = Field(None, max_length=5000)
    group: str | None = Field(None, max_length=30)
    pinned: bool | None = None


def _clean_fields(body: LibraryMetaUpdate):
    fields = body.model_dump(exclude_none=True)
    if "status" in fields and fields["status"] not in STATUS_OPTIONS:
        raise HTTPException(422, "阅读状态只能是未读、在读或已读")
    if "group" in fields:
        fields["group"] = fields["group"].strip()
        if fields["group"] and fields["group"] not in get_groups():
            raise HTTPException(422, "目标分组不存在，请先创建分组")
    if "category" in fields:
        fields["category"] = fields["category"].strip() or "期刊文章"
    if "title_zh" in fields:
        fields["title_zh"] = fields["title_zh"].strip()
    if "tags" in fields:
        seen, tags = set(), []
        for t in fields["tags"][:30]:
            name = t["name"].strip()
            if not name or name in seen:
                continue
            color = t["color"]
            if not re.fullmatch(r"#[0-9a-fA-F]{6}", color or ""):
                color = "#08776f"
            seen.add(name)
            tags.append({"name": name, "color": color})
        fields["tags"] = tags
    return fields


@app.patch("/api/library/{id}")
def update_library_meta(id: str, body: LibraryMetaUpdate):
    fields = _clean_fields(body)
    sraw, rraw = read("saved", id), read("reading", id)
    if sraw is None and rraw is None:
        raise HTTPException(404, "论文记录不存在")
    meta = meta_fields(sraw, meta_fields(rraw))
    root = (read("parsed", id) or {}).get("root") or {}
    if fields.get("status") == "已读":
        fields["progress"] = 100
    elif fields.get("status") == "未读":
        fields["progress"], fields["read_seconds"] = 0, 0
    save_library_meta(id, fields)
    merged = meta_fields({**meta, **fields})
    return {"ok": True, "progress": auto_progress(merged, root), "status": merged["status"]}


class GroupCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=30)


class GroupRename(BaseModel):
    old: str = Field(..., min_length=1, max_length=30)
    name: str = Field(..., min_length=1, max_length=30)


def _check_group_name(raw_name: str) -> str:
    name = raw_name.strip()
    if not name or name == "所有":
        raise HTTPException(422, "分组名不能为空，也不能使用保留名「所有」")
    return name


@app.get("/api/groups")
def list_groups():
    return {"groups": get_groups()}


@app.post("/api/groups")
def create_group(body: GroupCreate):
    name = _check_group_name(body.name)
    groups = get_groups()
    if name in groups:
        raise HTTPException(422, "该分组已存在")
    if len(groups) >= 50:
        raise HTTPException(422, "分组数量最多 50 个")
    return {"groups": save_groups(groups + [name])}


@app.patch("/api/groups")
def rename_group(body: GroupRename):
    groups = get_groups()
    if body.old not in groups:
        raise HTTPException(404, "要重命名的分组不存在")
    name = _check_group_name(body.name)
    if name != body.old and name in groups:
        raise HTTPException(422, "该分组名称已被使用")
    if name != body.old:
        groups = [name if g == body.old else g for g in groups]
        save_groups(groups)
        reassign_group(body.old, name)
    return {"groups": groups}


@app.delete("/api/groups")
def delete_group(name: str):
    groups = get_groups()
    if name not in groups:
        raise HTTPException(404, "要删除的分组不存在")
    save_groups([g for g in groups if g != name])
    # Papers stay in "所有" (and keep their saved status), only lose this group tag.
    reassign_group(name, "")
    return {"groups": get_groups()}


@app.post("/api/reading/{id}/open")
def open_reading(id: str):
    raw = read("reading", id)
    sraw = read("saved", id)
    parsed = read("parsed", id) or {}
    root = parsed.get("root") or {}
    title = (raw.get("title") if isinstance(raw, dict) else raw) or root.get("title") or ""
    if not title and raw is None:
        raise HTTPException(404, "论文记录不存在")
    row = record_reading(id, title)
    meta = meta_fields(sraw, meta_fields(row))
    status = meta["status"]
    fields = {}
    if status == "未读":
        status = "在读"
        fields["status"] = status
    prog = auto_progress({**meta, "status": status}, root)
    fields["progress"] = prog
    save_library_meta(id, fields, create_saved=False)
    return {"ok": True, "read_at": row["read_at"], "progress": prog, "status": status}


class ReadingProgressIn(BaseModel):
    seconds: int = Field(..., ge=1, le=120)


@app.post("/api/reading/{id}/progress")
def report_reading_progress(id: str, body: ReadingProgressIn):
    if read("reading", id) is None and read("saved", id) is None:
        raise HTTPException(404, "论文记录不存在")
    return {"ok": True, **add_reading_time(id, body.seconds)}


@app.delete("/api/reading")
def clear_reading():
    with db.begin() as con:
        res = con.execute(records.delete().where(records.c.kind == "reading"))
    return {"removed": res.rowcount}


@app.delete("/api/reading/{id}")
def delete_reading(id: str):
    with db.begin() as con:
        con.execute(
            records.delete().where(records.c.kind == "reading", records.c.id == id)
        )
    return {"removed": id}


class TranslateRequest(BaseModel):
    ids: list[str] = Field(..., min_length=1, max_length=30)


@app.post("/api/library/translate")
async def translate_titles(req: TranslateRequest):
    key_val = deepseek_key()
    if not key_val:
        raise HTTPException(503, "未配置 DeepSeek 密钥，请在译文标题列手动输入")

    # Collect English titles from saved/reading payloads.
    titles = {}
    with db.connect() as con:
        for kind in ("saved", "reading"):
            rows = con.execute(
                select(records.c.id, records.c.payload).where(
                    records.c.kind == kind, records.c.id.in_(req.ids)
                )
            ).all()
            for rid, pstr in rows:
                raw = json.loads(pstr)
                t = raw if isinstance(raw, str) else (raw or {}).get("title", "")
                if rid in req.ids and t and not meta_fields(raw)["title_zh"]:
                    titles[rid] = t
    if not titles:
        return {"items": {}}

    payload = {str(i): t for i, t in enumerate(titles.values())}
    url = env_setting("DEEPSEEK_URL") or "https://api.deepseek.com/chat/completions"
    model = env_setting("DEEPSEEK_MODEL") or "deepseek-chat"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(25.0, connect=6.0)) as client:
            resp = await client.post(
                url,
                headers={"Authorization": "Bearer " + key_val},
                json=dict(
                    model=model,
                    temperature=0,
                    max_tokens=2000,
                    response_format={"type": "json_object"},
                    messages=[
                        dict(role="system", content='将英文论文标题翻译成地道、符合中文学术惯例的中文标题（优先采用学界通行译名），保留广为人知的模型名缩写（如 BERT、Transformer、GPT、BERT 等不必译出）。只输出 JSON：{"items": {"编号": "中文标题"}}'),
                        dict(role="user", content=json.dumps(payload, ensure_ascii=False)),
                    ],
                ),
            )
            resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        parsed = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip()))
        mapping = parsed.get("items") or parsed
    except Exception as exc:
        raise HTTPException(502, "译文生成失败，请稍后重试或直接手动填写") from exc

    result = {}
    for i, rid in enumerate(titles):
        zh = str(mapping.get(str(i), "")).strip()
        if zh:
            save_library_meta(rid, {"title_zh": zh})
            result[rid] = zh
    return {"items": result}


@app.get("/api/paper/{id}")
def paper(id: str):
    parsed = read("parsed", id)
    if not parsed:
        status(id)
        raise HTTPException(409, "正在读取题录")
    p = parsed["root"]

    def summary(x):
        return {
            k: x.get(k)
            for k in (
                "title",
                "year",
                "authors",
                "urls",
                "doi",
                "arxiv",
                "openalex",
                "s2",
                "pdf",
                "oa",
                "cited",
                "date",
                "venue",
                "keywords",
                "keyword_source",
            )
        }

    abstract = " ".join(
        c["text"] for c in p.get("chunks", []) if c["section"] in ("abstract", "摘要")
    )
    if p.get("abstract"):
        abstract = p["abstract"]
    institutions = list(
        dict.fromkeys(
            i["display_name"]
            for a in p.get("affiliations", [])
            for i in a.get("institutions", [])
            if i.get("display_name")
        )
    )
    refs = sorted(parsed["refs"], key=lambda x: (x.get("numbers") or [99999])[0])
    report = read("report", id) or {}

    def reference(x):
        hits = x.get("contexts")
        if hits is None or any("intent" not in h for h in hits):
            hits = contexts(p, x)
        return dict(**summary(x), node=identity(x), numbers=x.get("numbers", []),
                    contexts=hits, abstract=x.get("abstract"))

    references = [reference(x) for x in refs]
    claims = report.get("claims", [])
    # 同句书目按原编号关联，避免把模型的重点卡片序号当成原文编号。
    for claim in claims:
        claim["related"] = [
            i for i, x in enumerate(references)
            if any(h["page"] == claim["page"] and claim["text"].strip() in h["text"]
                   for h in x["contexts"])
        ]
    return dict(
        **summary(p),
        saved=read("saved", id) is not None,
        has_local_pdf=bool(local_pdf_path(id) and local_pdf_path(id).is_file()),  # noqa: E501
        claims=claims,
        online=read("online", id) is not False,
        ai_pending=bool(read("ai_pending", id, 180)),
        contributions=read("contributions", id) or [],
        synthesis=report.get("synthesis"),
        card_titles=[c["title"] for c in report.get("cards", [])],
        abstract=abstract,
        institutions=institutions,
        refs=references,
    )


def pdf_dir() -> Path:
    """本地用户上传 PDF 原件目录：桌面版与 SQLite 同在 userData/pdfs，可用 PT_PDF_DIR 覆盖。"""
    custom = os.getenv("PT_PDF_DIR")
    if custom:
        base = Path(custom)
    elif db.url.get_backend_name() == "sqlite" and db.url.database:
        base = Path(db.url.database).resolve().parent / "pdfs"
    else:
        base = Path.cwd() / "pdfs"
    base.mkdir(parents=True, exist_ok=True)
    return base


def local_pdf_path(id: str) -> Path | None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", id or ""):
        return None
    return pdf_dir() / f"{id}.pdf"


def save_local_pdf(id: str, data: bytes):
    path = local_pdf_path(id)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def _pdf_response(path: Path, request: Request, download: bool, title: str = "paper"):
    """支持 HTTP Range 分段读取的 PDF 响应，供内置阅读器和下载共用。"""
    size = path.stat().st_size
    safe_ascii = "paper.pdf"
    encoded = quote((title or "paper")[:120] + ".pdf")
    disposition = "attachment" if download else "inline"
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f"{disposition}; filename=\"{safe_ascii}\"; filename*=UTF-8''{encoded}",
        "Cache-Control": "no-cache",
    }
    start, end, status_code = 0, size - 1, 200
    range_header = request.headers.get("range", "")
    if range_header.startswith("bytes="):
        spec = range_header[6:].split(",", 1)[0].strip()
        parts = spec.split("-", 1)
        try:
            if parts[0] == "":  # suffix range: last N bytes
                length = int(parts[1])
                start = max(0, size - length)
            else:
                start = int(parts[0])
                if len(parts) > 1 and parts[1]:
                    end = min(size - 1, int(parts[1]))
            if start < 0 or start >= size or end < start:
                raise ValueError("out of range")
            status_code = 206
        except (ValueError, IndexError):
            return StreamingResponse(
                iter(()),
                status_code=416,
                headers={"Content-Range": f"bytes */{size}"},
            )
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    length = max(0, end - start + 1)
    headers["Content-Length"] = str(length)

    def stream():
        remaining = length
        with open(path, "rb") as f:
            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(512 * 1024, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(stream(), status_code=status_code, headers=headers, media_type="application/pdf")


@app.get("/api/pdf/{id}")
async def download_pdf(id: str, request: Request, download: bool = False):
    from urllib.parse import urlsplit

    from .sources import HOSTS, pdf_path

    local = local_pdf_path(id)
    if local and local.is_file():
        parsed = read("parsed", id) or {}
        title = (parsed.get("root") or {}).get("title") or "paper"
        return _pdf_response(local, request, download, title)

    url = result(id, "parsed")["root"].get("pdf")
    if not url or urlsplit(url).netloc not in HOSTS:
        raise HTTPException(404, "没有可阅读的全文 PDF，可补传本地原文")
    path = pdf_path(url)
    if not path.exists():
        try:
            await app.state.fetch.get(url, pdf=True)
        except Exception:
            raise HTTPException(502, "全文暂不可用，请从原文页面下载")
    if not path.exists():
        raise HTTPException(404, "PDF 缓存已清理，请从原文页面下载")
    if download:
        return FileResponse(path, media_type="application/pdf", filename="paper.pdf")
    return _pdf_response(path, request, download=False, title="paper")


@app.post("/api/jobs/{id}/pdf")
async def attach_pdf(id: str, file: UploadFile = File(...)):
    """给已有任务补传/替换本地 PDF 原件：只保存文件，不重跑分析、不改动收藏与分组元数据。"""
    if not local_pdf_path(id) or (not read("job", id) and not read("parsed", id)):
        raise HTTPException(404, "任务不存在")
    data = await file.read(25 * 1024**2 + 1)
    if not data.startswith(b"%PDF") or len(data) > 25 * 1024**2:
        raise HTTPException(422, "请上传 25 MB 以内的 PDF")
    save_local_pdf(id, data)
    return {"has_local_pdf": True, "size": len(data)}


@app.get("/api/pdf/{id}/annotations")
def get_pdf_annotations(id: str):
    if not local_pdf_path(id):
        raise HTTPException(404, "任务不存在")
    return read("annot", id) or {"annotations": []}


@app.put("/api/pdf/{id}/annotations")
async def save_pdf_annotations(id: str, request: Request):
    if not local_pdf_path(id) or (not read("job", id) and not read("parsed", id)):
        raise HTTPException(404, "任务不存在")
    raw = await request.body()
    if len(raw) > 8 * 1024 * 1024:
        raise HTTPException(413, "批注数据过大")
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else {"annotations": []}
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(422, "批注数据格式错误")
    if not isinstance(payload, (list, dict)):
        raise HTTPException(422, "批注数据格式错误")
    save("annot", id, payload)
    return {"saved": True}


@app.put("/api/collection/{id}")
def collect(id: str, saved: bool):
    parsed = read("parsed", id)
    if not parsed:
        raise HTTPException(404, "论文不存在")
    if saved:
        save_library_meta(id, {}, create_saved=True)
    else:
        with db.begin() as con:
            con.execute(records.delete().where(records.c.kind == "saved", records.c.id == id))
    return {"saved": saved}


@app.get("/api/followups/{id}")
async def followups(id: str, latest: bool = False, page: int = 1):
    root = result(id, "parsed")["root"]
    if not 1 <= page <= 1000:
        raise HTTPException(422, "页码超出范围")
    client = OpenAlexClient()
    try:
        work = root.get("openalex")
        if not work:
            if not root.get("doi"):
                raise HTTPException(404, "查询后续研究需要 DOI 或 OpenAlex ID")
            work = (await client.lookup(app.state.fetch, root))["openalex"]
        data = await client.request(app.state.fetch, "", {
            "filter": "cites:" + work, "page": page, "per_page": 10,
            "sort": "publication_date:desc" if latest else "cited_by_count:desc",
        })
        items = []
        for row in data["results"]:
            p = alex(row)
            save("candidate", key(p["openalex"]), p)
            items.append({k: p[k] for k in ("openalex", "title", "authors", "keywords", "year", "cited", "urls")})
        return {"items": items, "more": page < 1000 and page * 10 < data["meta"]["count"]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, "OpenAlex 暂时无法查询，请稍后重试") from exc


@app.post("/api/contributions/{id}")
async def contributions(id: str):
    from .contributions import generate

    items = await generate(result(id, "parsed"))
    save("contributions", id, items)
    return items
