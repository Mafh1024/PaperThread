"""Federated bibliographic search, without downloading any papers."""

import asyncio
import math
import os
import re
from xml.etree import ElementTree

from .papers import identifiers, norm, unique
from .sources import ArxivClient, OpenAlexClient, alex, env_setting, reason, semantic
from .store import key, save

ALIASES = {
    "深度学习": "deep learning",
    "机器学习": "machine learning",
    "人工智能": "artificial intelligence",
    "大语言模型": "large language models",
    "知识图谱": "knowledge graph",
    "目标检测": "object detection",
    "自然语言处理": "natural language processing",
    "图像识别": "image recognition",
    "医学影像": "medical imaging",
    "计算机视觉": "computer vision",
    "神经网络": "neural networks",
    "过拟合": "overfitting",
    "推荐系统": "recommender systems",
}


def search_terms(q):
    translated = [v for k, v in ALIASES.items() if k in q]
    if translated and (q in ALIASES or "如何" in q or "？" in q or "?" in q):
        return " ".join(translated + re.findall("[a-zA-Z][a-zA-Z0-9-]+", q))
    return (
        re.sub(r"(?i)^(how (can|does|do|to)|what is|如何|怎样)\s*", "", q).strip(" ?？")
        or q
    )


def rank(rows, q):
    # Combine source rank, title overlap and logarithmic citation popularity.
    words = set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]", q.lower()))
    for p in rows:
        title = p["title"].lower()
        overlap = sum(w in title for w in words) / max(1, len(words))
        relevance = 0.6 * overlap + 0.4 / (1 + p["position"] / 10)
        popularity = min(1, math.log1p(p.get("cited") or 0) / math.log(10001))
        p["score"] = round(0.75 * relevance + 0.25 * popularity, 5)
    return sorted(rows, key=lambda p: -p["score"])


async def search(f, q, topic=False):
    q = q.strip()
    if not topic and identifiers(q):
        return {"direct": q}
    term = search_terms(q)

    async def oa():
        d = await OpenAlexClient().request(f, "", {"search": term, "per_page": 25})
        return [alex(x) for x in d["results"] if x.get("title")]

    async def s2():
        key_val = env_setting("S2_KEY")
        d = await f.json(
            "https://api.semanticscholar.org/graph/v1/paper/search",
            dict(
                query=term,
                limit=20,
                fields="title,year,externalIds,authors,citationCount,abstract,openAccessPdf,url",
            ),
            headers={"x-api-key": key_val} if key_val else {},
        )
        return [semantic(x) for x in d["data"] if x.get("title")]

    async def arxiv():
        xml = await f.get(
            "https://export.arxiv.org/api/query",
            {"search_query": 'all:"' + term + '"', "max_results": 15},
        )
        return [
            ArxivClient.entry(e)
            for e in ElementTree.fromstring(xml).findall("{*}entry")
        ]

    async def crossref():
        d = await f.json(
            "https://api.crossref.org/works", {"query.bibliographic": term, "rows": 15}
        )
        return [
            dict(
                title=x["title"][0],
                year=x.get("issued", {}).get("date-parts", [[None]])[0][0],
                authors=[
                    " ".join([a.get("given", ""), a.get("family", "")]).strip()
                    for a in x.get("author", [])
                ],
                cited=x.get("is-referenced-by-count"),
                sources=["Crossref"],
                urls=[x["URL"]],
                **identifiers(x["DOI"]),
            )
            for x in d["message"]["items"]
            if x.get("title")
        ]

    calls = {
        "OpenAlex": oa,
        "Semantic Scholar": s2,
        "arXiv": arxiv,
        "Crossref": crossref,
    }
    batches = await asyncio.gather(
        *(asyncio.wait_for(fn(), 8) for fn in calls.values()), return_exceptions=True
    )
    rows, errors = [], []
    for source, batch in zip(calls, batches):
        if isinstance(batch, Exception):
            errors.append(source + " " + reason(batch))
            continue
        for i, p in enumerate(batch):
            p["position"] = i
            rows.append(p)
    results = []
    for p in rank(unique(rows), term):
        identifier = (
            p.get("openalex")
            or p.get("arxiv")
            or p.get("doi")
            or p.get("s2")
            or p["title"]
        )
        save("candidate", key(identifier), p)
        results.append(
            dict(
                id=identifier,
                title=p["title"],
                authors=p.get("authors", [])[:6],
                year=p.get("year"),
                sources=p["sources"],
                cited=p.get("cited"),
                abstract=(p.get("abstract") or "")[:350],
                oa=bool(p.get("arxiv") or any(p.get("oa", []))),
            )
        )
    exact = [p for p in results if norm(p["title"]) == norm(q)]
    if not topic and exact and (len(q.split()) >= 4 or len(norm(q)) >= 15):
        return {"direct": exact[0]["id"]}
    return dict(items=results, errors=errors, term=term, query=q)
