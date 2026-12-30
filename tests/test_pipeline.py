import asyncio
import time

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from backend import api, store
from backend.analysis import analyze
from backend.graph import network, snapshot
from backend.papers import LocalFallback, contexts, identifiers, level, unique
from backend.sources import ArxivClient, CrossRefClient, Fetch, full


@pytest.fixture(autouse=True)
def local(tmp_path, monkeypatch):
    db = create_engine("sqlite:///" + str(tmp_path / "test.sqlite"))
    monkeypatch.setattr(api, "db", db)
    monkeypatch.setattr(store, "db", db)
    for name in ("LLM_URL", "NEO4J_URI", "OPENALEX_KEY", "S2_KEY"):
        monkeypatch.delenv(name, raising=False)
    store.schema.create_all(db)
    yield
    db.dispose()


def pdf():
    with pymupdf.open() as d:
        page = d.new_page()
        page.insert_text(
            (40, 50),
            "Study\nMethods\nWe propose a new approach [1-2].\nReferences\n[1] Jane Doe. Deep Learning Models. 2021.\n[2] John Doe. Some Other Model. 2022.",
        )
        return d.tobytes()


def test_alignment():
    a = dict(title="A: Study", year=2020, authors=["J. Doe"])
    b = dict(title="A Study", year=2020, authors=["J Doe"], doi="10.1234/xyz")
    assert len(unique([a, b])) == 1
    assert len(unique([a, dict(b, doi="10.1234/abc")])) == 2
    assert identifiers("https://doi.org/10.1234/XYZ.") == {"doi": "10.1234/xyz"}
    assert identifiers("arXiv:1706.03762v7") == {"arxiv": "1706.03762"}


def test_graph_and_context():
    p = LocalFallback.parse(pdf())
    assert len(p["refs"]) == 2
    for r in p["refs"]:
        assert contexts(p, r)[0]["page"] == 1
        r.update(authors=["A Smith", "a smith", "B Doe"], keywords=["AI", "ML"])
    data = snapshot(p, p["refs"])
    g = network(data)
    assert g["author:asmith"]["author:bdoe"]["合作"]["weight"] == 2
    assert g["keyword:ai"]["keyword:ml"]["共现"]["weight"] == 2
    assert len(data["papers"][data["center"]]["refs"]) == 2


