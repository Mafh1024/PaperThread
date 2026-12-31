import asyncio
import os
import re
import time
import unicodedata
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import quote, urlsplit
from xml.etree import ElementTree

import httpx

from .papers import LocalFallback, identifiers, select_reference, norm
from .store import key, read, save

# Only published API endpoints and vetted OA hosts. Never fetch user links.
HOSTS = {
    "arxiv.org",
    "aclanthology.org",
    "openaccess.thecvf.com",
    "proceedings.mlr.press",
    "papers.nips.cc",
    "proceedings.neurips.cc",
    "openreview.net",
}


def pdf_path(url):
    return Path(".pdf-cache") / (key(url) + ".pdf")


def candidate_pdf_urls(root: dict | None) -> list[str]:
    """按优先级提取允许域名内的候选 HTTPS PDF 地址并去重。"""
    if not isinstance(root, dict):
        return []
    raw = [
        root.get("pdf"),
        f"https://arxiv.org/pdf/{root['arxiv']}" if root.get("arxiv") else None,
        *(root.get("oa") or []),
    ]
    out = []
    for url in raw:
        if not url or not isinstance(url, str):
            continue
        parsed = urlsplit(url)
        if parsed.scheme == "https" and parsed.netloc in HOSTS and url not in out:
            out.append(url)
    return out


class SourceUnavailable(RuntimeError):
    """上游数据源因配额耗尽或持续限流进入熔断冷却，调用方应快速跳过而非逐条等待。"""


