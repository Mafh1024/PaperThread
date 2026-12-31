import asyncio
import json
from contextlib import asynccontextmanager
from uuid import uuid4

import httpx
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from pydantic import HttpUrl, TypeAdapter

from .analysis import analyze
from .sources import Fetch, reason, OpenAlexClient, alex
from .graph import identity
from .papers import LocalFallback, contexts
from .store import key, db, read, records, save, schema, select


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

        async def worker():
            while True:
                id, args = await app.state.queue.get()

                def progress(message):
                    save("job", id, dict(status="running", message=message))

                try:
                    progress("提取正文和参考文献")
                    status = await analyze(id, *args, progress, fetch)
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
            await asyncio.gather(task, return_exceptions=True)


app = FastAPI(title="PaperThread", lifespan=lifespan)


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
    if root:
        refs = root.pop("refs", [])
        save("parsed", id, dict(root=root, refs=refs))
        save("reading", id, root["title"])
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
    save("parsed", new_id, parsed)
    save("reading", new_id, parsed["root"]["title"])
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
    with db.connect() as con:
        rows = con.execute(
            select(records.c.id, records.c.payload)
            .where(records.c.kind == ("saved" if saved else "reading"))
            .order_by(records.c.updated.desc())
        )
        return [dict(id=id, title=json.loads(title)) for id, title in rows]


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
        claims=claims,
        contributions=read("contributions", id) or [],
        synthesis=report.get("synthesis"),
        card_titles=[c["title"] for c in report.get("cards", [])],
        abstract=abstract,
        institutions=institutions,
        refs=references,
    )


@app.get("/api/pdf/{id}")
async def download_pdf(id: str):
    from urllib.parse import urlsplit

    from fastapi.responses import FileResponse

    from .sources import HOSTS, pdf_path

    url = result(id, "parsed")["root"].get("pdf")
    if not url or urlsplit(url).netloc not in HOSTS:
        raise HTTPException(404, "没有可下载的开放全文")
    path = pdf_path(url)
    if not path.exists():
        try:
            await app.state.fetch.get(url, pdf=True)
        except Exception:
            raise HTTPException(502, "全文暂不可用，请从原文页面下载")
    if not path.exists():
        raise HTTPException(404, "PDF 缓存已清理，请从原文页面下载")
    return FileResponse(path, media_type="application/pdf", filename="paper.pdf")


@app.put("/api/collection/{id}")
def collect(id: str, saved: bool):
    parsed = read("parsed", id)
    if not parsed:
        raise HTTPException(404, "论文不存在")
    if saved:
        save("saved", id, parsed["root"]["title"])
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