def test_arxiv_and_cache():
    calls = []

    def handler(req):
        calls.append(req)
        if req.url.host == "arxiv.org":
            return httpx.Response(200, content=pdf())
        assert req.url.params["search_query"] == 'ti:"Study"'
        return httpx.Response(
            200,
            text='<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Study</title><published>2022-01-01</published><summary>Study summary</summary><id>http://arxiv.org/abs/2201.12345v2</id></entry></feed>',
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            f = Fetch(c)
            for _ in range(2):
                row = await ArxivClient().lookup(f, {"title": "Study"})
                await full(f, row)
                assert level(row) == "full_text_ready"
            assert len(calls) == 2

    asyncio.run(run())


def test_crossref_conference():
    async def run():
        def handler(req):
            return httpx.Response(
                200,
                json={
                    "message": {
                        "items": [
                            dict(
                                title=["ACL paper"],
                                issued={"date-parts": [[2019]]},
                                URL="https://doi.org/10.1234/acl",
                                DOI="10.1234/acl",
                            )
                        ]
                    }
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            p = await CrossRefClient().lookup(Fetch(c), dict(title="ACL paper"))
            assert level(p) == "metadata_only"
            assert p["doi"] == "10.1234/acl"

    asyncio.run(run())


def test_batch_and_403():
    fetched = []

    def handler(req):
        if req.url.host == "api.semanticscholar.org":
            refs = [
                dict(
                    title=f"Paper {i}",
                    year=2019,
                    paperId=str(i),
                    abstract="A research problem.",
                    citationCount=i,
                    openAccessPdf={"url": f"https://aclanthology.org/{i}.pdf"},
                )
                for i in range(45)
            ]
            return httpx.Response(
                200,
                json=dict(
                    title="Target", abstract="We propose an algorithm.", references=refs
                ),
            )
        if req.url.host == "api.openalex.org":
            return httpx.Response(
                200,
                json=dict(
                    title="Target", id="https://openalex.org/W1", doi="10.1234/main"
                ),
            )
        if req.url.host == "export.arxiv.org":
            return httpx.Response(200, text="<feed/>")
        fetched.append(req.url.path)
        return httpx.Response(403)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            state = await analyze(
                "job", "10.1234/main", None, [], 6, True, lambda x: None, Fetch(c)
            )
            assert state == "partial"
            r = store.read("report", "job")
            assert len(r["cards"]) == 6 and len(r["others"]) == 39
            assert set(r["others"][0]) == {"title", "year", "one_line_summary"}
            assert len(fetched) == 6 and "/44.pdf" in fetched
            assert all(x["source_tier"] == "abstract_only" for x in r["cards"])
            assert "HTTP 403" in r["markdown"]

    asyncio.run(run())


def test_queue_upload():
    with TestClient(api.app) as client:
        assert (
            client.post(
                "/api/jobs", data={"links": "javascript:alert()", "query": "x"}
            ).status_code
            == 422
        )
        res = client.post(
            "/api/jobs",
            files={"file": ("demo.pdf", pdf())},
            data={"online": "false", "links": "https://github.com/example/project"},
        )
        assert res.status_code == 202
        url = "/api/jobs/" + res.json()["id"]
        for _ in range(100):
            if client.get(url).json()["status"] == "done":
                break
            time.sleep(0.02)
        assert client.get(url + "/report").json()["urls"] == [
            "https://github.com/example/project"
        ]
        assert len(client.get(url + "/graph").json()["papers"]) == 3


def test_rate_limit_retry_and_no_manual_fetch():
    calls = []

    def handler(req):
        calls.append(req.url.host)
        return httpx.Response(429 if len(calls) == 1 else 200, text="ok")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as c:
            f = Fetch(c)
            assert await f.get("https://api.crossref.org/works") == "ok"
            with pytest.raises(ValueError, match="手动上传"):
                await full(f, dict(oa=["https://www.cnki.net/example.pdf"]))
            assert calls == ["api.crossref.org"] * 2

    asyncio.run(run())


def test_reducer_input(monkeypatch):
    import json

    from backend.analysis import reduce_model

    original = httpx.AsyncClient

    def handler(req):
        body = json.loads(req.content)
        payload = json.loads(body["messages"][1]["content"])
        assert set(payload) == {"claims", "cards"}
        assert "unrelated" not in str(payload)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "[R1] 仅摘要推断"}}]}
        )

    monkeypatch.setenv("LLM_URL", "https://example.org/chat")
    monkeypatch.setenv("LLM_MODEL", "test")
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler)),
    )
    r = dict(
        claims=[{"page": 1, "text": "We present a model."}],
        cards=[{"contexts": []}],
        others=["unrelated"],
    )
    assert asyncio.run(reduce_model(r)) == "[R1] 仅摘要推断"


def test_search_ids_and_order():
    from backend.search import rank, search_terms

    assert identifiers("Semantic Scholar: " + "a" * 40) == {"s2": "a" * 40}
    assert identifiers("OpenAlex:W123") == {"openalex": "W123"}
    assert identifiers("CorpusId:123") == {"s2": "CorpusId:123"}
    assert search_terms("如何解决深度学习中的过拟合？") == "deep learning overfitting"
    rows = [
        dict(title="Deep learning", position=1, cited=10),
        dict(title="Deep learning review", position=2, cited=5000),
        dict(title="Unrelated", position=0, cited=200000),
    ]
    assert [x["cited"] for x in rank(rows, "deep learning")] == [5000, 10, 200000]


def test_partial_search():
    from backend.search import search

    class Fake:
        async def get(self, *args, **kw):
            raise TimeoutError()

        async def json(self, url, *args, **kw):
            if "openalex" in url:
                return {
                    "results": [
                        {
                            "id": "https://openalex.org/W123",
                            "title": "Deep Learning",
                            "doi": "10.1234/example",
                        }
                    ]
                }
            if "semanticscholar" in url:
                return {
                    "data": [
                        {
                            "title": "Deep Learning",
                            "externalIds": {"DOI": "10.1234/example"},
                        }
                    ]
                }
            raise TimeoutError()

    result = asyncio.run(search(Fake(), "深度学习"))
    assert len(result["items"]) == 1 and len(result["errors"]) == 2
    assert result["items"][0]["sources"] == ["OpenAlex", "Semantic Scholar"]