def env_setting(name):
    """读取环境变量，未设置时回退根目录 gitignored 的 .env（与 DEEPSEEK_API_KEY 一致）。"""
    if os.getenv(name):
        return os.environ[name]
    try:
        with open(".env", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip("\"'")
    except OSError:
        pass
    return ""


class Fetch:
    def __init__(self, client):
        self.client = client
        self.locks = {}
        self.next = {}
        self.backoff = {}
        self.blocked = {}
        self.penalty = {}
        self.query_lock = asyncio.Lock()

    def is_blocked(self, host):
        return self.blocked.get(host, 0) > time.monotonic()

    @staticmethod
    def _lane(url, params):
        """OpenAlex 按单实体 DOI/ID 查询免费，而 search/filter 消耗每日预算，分开熔断互不误伤。"""
        host = urlsplit(url).hostname
        if host == "api.openalex.org" and params and ("search" in params or "filter" in params):
            return host + ":metered"
        return host

    @staticmethod
    def _interval(host):
        if host == "export.arxiv.org":
            return 3.1
        if host == "arxiv.org":
            return 0.4
        if "semanticscholar" in host:
            return 1.0
        if host == "api.crossref.org":
            return 0.25
        if host == "api.openalex.org":
            return 0.12
        return 0.2

    async def _reserve_slot(self, lane, host):
        """锁内只分配请求发出时间槽，HTTP 请求在锁外并发执行，遵守域名间隔但不互相堵死。"""
        lock = self.locks.setdefault(host, asyncio.Lock())
        async with lock:
            if (until := self.blocked.get(lane, 0)) > time.monotonic():
                raise SourceUnavailable(f"{lane} 限流冷却中，剩余 {int(until - time.monotonic())} 秒")
            slot = max(time.monotonic(), self.next.get(host, 0))
            self.next[host] = slot + self._interval(host) * self.penalty.get(lane, 1.0)
        return slot

    async def _release_slot(self, host, slot):
        """协程在发出请求前被取消（如上层排队超时）时，回收未使用的时间槽，避免幽灵预约越推越远。"""
        async with self.locks.setdefault(host, asyncio.Lock()):
            if self.next.get(host, 0) >= slot + self._interval(host):
                self.next[host] = max(time.monotonic(), slot)


    async def get(self, url, params=None, headers=None, pdf=False):
        host = urlsplit(url).hostname
        cache = key([url, params, "parser6"] if pdf else [url, params])
        if (v := read("pdf" if pdf else "response", cache, 86400)) is not None:
            # 数据库命中 PDF 缓存时确认实体文件仍存在，避免缓存被清后无法读取/预览。
            if not pdf or pdf_path(url).is_file():
                return v
        lane = self._lane(url, params)
        for attempt in range(2):
            slot = await self._reserve_slot(lane, host)
            try:
                await asyncio.sleep(max(0, slot - time.monotonic()))
            except BaseException:
                await self._release_slot(host, slot)
                raise
            try:
                # arXiv 官方要求 search_query 同一时刻只保持一个连接，并发 search 会被服务端挂起惩罚。
                ctx = (
                    self.query_lock
                    if host.endswith("arxiv.org") and params and "search_query" in params
                    else nullcontext()
                )
                async with ctx:
                    async with self.client.stream(
                        "GET", url, params=params, headers=headers
                    ) as r:
                        if r.status_code in (429, 500, 502, 503, 504):
                            delay = min(30, self.backoff.get(lane, 0.5) * 2)
                            self.backoff[lane] = delay
                            retry = r.headers.get("Retry-After", "") or r.headers.get("X-RateLimit-Reset", "")
                            retry_sec = int(retry) if retry.isdigit() else 0
                            # 日配额耗尽等长冷却（如 OpenAlex Retry-After 数小时）立即熔断，避免每条文献空等退避再被上层超时掐断。
                            if r.status_code == 429 and retry_sec > 60:
                                self.blocked[lane] = time.monotonic() + min(retry_sec, 86400)
                                self.next.pop(host, None)
                                raise SourceUnavailable(f"{lane} 配额耗尽或长期限流（Retry-After {retry_sec}s），本次分析熔断跳过")
                            if r.status_code == 429 and attempt == 1:
                                # 普通瞬时 429 不全局拉黑域名（避免连累后续整篇乃至下一篇论文），仅本次放弃并提高后续请求间隔降速。
                                self.penalty[lane] = min(8.0, self.penalty.get(lane, 1.0) * 2)
                                raise SourceUnavailable(f"{lane} 当前请求触发 429 限流，已自适应降速并跳过本条")
                            if r.status_code == 429:
                                self.penalty[lane] = min(8.0, self.penalty.get(lane, 1.0) * 1.5)
                            if retry_sec:
                                delay = max(delay, min(retry_sec, 30))
                            async with self.locks.setdefault(host, asyncio.Lock()):
                                self.next[host] = max(self.next.get(host, 0), time.monotonic() + delay)
                            if not attempt:
                                continue
                        else:
                            self.backoff.pop(lane, None)
                            if lane in self.penalty and self.penalty[lane] > 1.0:
                                self.penalty[lane] = max(1.0, self.penalty[lane] * 0.85)
                        r.raise_for_status()
                        data = bytearray()
                        async for block in r.aiter_bytes():
                            data.extend(block)
                            if len(data) > 25 * 1024**2:
                                raise ValueError("文件超过 25 MB")
                if pdf:
                    if not data.startswith(b"%PDF"):
                        raise ValueError("非 PDF")
                    value = LocalFallback.parse(bytes(data))
                    path = pdf_path(url)
                    path.parent.mkdir(exist_ok=True)
                    path.write_bytes(data)
                    value["sources"] = [url]
                else:
                    value = data.decode()
                save("pdf" if pdf else "response", cache, value)
                return value
            except httpx.TransportError:
                if attempt:
                    raise
                await asyncio.sleep(1)

    async def json(self, *args, **kwargs):
        import json

        return json.loads(await self.get(*args, **kwargs))


class ArxivClient:
    async def lookup(self, f, p):
        title = unicodedata.normalize("NFKD", p.get("title") or "")
        title = "".join(c for c in title if not unicodedata.combining(c))
        title = " ".join(re.sub(r"[\"“”‘’&]", " ", title).split())[:160]
        params = (
            {"id_list": p["arxiv"]}
            if p.get("arxiv")
            else {"search_query": 'ti:"' + title + '"', "max_results": 1}
        )
        if p.get("raw") and not p.get("arxiv"):
            params["max_results"] = 5
        entries = ElementTree.fromstring(
            await f.get("https://export.arxiv.org/api/query", params)
        ).findall("{*}entry")
        if params.get("max_results") == 5:
            return select_reference(p, [self.entry(e) for e in entries if e.findtext("{*}title") != "Error"])
        return self.entry(entries[0] if entries else None)

    async def batch_ids(self, f, arxiv_ids):
        """按 arXiv ID 批量精确拉取（一次最多 40 个），替代逐条排队查 ID。"""
        result = {}
        unique_ids = list(dict.fromkeys(x for x in arxiv_ids if x))
        for i in range(0, len(unique_ids), 40):
            group = unique_ids[i : i + 40]
            xml = await f.get(
                "https://export.arxiv.org/api/query",
                {"id_list": ",".join(group), "max_results": len(group)},
            )
            for e in ElementTree.fromstring(xml).findall("{*}entry"):
                try:
                    row = self.entry(e)
                except (KeyError, TypeError, ValueError):
                    continue
                if row.get("arxiv"):
                    result[row["arxiv"]] = row
        return result

    @staticmethod
    def entry(e):
        if e is None or e.findtext("{*}title") == "Error":
            raise ValueError("未找到")
        aid = identifiers(e.findtext("{*}id"))["arxiv"]
        return dict(
            title=" ".join(e.findtext("{*}title").split()),
            arxiv=aid,
            year=int(e.findtext("{*}published")[:4]),
            authors=[a.text for a in e.findall("{*}author/{*}name")],
            abstract=e.findtext("{*}summary"),
            keywords=[c.get("term") for c in e.findall("{*}category")],
            urls=["https://arxiv.org/abs/" + aid],
            sources=["arXiv"],
            **identifiers(e.findtext("{*}doi") or ""),
        )


def semantic(d):
    ids = d.get("externalIds") or {}
    return dict(
        title=d.get("title") or "",
        s2=d.get("paperId"),
        year=d.get("year"),
        authors=[a["name"] for a in d.get("authors") or [] if a.get("name")],
        cited=d.get("citationCount"),
        abstract=d.get("abstract"),
        tldr=(d.get("tldr") or {}).get("text"),
        sources=["Semantic Scholar"],
        oa=[(d.get("openAccessPdf") or {}).get("url") or ""],
        urls=[d["url"]] if d.get("url") else [],
        **(identifiers(ids.get("DOI") or "") | identifiers(ids.get("ArXiv") or "")),
    )


class SemanticScholarClient:
    async def lookup(self, f, p):
        base = "https://api.semanticscholar.org/graph/v1/paper/"
        fields = "title,year,externalIds,authors,citationCount,abstract,tldr,openAccessPdf,url"
        params = {
            "fields": fields
            + ","
            + ",".join("references." + x for x in fields.split(",") if x != "tldr")
        }
        id = p.get("s2") or (
            "ARXIV:" + p["arxiv"]
            if p.get("arxiv")
            else "DOI:" + p["doi"]
            if p.get("doi")
            else ""
        )
        if not id:
            params.update(query=p["title"], limit=1)
        key_val = env_setting("S2_KEY")
        d = await f.json(
            base + (quote(id, safe=":") if id else "search"),
            params,
            headers={"x-api-key": key_val} if key_val else {},
        )
        if not id:
            rows = d.get("data") or []
            if not rows:
                return None
            d = rows[0]
        return dict(
            **semantic(d),
            refs=[
                semantic(r) for r in d.get("references") or [] if r and r.get("title")
            ],
        )


def alex(d):
    authors = d.get("authorships") or []
    inv = d.get("abstract_inverted_index") or {}
    abstract = " ".join(
        w for _, w in sorted((i, w) for w, positions in inv.items() for i in positions)
    )
    return dict(
        title=d.get("title") or d["id"],
        openalex=d["id"].split("/")[-1],
        year=d.get("publication_year"),
        date=d.get("publication_date"),
        venue=((d.get("primary_location") or {}).get("source") or {}).get(
            "display_name"
        ),
        abstract=abstract,
        cited=d.get("cited_by_count"),
        authors=[
            a["author"]["display_name"]
            for a in authors
            if a["author"].get("display_name")
        ],
        affiliations=authors,
        keywords=[x["display_name"] for x in d.get("keywords") or []],
        edges=[x.split("/")[-1] for x in d.get("referenced_works") or []],
        oa=list(dict.fromkeys(
            loc["pdf_url"] for loc in [d.get("best_oa_location"), *(d.get("locations") or [])]
            if loc and loc.get("pdf_url")
        )),
        urls=[d["id"]],
        sources=["OpenAlex"],
        **identifiers(d.get("doi") or ""),
    )


class OpenAlexClient:
    base = "https://api.openalex.org/works"

    async def request(self, f, path, params):
        key_val = env_setting("OPENALEX_KEY")
        if key_val:
            params["api_key"] = key_val
        return await f.json(self.base + path, params)

    async def lookup(self, f, p):
        id = p.get("openalex") or (
            "https://doi.org/" + p["doi"] if p.get("doi") else ""
        )
        d = await self.request(
            f,
            "/" + id if id else "",
            {} if id else {"search": p["title"], "per_page": 5 if p.get("raw") else 1},
        )
        if id:
            return alex(d) if d and d.get("id") else None
        results = d.get("results") or []
        if not results:
            return None
        if p.get("raw"):
            return select_reference(p, [alex(row) for row in results])
        return alex(results[0])

    async def batch(self, f, ids):
        d = await self.request(
            f, "", {"filter": "openalex_id:" + "|".join(ids), "per_page": len(ids)}
        )
        return list(map(alex, d.get("results") or []))


class CrossRefClient:
    async def lookup(self, f, p):
        doi = p.get("doi")
        query_text = p.get("raw")[:400] if p.get("raw") else p["title"]
        params = {} if doi else {"query.bibliographic": query_text, "rows": 5 if p.get("raw") else 1}
        # Crossref 官方 polite pool：带 mailto 的请求走独立通道，延迟与限流阈值更友好。
        params["mailto"] = os.getenv("CROSSREF_MAILTO", "paperthread@users.noreply.github.com")
        d = (
            await f.json(
                "https://api.crossref.org/works" + ("/" + quote(doi, safe="") if doi else ""),
                params,
            )
        )["message"]
        if not doi:
            if p.get("raw"):
                return select_reference(p, [self.record(x) for x in d["items"] if x.get("title") and x.get("DOI")])
            d = next((item for item in d["items"] if item.get("title")), {})
        return self.record(d)

    @staticmethod
    def record(d):
        if not d.get("title"):
            raise ValueError("Crossref 未返回有标题的书目")
        abstract = ""
        if d.get("abstract"):
            abstract = " ".join(re.sub(r"<[^>]+>", " ", d["abstract"]).split())
        return dict(
            title=d["title"][0],
            year=(d.get("issued", {}).get("date-parts") or [[None]])[0][0],
            authors=[
                " ".join([a.get("given", ""), a.get("family", "")]).strip()
                for a in d.get("author", [])
            ],
            urls=[d.get("URL") or "https://doi.org/" + d["DOI"]],
            sources=["Crossref"],
            **(dict(abstract=abstract) if abstract else {}),
            **identifiers(d["DOI"]),
        )


async def full(f, p):
    if p.get("chunks"):
        return
    urls = (["https://arxiv.org/pdf/" + p["arxiv"]] if p.get("arxiv") else []) + p.get(
        "oa", []
    )
    errors = []
    for url in dict.fromkeys(filter(None, urls)):
        u = urlsplit(url)
        if u.scheme != "https" or u.netloc not in HOSTS:
            errors.append("OA 地址不在允许列表，请手动上传")
            continue
        try:
            doc = await f.get(url, pdf=True)
            if p.get("raw"):
                heading = doc["title"] + " " + " ".join(
                    c["text"] for c in doc["chunks"] if c["page"] == 1
                )
                if norm(p["title"]) not in norm(heading):
                    errors.append("全文首页未核实题名")
                    continue
            for k in ("chunks", "bibliography", "refs", "authors", "keywords"):
                if not p.get(k):
                    p[k] = doc.get(k, [])
            p["pdf"] = url
            if not p.get("sources"):
                p["sources"] = [url]
            if not p.get("title") or p["title"] == p.get("arxiv"):
                p["title"] = doc["title"]
            return
        except Exception as e:
            errors.append(reason(e))
    if errors:
        raise ValueError(", ".join(errors))


def reason(e):
    if isinstance(e, httpx.HTTPStatusError):
        return "HTTP " + str(e.response.status_code)
    return str(e)[:120] if type(e) is ValueError else type(e).__name__
