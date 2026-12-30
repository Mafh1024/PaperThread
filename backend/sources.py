import asyncio
import os
import time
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


class Fetch:
    def __init__(self, client):
        self.client = client
        self.locks = {}
        self.next = {}
        self.backoff = {}

    async def get(self, url, params=None, headers=None, pdf=False):
        host = urlsplit(url).hostname
        cache = key([url, params, "parser6"] if pdf else [url, params])
        async with self.locks.setdefault(host, asyncio.Lock()):
            if (v := read("pdf" if pdf else "response", cache, 86400)) is not None:
                return v
            for attempt in range(2):
                await asyncio.sleep(max(0, self.next.get(host, 0) - time.monotonic()))
                self.next[host] = time.monotonic() + (
                    3.1
                    if host.endswith("arxiv.org")
                    else 1
                    if "semanticscholar" in host
                    else 0.2
                )
                try:
                    async with self.client.stream(
                        "GET", url, params=params, headers=headers
                    ) as r:
                        if r.status_code in (429, 500, 502, 503, 504):
                            delay = min(30, self.backoff.get(host, 0.5) * 2)
                            self.backoff[host] = delay
                            retry = r.headers.get("Retry-After", "")
                            if retry.isdigit():
                                delay = max(delay, int(retry))
                            self.next[host] = max(self.next[host], time.monotonic() + delay)
                            if not attempt:
                                continue
                        else:
                            self.backoff.pop(host, None)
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
        params = (
            {"id_list": p["arxiv"]}
            if p.get("arxiv")
            else {"search_query": 'ti:"' + p["title"] + '"', "max_results": 1}
        )
        if p.get("raw") and not p.get("arxiv"):
            params["max_results"] = 5
        entries = ElementTree.fromstring(
            await f.get("https://export.arxiv.org/api/query", params)
        ).findall("{*}entry")
        if params.get("max_results") == 5:
            return select_reference(p, [self.entry(e) for e in entries if e.findtext("{*}title") != "Error"])
        return self.entry(entries[0] if entries else None)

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
        d = await f.json(
            base + (quote(id, safe=":") if id else "search"),
            params,
            headers={"x-api-key": os.environ["S2_KEY"]} if os.getenv("S2_KEY") else {},
        )
        if not id:
            d = d["data"][0]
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
        if os.getenv("OPENALEX_KEY"):
            params["api_key"] = os.environ["OPENALEX_KEY"]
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
        if not id and p.get("raw"):
            return select_reference(p, [alex(row) for row in d["results"]])
        return alex(d if id else d["results"][0])

    async def batch(self, f, ids):
        d = await self.request(
            f, "", {"filter": "openalex_id:" + "|".join(ids), "per_page": len(ids)}
        )
        return list(map(alex, d["results"]))


class CrossRefClient:
    async def lookup(self, f, p):
        doi = p.get("doi")
        d = (
            await f.json(
                "https://api.crossref.org/works"
                + ("/" + quote(doi, safe="") if doi else ""),
                {} if doi else {"query.bibliographic": p["title"], "rows": 5 if p.get("raw") else 1},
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
        return dict(
            title=d["title"][0],
            year=(d.get("issued", {}).get("date-parts") or [[None]])[0][0],
            authors=[
                " ".join([a.get("given", ""), a.get("family", "")]).strip()
                for a in d.get("author", [])
            ],
            urls=[d.get("URL") or "https://doi.org/" + d["DOI"]],
            sources=["Crossref"],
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