def test_bibliography_boundaries():
    def parse(text):
        with pymupdf.open() as doc:
            doc.new_page().insert_text((40, 50), "Study\n" + text)
            return LocalFallback.parse(doc.tobytes())

    rows = parse("References\nAmari, Alex. Natural gradient learning.\n1998.\n"
                 "Deng, Li,\nZhang, Wei. Another learning method. 2013.")
    assert [p["year"] for p in rows["refs"]] == [1998, 2013]
    assert all(not p["numbers"] for p in rows["refs"])
    refs = "\n".join(f"[{i}]Author. Long example title. 2001." for i in range(1, 6))
    rows = parse("Some text [2].\n" + refs + "\nEND MATTER\n[2] Other text.")
    assert len(rows["refs"]) == 5
    assert "END MATTER" not in rows["refs"][-1]["raw"]
    assert "Author" not in rows["chunks"][0]["text"]


def test_preview_while_waiting_and_after_failure(monkeypatch):
    import threading

    release = threading.Event()

    async def slow_source(*args):
        await asyncio.to_thread(release.wait, 5)
        raise ValueError("模拟外部服务失败")

    monkeypatch.setattr(api, "analyze", slow_source)
    store.save("candidate", store.key("W123"), dict(title="Cached title", sources=["OpenAlex"]))
    with TestClient(api.app) as client:
        first = client.post("/api/jobs", data={"query": "W123"}).json()["id"]
        second = client.post("/api/jobs", files={"file": ("demo.pdf", pdf())}).json()["id"]
        assert client.get("/api/paper/" + first).json()["title"] == "Cached title"
        assert client.get("/api/jobs/" + second).json()["status"] == "queued"
        assert len(client.get("/api/paper/" + second).json()["refs"]) == 2
        assert client.get("/api/jobs/" + second + "/graph").status_code == 409
        release.set()
        for _ in range(100):
            if client.get("/api/jobs/" + second).json()["status"] == "failed":
                break
            time.sleep(0.02)
        assert client.get("/api/jobs/" + second).json()["status"] == "failed"
        assert len(client.get("/api/paper/" + second).json()["refs"]) == 2
        assert len(client.get("/api/reading").json()) == 2


def test_crossref_grant_without_title():
    async def run():
        def handler(request):
            return httpx.Response(200, json={"message": {"items": [{"type": "grant"}]}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            with pytest.raises(ValueError, match="Crossref 未返回有标题的书目"):
                await CrossRefClient().lookup(Fetch(client), {"title": "Fast dropout training"})

    asyncio.run(run())


def test_reference_candidates_reject_false_positives():
    from backend.papers import reference, select_reference

    ref = reference("R. Girshick. Fast R-CNN. In ICCV, 2015.", 2)
    assert ref["title"] == "Fast R-CNN"
    good = dict(title="Fast R-CNN", authors=["Ross Girshick"], year=2015, doi="10.1111/a")
    wrong = [
        dict(good, authors=["A. Virasova"]),
        dict(good, authors=["John Girshick"]),
        dict(good, title="Faster R-CNN"),
        dict(good, title="Erratum: Fast R-CNN"),
        dict(good, year=2021),
    ]
    assert select_reference(ref, wrong) is None
    assert select_reference(ref, wrong + [good]) == good
    assert select_reference(ref, [good, dict(good, doi="10.1111/b")]) is None
    assert select_reference(dict(ref, doi="10.1111/b"), [good]) is None
    title = "A numerical investigation of model 23 performance"
    long = dict(ref, title=title)
    assert select_reference(long, [dict(good, title=title, year=2014)])
    assert not select_reference(long, [dict(good, title=title.replace("23", "24"))])


def test_crossref_uses_second_candidate():
    from backend.papers import reference

    def handler(request):
        assert request.url.params["rows"] == "5"
        rows = [
            dict(title=["Fast R-CNN"], issued={"date-parts": [[2015]]},
                 author=[{"given": "Ross", "family": author}], DOI="10.1234/" + author)
            for author in ["Smith", "Girshick"]
        ]
        return httpx.Response(200, json={"message": {"items": rows}})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            ref = reference("R. Girshick. Fast R-CNN. In ICCV, 2015.", 2)
            row = await CrossRefClient().lookup(Fetch(client), ref)
            assert row["doi"] == "10.1234/girshick"

    asyncio.run(run())


def test_retry_retains_original_and_complete_records(monkeypatch):
    async def no_network(*args, **kwargs):
        pytest.fail("完整条目不应重新下载")

    monkeypatch.setattr(Fetch, "get", no_network)
    with TestClient(api.app) as client:
        parsed = LocalFallback.parse(pdf())
        refs = parsed.pop("refs")
        for r in refs:
            r.update(abstract="Available", chunks=parsed["chunks"])
        store.save("parsed", "old", dict(root=parsed, refs=refs))
        store.save("job", "old", dict(status="partial"))
        store.save("report", "old", dict(cards=[{}]))
        response = client.post("/api/jobs/old/retry")
        assert response.status_code == 202
        url = "/api/jobs/" + response.json()["id"]
        for _ in range(100):
            if client.get(url).json()["status"] == "done":
                break
            time.sleep(0.02)
        assert len(client.get(url + "/report").json()["cards"]) == 1
        assert client.get("/api/jobs/old").json()["status"] == "partial"
        assert client.post(url + "/retry").status_code == 409


def test_wrong_fulltext_is_skipped():
    class Documents:
        async def get(self, url, pdf):
            title = "Other article" if "wrong" in url else "Correct paper"
            return dict(title=title, chunks=[dict(page=1, text=title)])

    paper = dict(title="Correct paper", raw="A. Doe. Correct paper. 2024.",
                 oa=["https://arxiv.org/pdf/wrong", "https://arxiv.org/pdf/right"])
    asyncio.run(full(Documents(), paper))
    assert paper["pdf"].endswith("/right")


def test_rate_limit_obeys_retry_after(monkeypatch):
    waits = []

    async def record(delay):
        waits.append(delay)

    monkeypatch.setattr(asyncio, "sleep", record)

    async def run():
        responses = iter([httpx.Response(429, headers={"Retry-After": "5"}),
                          httpx.Response(200, text="available")])
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: next(responses))) as client:
            fetch = Fetch(client)
            assert await fetch.get("https://api.crossref.org/works") == "available"
            assert await fetch.get("https://api.crossref.org/works") == "available"
            assert len(waits) == 2 and waits[-1] > 4.5

    asyncio.run(run())


def test_contexts_separate_sentences_and_tables():
    text = ("Prior work [1] helps. We use BERT [1]. We outperform [2]. "
            "Ours 1.1 2.2 3.3 4.4 using [1]. 本文采用模型[1]。与[2]相比效果更好。")
    root = dict(chunks=[dict(text=text, page=3, section="Methods")])
    hits = contexts(root, {"numbers": [1]})
    assert [h["intent"] for h in hits] == ["研究背景", "方法采用", None, "方法采用"]
    assert hits[1]["text"] == "We use BERT [1]."
    assert [h["intent"] for h in contexts(root, {"numbers": [2]})] == ["结果对比"] * 2


def test_collection_and_citation_evidence():
    root = LocalFallback.parse(pdf())
    refs = root.pop("refs")
    store.save("parsed", "a", dict(root=root, refs=refs))
    store.save("reading", "a", root["title"])
    store.save("report", "a", dict(claims=[dict(page=1, text="We propose a new approach [1-2].")]))
    with TestClient(api.app) as client:
        assert not client.get("/api/reading?saved=true").json()
        client.put("/api/collection/a?saved=true")
        data = client.get("/api/paper/a").json()
        assert data["saved"] and data["claims"][0]["related"] == [0, 1]
        assert client.get("/api/reading?saved=true").json()[0]["id"] == "a"
        client.put("/api/collection/a?saved=false")
        assert not client.get("/api/reading?saved=true").json()
        assert client.get("/api/reading").json()[0]["id"] == "a"


def test_forward_citations(monkeypatch):
    async def request(self, f, path, params):
        assert params == dict(filter="cites:W12", page=2, per_page=10, sort="publication_date:desc")
        return dict(results=[dict(id="https://openalex.org/W34", title="Later")], meta=dict(count=11))

    monkeypatch.setattr(api.OpenAlexClient, "request", request)
    store.save("job", "a", dict(status="done"))
    store.save("parsed", "a", dict(root=dict(openalex="W12")))
    with TestClient(api.app) as client:
        data = client.get("/api/followups/a?latest=true&page=2").json()
        assert not data["more"] and data["items"][0]["openalex"] == "W34"
