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
    monkeypatch.chdir(tmp_path)
    db = create_engine("sqlite:///" + str(tmp_path / "test.sqlite"))
    monkeypatch.setattr(api, "db", db)
    monkeypatch.setattr(store, "db", db)
    for name in ("LLM_URL", "NEO4J_URI", "OPENALEX_KEY", "S2_KEY", "DEEPSEEK_API_KEY"):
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


def test_reference_fields_aps_and_gb():
    from backend.papers import reference

    aps = reference(
        "M. A. Ruderman and C. Kittel, Indirect exchange coupling of nuclear magnetic moments by conduction electrons, Phys. Rev. 96, 99 (1954).",
        1,
    )
    assert aps["title"] == "Indirect exchange coupling of nuclear magnetic moments by conduction electrons"
    assert aps["authors"][0] == "M. A. Ruderman" and aps["year"] == 1954

    gb = reference(
        "王攀, 田露, 杨思琪, 等. 麝香草酚对李斯特菌的抗菌机理研究[J]. 陕西科技大学学报, 2026, 44(4): 86-92.",
        2,
    )
    assert gb["title"] == "麝香草酚对李斯特菌的抗菌机理研究"
    assert gb["authors"][:2] == ["王攀", "田露"] and gb["year"] == 2026

    # arXiv 编号前缀不能被误当发表年份
    vi = reference(
        "Dosovitskiy A, Beyer L, et al. An image is worth 16×16 words: transformers for image recognition at scale[J]. CoRR, 2020, abs/2010.11929.",
        3,
    )
    assert vi["year"] == 2020 and vi["arxiv"] == "2010.11929"

    pre = reference(
        "Giacomelli E L, et al. “An optimal lower bound for the Fermi gas”. In: arXiv preprint arXiv:2410.08904 (2024).",
        4,
    )
    assert pre["year"] == 2024 and pre["arxiv"] == "2410.08904"
    assert pre["title"] == "An optimal lower bound for the Fermi gas"


def test_select_reference_surname_first_initials():
    from backend.papers import reference, select_reference

    ref = reference(
        "Ronneberger O, Fischer P, Brox T. U-Net: Convolutional networks for biomedical image segmentation[J]. MICCAI, 2015.",
        7,
    )
    cand = dict(
        title="U-Net: Convolutional networks for biomedical image segmentation",
        authors=["Olaf Ronneberger", "Philipp Fischer"],
        year=2015,
        doi="10.1007/unet",
    )
    assert select_reference(ref, [cand]) == cand
    bad_initial = dict(cand, authors=["Philipp Fischer"])
    assert select_reference(ref, [bad_initial]) is None


def _make_pdf_pages(pages):
    with pymupdf.open() as doc:
        for text in pages:
            page = doc.new_page()
            page.insert_textbox(
                pymupdf.Rect(36, 36, 560, 806), text, fontname="china-s", fontsize=10
            )
        return doc.tobytes()


def test_parse_latex_abstract_no_colon_and_letter_labels():
    refs = "\n".join(
        f"[{k}]Karim A. Author, A long paper title number {i} here, {2010 + i}, arXiv:2601.{1000 + i}."
        for i, k in enumerate(["Adi26", "Bra16", "Con18", "Doe20", "Eva22"], 1)
    )
    text = (
        "A Study of Topology\nAuthors\nAbstract\nWe study topology and prove several new theorems about spaces.\n"
        "1. Introduction\nThis introduction cites [Adi26].\nReferences\n" + refs
    )
    p = LocalFallback.parse(_make_pdf_pages([text]))
    assert p["abstract"].startswith("We study topology") and "1. Introduction" not in p["abstract"]
    assert len(p["refs"]) == 5 and all(r["year"] for r in p["refs"])
    assert all(not r["numbers"] for r in p["refs"])
    assert "A long paper title number 1" in p["refs"][0]["title"]


def test_bibliography_start_ignores_toc():
    body_refs = "\n".join(f"[{i}] Author {i}. A long enough paper title {i}. {2000+i}." for i in range(1, 7))
    text = (
        "Contents\n1 Introduction .... 1\nReferences\n412\n1 Introduction\n"
        "We start with a long introduction paragraph that must not be truncated by the table of contents.\n"
        "References\n" + body_refs
    )
    p = LocalFallback.parse(_make_pdf_pages([text]))
    assert len(p["refs"]) == 6
    assert any("must not be truncated" in c["text"] for c in p["chunks"])


def test_parse_fullwidth_cnki_abstract_and_refs():
    text = (
        "某研究论文题目\n张三，李四\n【摘要】目的 观察效果并验证方法。方法 采用对照实验分析样本。\n【关键词】效果;方法\n"
        "1 引言\n本文引用已有研究［1］。\n【参考文献】\n［1］王攀, 田露. 抗菌机理研究[J]. 某学报, 2024, 12(3): 1-8.\n"
        "［2］李雷. 另一种方法[J]. 另一学报, 2023, 11(2): 9-15."
    )
    p = LocalFallback.parse(_make_pdf_pages([text]))
    assert "观察效果" in p["abstract"] and "目的\n目的" not in p["abstract"]
    assert p["keywords"] == ["效果", "方法"]
    assert len(p["refs"]) == 2 and p["refs"][0]["title"] == "抗菌机理研究"
    assert p["refs"][0]["authors"] == ["王攀", "田露"]


def test_garbled_font_pdf_rejected():
    text = "!" * 80 + "\n" + "".join('!"#$%&' for _ in range(80)) + "\n0123456789ABCDEF\nReferences\n"
    with pytest.raises(ValueError, match="文字层编码异常"):
        LocalFallback.parse(_make_pdf_pages([text]))


def test_deepseek_ref_cleaning_and_hallucination_guard(monkeypatch):
    import json

    from backend.analysis import clean_references_deepseek

    def handler(req):
        body = json.loads(req.content)
        assert body["response_format"] == {"type": "json_object"}
        items = [
            dict(i=1, title="U-Net: Convolutional networks for biomedical image segmentation",
                 authors=["Ronneberger", "Fischer"], year=2015),
            dict(i=2, title="Hallucinated nonexistent paper title",
                 authors=["Ghost"], year=1999),
        ]
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"items": items})}}]},
        )

    original = httpx.AsyncClient
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler)),
    )
    refs = [
        dict(raw="Ronneberger O. U-Net: Convolutional networks for biomedical image segmentation. 2015.", title="bad1"),
        dict(raw="Jane Doe. A real paper about graphs and networks. 2021.", title="A real paper about graphs and networks", year=2021),
    ]
    failures = asyncio.run(clean_references_deepseek(refs))
    assert failures == 0
    assert refs[0]["title"] == "U-Net: Convolutional networks for biomedical image segmentation"
    assert refs[0]["year"] == 2015 and refs[0]["authors"] == ["Ronneberger", "Fischer"]
    # 幻觉题名与不在原文中的年份、作者均不采纳
    assert refs[1]["title"] == "A real paper about graphs and networks"
    assert refs[1]["year"] == 2021 and "authors" not in refs[1]


def test_deepseek_ref_cleaning_failure_keeps_local(monkeypatch):
    from backend.analysis import clean_references_deepseek

    original = httpx.AsyncClient
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setattr(
        httpx, "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(lambda req: httpx.Response(500))),
    )
    refs = [dict(raw="Jane Doe. A real paper about graphs. 2021.", title="A real paper about graphs", year=2021)]
    assert asyncio.run(clean_references_deepseek(refs)) == 1
    assert refs[0]["title"] == "A real paper about graphs"


def test_fetch_fuses_long_openalex_budget_429(local):
    import time
    from backend.sources import SourceUnavailable

    calls = []

    def handler(req):
        calls.append(str(req.url))
        return httpx.Response(
            429,
            headers={"Retry-After": "58360"},
            json={"error": "Rate limit exceeded", "reason": "daily_budget"},
        )

    async def run():
        t0 = time.monotonic()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            f = Fetch(client)
            for _ in range(3):
                try:
                    await f.get("https://api.openalex.org/works", {"search": "U-Net"})
                    raise AssertionError("should have raised SourceUnavailable")
                except SourceUnavailable:
                    pass
        return time.monotonic() - t0

    elapsed = asyncio.run(run())
    assert elapsed < 2 and len(calls) == 1


def test_fetch_paces_slots_without_blocking_requests(local):
    import time

    async def handler(req):
        await asyncio.sleep(0.3)
        return httpx.Response(200, text="ok")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            f = Fetch(client)
            t0 = time.monotonic()
            # Crossref 间隔 0.2s，10 个并发总耗时应远小于旧版全程串行锁的 10*0.3+9*0.2=4.8s
            await asyncio.gather(*(f.get("https://api.crossref.org/works", {"q": i}) for i in range(10)))
            return time.monotonic() - t0

    assert asyncio.run(run()) < 3.0


def test_arxiv_batch_ids_and_slot_release(local):
    atom = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/1706.03762v5</id>
        <published>2017-06-12T17:57:34Z</published>
        <title>Attention Is All You Need</title>
        <summary>Transformer paper abstract.</summary>
        <author><name>Ashish Vaswani</name></author>
      </entry>
    </feed>"""
    requests_seen = []

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: requests_seen.append(str(req.url)) or httpx.Response(200, text=atom))
        ) as client:
            f = Fetch(client)
            rows = await ArxivClient().batch_ids(f, ["1706.03762", "1706.03762"])
            assert list(rows) == ["1706.03762"] and rows["1706.03762"]["year"] == 2017
            assert rows["1706.03762"]["abstract"] == "Transformer paper abstract."
            assert len(requests_seen) == 1 and "id_list=1706.03762" in requests_seen[0]

            # 预约很远的时间槽后取消（模拟上层排队超时），未用槽位必须回收而不叠加额外间隔
            f.next["api.crossref.org"] = time.monotonic() + 30
            expected_slot = f.next["api.crossref.org"]
            task = asyncio.create_task(f.get("https://api.crossref.org/works", {"q": "never-sent"}))
            await asyncio.sleep(0.05)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            assert expected_slot - 1 < f.next["api.crossref.org"] <= expected_slot + 0.05

    import time
    asyncio.run(run())


def test_openalex_free_doi_lane_survives_metered_budget_429(local):
    from backend.sources import OpenAlexClient, SourceUnavailable

    seen = []

    def handler(req):
        seen.append((str(req.url.path), req.url.params.get("search")))
        if "search" in req.url.params:
            return httpx.Response(
                429,
                headers={"Retry-After": "53326"},
                json={"error": "Rate limit exceeded", "message": "Insufficient budget"},
            )
        return httpx.Response(
            200,
            json={
                "id": "https://openalex.org/W123",
                "title": "Deep learning",
                "publication_year": 2015,
                "authorships": [],
                "abstract_inverted_index": {"Deep": [0], "learning": [1]},
            },
        )

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            f = Fetch(client)
            try:
                await OpenAlexClient().lookup(f, {"title": "nonexistent search query", "raw": "x"})
            except SourceUnavailable:
                pass
            # search 计费通道熔断后再次 search 立即失败，不发请求
            try:
                await OpenAlexClient().lookup(f, {"title": "another search", "raw": "y"})
                raise AssertionError("expected SourceUnavailable on metered lane")
            except SourceUnavailable:
                pass
            # 单实体 DOI 免费通道不受 search 配额熔断影响，仍能补到摘要
            row = await OpenAlexClient().lookup(f, {"doi": "10.1038/nature14539", "title": "Deep learning"})
            assert row and row["abstract"] == "Deep learning" and row["openalex"] == "W123"

    asyncio.run(run())
    searches = [c for c in seen if c[1]]
    assert len(searches) == 1


def test_env_setting_reads_dotenv_for_openalex_key(local):
    from backend.sources import OpenAlexClient, env_setting

    with open(".env", "w", encoding="utf-8") as fh:
        fh.write("OPENALEX_KEY=test-oa-key-123\n")
    assert env_setting("OPENALEX_KEY") == "test-oa-key-123"

    params_seen = []

    def handler(req):
        params_seen.append(dict(req.url.params))
        return httpx.Response(200, json={"id": "https://openalex.org/W9", "title": "T"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            await OpenAlexClient().lookup(Fetch(client), {"doi": "10.1234/x"})

    asyncio.run(run())
    assert params_seen and params_seen[0].get("api_key") == "test-oa-key-123"


def test_analyze_global_budgets_and_skips_chinese_crossref(local, monkeypatch):
    import json as _json

    monkeypatch.setenv("PT_ROOT_BUDGET", "1.5")
    monkeypatch.setenv("PT_RESOLVE_BUDGET", "1.5")
    monkeypatch.setenv("PT_DEEP_BUDGET", "1.0")
    monkeypatch.setenv("PT_CLEAN_BUDGET", "1.0")
    monkeypatch.setenv("PT_ARXIV_BATCH_BUDGET", "1.0")
    monkeypatch.setenv("PT_SEARCH_TIMEOUT", "5")
    monkeypatch.setenv("PT_ID_TIMEOUT", "5")
    monkeypatch.setenv("PT_ARXIV_TITLE_MAX", "6")

    root_title = "Fast Bounded Bibliography Alignment Study"
    refs_text = "\n".join(
        f"[{i}] Smith J. A distinct research paper on graph networks number {i}. {2000 + i}."
        for i in range(1, 25)
    ) + "\n" + "\n".join(
        f"[{i}] 王攀, 田露. 中文机理研究论文第{i}号[J]. 某学报, 2024, 12(3): 1-8."
        for i in range(25, 35)
    )
    lines = refs_text.split("\n")
    pages = [
        f"{root_title}\nAuthors\nAbstract\nWe study bounded bibliography alignment with experiments.\n"
        "1. Methods\nWe propose an approach citing [1-5] and 王攀 的研究.\nReferences\n" + "\n".join(lines[:12]),
        "\n".join(lines[12:24]),
        "\n".join(lines[24:]),
    ]
    data = _make_pdf_pages(pages)

    cr_ref_queries = []
    cr_cn_queries = []

    async def handler(req):
        host = req.url.host
        params = req.url.params
        if host == "export.arxiv.org":
            if params.get("id_list") or params.get("max_results") == "1":
                return httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"/>')
            # 模拟 arXiv 慢标题搜索挂起 30 秒
            await asyncio.sleep(30)
            return httpx.Response(200, text='<feed xmlns="http://www.w3.org/2005/Atom"/>')
        if host == "api.crossref.org":
            if params.get("rows") == "1":
                return httpx.Response(
                    200,
                    json={
                        "message": {
                            "items": [
                                dict(
                                    title=[root_title],
                                    DOI="10.1234/root-fast",
                                    URL="https://doi.org/10.1234/root-fast",
                                    issued={"date-parts": [[2024]]},
                                )
                            ]
                        }
                    },
                )
            q = params.get("query.bibliographic", "")
            cr_ref_queries.append(q)
            if "中文机理研究" in q or "王攀" in q:
                cr_cn_queries.append(q)
            await asyncio.sleep(30)
            return httpx.Response(200, json={"message": {"items": []}})
        if host == "api.openalex.org":
            return httpx.Response(429, headers={"Retry-After": "99999"}, json={"error": "budget"})
        if host == "api.semanticscholar.org":
            return httpx.Response(429, json={"message": "Too Many Requests"})
        raise AssertionError(f"unexpected host {host}")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            t0 = time.monotonic()
            state = await analyze("budget-job", "", data, [], 6, True, lambda m: None, Fetch(client))
            elapsed = time.monotonic() - t0
            report = store.read("report", "budget-job")
            assert state in ("done", "partial")
            assert len(report["cards"]) == 6
            assert any("时间预算" in e for e in report["errors"])
            return elapsed

    elapsed = asyncio.run(run())
    assert elapsed < 12.0, f"analyze took {elapsed:.2f}s, expected well under budget"
    # 纯中文无 DOI 条目不应进入 Crossref 书目检索
    assert cr_cn_queries == []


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


def test_flash_original_quote_and_sparse_numbers(monkeypatch):
    from backend.contributions import generate
    import json

    async def mock_post(self, url, **kwargs):
        assert kwargs["json"]["model"] == "deepseek-flash"
        answer = dict(summary="本文提出了一种新的方法（Method）。\n显著提升了实验效果。", references=[9, 7])
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    parsed = dict(root=dict(title="Study", abstract="Original text."),
                  refs=[dict(title="B", numbers=[9]), dict(title="A", numbers=[2])])
    item = asyncio.run(generate(parsed))
    assert "\n" not in item["summary"] and "(Method)" not in item["summary"]
    assert item["related"] == [1]


def test_library_metadata_and_history_management():
    from backend.store import record_reading

    title = "Test Library Paper"
    store.save("parsed", "lib1", dict(root=dict(title=title, arxiv="1234.5678", authors=["A One"], refs=[]), refs=[]))
    record_reading("lib1", title)
    with TestClient(api.app) as client:
        assert client.get("/api/reading?saved=true").json() == []
        client.put("/api/collection/lib1?saved=true")
        patch = dict(
            title_zh="测试文献",
            category="预印本",
            tags=[
                {"name": "经典文献", "color": "#e06c60"},
                {"name": "经典文献", "color": "#bad"},
                {"name": "方法借鉴", "color": "not-a-color"},
            ],
            status="在读",
            importance=4,
            note="重点看方法部分",
            progress=40,
        )
        assert client.patch("/api/library/lib1", json=patch).status_code == 200
        item = client.get("/api/reading?saved=true").json()[0]
        assert item["title_zh"] == "测试文献" and item["category"] == "预印本"
        assert item["tags"] == [{"name": "经典文献", "color": "#e06c60"}, {"name": "方法借鉴", "color": "#08776f"}]
        assert item["status"] == "在读" and item["importance"] == 4 and item["note"] == "重点看方法部分"
        # Manual progress via PATCH is ignored (progress is automatic now).
        assert item["progress"] != 40 and item["saved"] is True and item["created_at"] > 0
        prev_read = item["read_at"]
        # Background analysis progress must not wipe user metadata.
        record_reading("lib1", title, touch=False)
        item2 = client.get("/api/reading?saved=true").json()[0]
        assert item2["tags"] == item["tags"] and item2["note"] == item["note"]
        assert abs(item2["read_at"] - prev_read) < 0.001
        # Opening updates reading time.
        opened = client.post("/api/reading/lib1/open").json()
        assert opened["ok"] and opened["read_at"] >= prev_read
        # Automatic reading progress from effective reading seconds.
        store.save("parsed", "lib2", dict(root=dict(
            title="P2", chunks=[{"page": i, "text": "abc def ghi"} for i in range(1, 11)], refs=[]
        ), refs=[]))
        record_reading("lib2", "P2")
        # Fresh unread item becomes 在读 once reading time arrives.
        client.patch("/api/library/lib2", json={"status": "未读"})
        r1 = client.post("/api/reading/lib2/progress", json={"seconds": 90}).json()
        assert r1["status"] == "在读" and r1["progress"] > 0
        # Immediate duplicate heartbeat is throttled by wall clock.
        r2 = client.post("/api/reading/lib2/progress", json={"seconds": 90}).json()
        assert r2["read_seconds"] - r1["read_seconds"] <= 10
        # Status controls terminal states and resets accumulation on 未读.
        done = client.patch("/api/library/lib2", json={"status": "已读"}).json()
        assert done["progress"] == 100
        reset = client.patch("/api/library/lib2", json={"status": "未读"}).json()
        assert reset["progress"] == 0
        assert client.post("/api/reading/missing-id/progress", json={"seconds": 10}).status_code == 404
        assert client.delete("/api/reading/lib2").status_code == 200
        # Invalid values rejected.
        assert client.patch("/api/library/lib1", json={"importance": 6}).status_code == 422
        assert client.patch("/api/library/lib1", json={"status": "随便"}).status_code == 422
        # Deleting a history item keeps it in saved collection.
        assert client.delete("/api/reading/lib1").status_code == 200
        assert client.get("/api/reading").json() == []
        assert len(client.get("/api/reading?saved=true").json()) == 1
        # Clear all history keeps saved collection untouched.
        record_reading("lib2", "Another paper")
        assert client.delete("/api/reading").json()["removed"] >= 1
        assert client.get("/api/reading").json() == []
        assert len(client.get("/api/reading?saved=true").json()) == 1


def test_library_groups_and_pinning():
    from backend.store import record_reading

    for pid, title in [("gp1", "Group Paper 1"), ("gp2", "Group Paper 2")]:
        store.save("parsed", pid, dict(root=dict(title=title, authors=[], refs=[]), refs=[]))
        record_reading(pid, title)
    with TestClient(api.app) as client:
        assert client.get("/api/groups").json() == {"groups": []}
        for pid in ("gp1", "gp2"):
            assert client.put(f"/api/collection/{pid}?saved=true").status_code == 200

        # Create groups and validate duplicates / reserved names / empty names.
        assert client.post("/api/groups", json={"name": " 大模型推理 "}).json() == {"groups": ["大模型推理"]}
        assert client.post("/api/groups", json={"name": "精读"}).json() == {"groups": ["大模型推理", "精读"]}
        assert client.post("/api/groups", json={"name": "大模型推理"}).status_code == 422
        assert client.post("/api/groups", json={"name": "所有"}).status_code == 422
        assert client.post("/api/groups", json={"name": "   "}).status_code == 422

        # Move & pin; group must exist.
        assert client.patch("/api/library/gp1", json={"group": "不存在"}).status_code == 422
        assert client.patch("/api/library/gp1", json={"group": "精读", "pinned": True}).status_code == 200
        items = {it["id"]: it for it in client.get("/api/reading?saved=true").json()}
        assert items["gp1"]["group"] == "精读" and items["gp1"]["pinned"] is True
        assert items["gp2"]["group"] == "" and items["gp2"]["pinned"] is False

        # Rename group updates member papers without losing pinned status.
        r = client.patch("/api/groups", json={"old": "精读", "name": "精读笔记"})
        assert r.status_code == 200 and r.json()["groups"] == ["大模型推理", "精读笔记"]
        items = {it["id"]: it for it in client.get("/api/reading?saved=true").json()}
        assert items["gp1"]["group"] == "精读笔记" and items["gp1"]["pinned"] is True
        assert client.patch("/api/groups", json={"old": "不存在", "name": "x"}).status_code == 404
        assert client.patch("/api/groups", json={"old": "精读笔记", "name": "大模型推理"}).status_code == 422

        # Delete group keeps papers in saved list and clears their group.
        assert client.delete("/api/groups", params={"name": "精读笔记"}).status_code == 200
        assert client.get("/api/groups").json() == {"groups": ["大模型推理"]}
        items = {it["id"]: it for it in client.get("/api/reading?saved=true").json()}
        assert set(items) == {"gp1", "gp2"} and items["gp1"]["group"] == ""
        assert items["gp1"]["pinned"] is True

        # Unpin explicitly with false.
        assert client.patch("/api/library/gp1", json={"pinned": False}).status_code == 200
        items = {it["id"]: it for it in client.get("/api/reading?saved=true").json()}
        assert items["gp1"]["pinned"] is False


def test_upload_persists_pdf_and_range_serving(monkeypatch):
    """上传 PDF 原件落盘；即使后台分析失败也能直接读本地原件并支持 Range。"""
    async def failing_analyze(id, *args):
        raise RuntimeError("network down in test")

    monkeypatch.setattr(api, "analyze", failing_analyze)
    raw = pdf()
    with TestClient(api.app) as client:
        job_id = client.post(
            "/api/jobs", files={"file": ("local.pdf", raw)}, data={"online": "false"}
        ).json()["id"]
        stored = api.local_pdf_path(job_id)
        assert stored and stored.is_file() and stored.read_bytes() == raw
        # 等后台任务失败，验证原件查看不依赖分析成功
        for _ in range(100):
            if client.get(f"/api/jobs/{job_id}").json()["status"] == "failed":
                break
            time.sleep(0.02)
        assert client.get(f"/api/jobs/{job_id}").json()["status"] == "failed"

        res = client.get(f"/api/pdf/{job_id}")
        assert res.status_code == 200 and res.content == raw
        assert res.headers["content-type"].startswith("application/pdf")
        assert res.headers["accept-ranges"] == "bytes"

        part = client.get(f"/api/pdf/{job_id}", headers={"Range": "bytes=0-4"})
        assert part.status_code == 206 and part.content == raw[:5]
        assert part.headers["content-range"] == f"bytes 0-4/{len(raw)}"

        bad_range = client.get(f"/api/pdf/{job_id}", headers={"Range": f"bytes={len(raw) + 100}-"})
        assert bad_range.status_code == 416

        dl = client.get(f"/api/pdf/{job_id}?download=true")
        assert dl.status_code == 200 and "attachment" in dl.headers["content-disposition"]

        info = client.get(f"/api/paper/{job_id}").json()
        assert info["has_local_pdf"] is True
        # 路径穿越防护
        assert client.get("/api/pdf/..%2F..%2Fetc%2Fpasswd").status_code in (404, 422)


def test_attach_pdf_to_existing_job_and_annotations():
    """旧任务补传原文：不重跑分析、不丢标签/分组/备注，批注可持久化读写。"""
    pid = "oldjob001"
    raw = pdf()
    store.save("job", pid, dict(status="done", message="分析完成"))
    store.save("parsed", pid, dict(root=dict(title="Old Paper", authors=[], chunks=[]), refs=[]))
    with TestClient(api.app) as client:
        client.put(f"/api/collection/{pid}?saved=true")
        r_patch = client.patch(
            f"/api/library/{pid}",
            json={"tags": [{"name": "精读", "color": "#08776f"}], "note": "保留我", "importance": 4},
        )
        assert r_patch.status_code == 200
        # 补传前无本地原件
        assert client.get(f"/api/paper/{pid}").json()["has_local_pdf"] is False
        assert client.get(f"/api/pdf/{pid}").status_code == 404

        # 非 PDF / 不存在任务拒绝
        assert client.post(f"/api/jobs/{pid}/pdf", files={"file": ("a.txt", b"hello")}).status_code == 422
        assert client.post("/api/jobs/missingjob/pdf", files={"file": ("a.pdf", raw)}).status_code == 404

        res = client.post(f"/api/jobs/{pid}/pdf", files={"file": ("orig.pdf", raw)})
        assert res.status_code == 200 and res.json()["has_local_pdf"] is True
        assert client.get(f"/api/pdf/{pid}").content == raw
        assert client.get(f"/api/paper/{pid}").json()["has_local_pdf"] is True

        items = {it["id"]: it for it in client.get("/api/reading?saved=true").json()}
        assert items[pid]["note"] == "保留我" and items[pid]["importance"] == 4
        assert items[pid]["tags"][0]["name"] == "精读"
        assert client.get(f"/api/jobs/{pid}").json()["status"] == "done"

        # 批注读写
        assert client.get(f"/api/pdf/{pid}/annotations").json() == {"annotations": []}
        annots = [{"id": "a1", "type": "highlight", "color": "#ffd400", "pageIndex": 0, "text": "approach"}]
        assert client.put(f"/api/pdf/{pid}/annotations", json=annots).json() == {"saved": True}
        assert client.get(f"/api/pdf/{pid}/annotations").json() == annots
        assert client.put("/api/pdf/missingjob/annotations", json=annots).status_code == 404


def test_upload_collects_and_generates_contributions(monkeypatch):
    from backend import contributions

    async def parsed(*args):
        return "partial"

    async def generate(data):
        return {"summary": "本文提出了一种新方法。", "related": []}

    monkeypatch.setattr(api, "analyze", parsed)
    monkeypatch.setattr(contributions, "generate", generate)
    with TestClient(api.app) as client:
        for online in (False, True):
            job = client.post("/api/jobs", files={"file": ("study.pdf", pdf())},
                              data={"online": online}).json()["id"]
            assert client.get(f"/api/paper/{job}").json()["saved"]
            for _ in range(100):
                if store.read("job", job)["status"] == "partial" and not store.read("ai_pending", job):
                    break
                time.sleep(0.02)
            assert bool(store.read("contributions", job)) == online
            assert store.read("job", job)["status"] == "partial"


def test_chat_includes_page_and_attachment(monkeypatch):
    import json
    from backend import chat

    def reply(url, **kwargs):
        messages = kwargs["json"]["messages"]
        material = json.loads(messages[1]["content"])
        assert "[第1页]" in material["text"]
        assert material["attachments"][0]["text"] == "note 123"
        assert messages[-1]["content"] == "请解释"
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": "说明"}}]})

    monkeypatch.setattr(chat, "api_key", lambda: "test")
    monkeypatch.setattr(chat.httpx, "post", reply)
    store.save("parsed", "demo", {"root": LocalFallback.parse(pdf())})
    with TestClient(api.app) as client:
        data = {"question": "请解释"}
        res = client.post("/api/chat/demo", data=data, files={"files": ("a.txt", b"note 123")})
        assert res.json() == {"answer": "说明"}
        assert client.post("/api/chat/demo", data=data, files={"files": ("a.bin", b"x")}).status_code == 422
        assert client.post("/api/chat/demo", data={**data, "history": '[{"role":"system","content":"x"}]'}).status_code == 422


def test_nested_groups_multi_membership_and_merge():
    for pid in ["alpha", "beta"]:
        store.record_reading(pid, pid)
        store.save_library_meta(pid, {"note": "保留", "read_seconds": 86}, create_saved=True)
    with TestClient(api.app) as client:
        for name, parent in [("课程", ""), ("精读", "课程"), ("作业", ""), ("归档", "")]:
            assert client.post("/api/groups", json={"name": name, "parent": parent}).is_success
        assert client.patch("/api/groups", json={"old": "课程", "name": "课程", "parent": "精读"}).status_code == 422
        assert client.patch("/api/groups", json={"old": "作业", "name": "作业", "shift": -1}).json()["groups"][0] == "作业"

        def change(action, target="", source="", ids=None):
            return client.post("/api/library/groups", json={
                "ids": ids or ["alpha", "beta"], "action": action, "target": target, "source": source})

        assert change("add", "课程").is_success
        assert change("add", "课程").is_success
        assert change("add", "精读").is_success
        assert change("add", "无此组").status_code == 422
        assert change("clear", ids=["alpha", "missing"]).status_code == 409
        assert store.read("saved", "alpha")["groups"] == ["课程", "精读"]
        assert change("move", "作业", "课程", ["alpha"]).is_success
        assert store.read("saved", "alpha")["groups"] == ["精读", "作业"]
        assert change("remove", source="作业", ids=["alpha"]).is_success
        tree = client.patch("/api/groups", json={"old": "课程", "name": "研究"}).json()
        assert tree["parents"] == {"精读": "研究"}
        assert client.delete("/api/groups", params={"name": "研究", "merge": "归档"}).is_success
        assert not client.get("/api/groups").json().get("parents")
        for kind in ["reading", "saved"]:
            assert store.read(kind, "alpha")["groups"] == ["精读"]
            assert store.read(kind, "beta")["groups"] == ["归档", "精读"]
        assert change("clear").is_success
        for item in store.reading_items(True):
            assert not item["groups"] and item["note"] == "保留" and item["read_seconds"] == 86


def test_group_upload_and_chat_storage():
    with TestClient(api.app) as client:
        client.post("/api/groups", json={"name": "待读"})
        data = {"online": False, "group": "待读"}
        pid = client.post("/api/jobs", data=data, files={"file": ("paper.pdf", pdf())}).json()["id"]
        assert store.read("saved", pid)["groups"] == ["待读"]
        assert client.post("/api/jobs", data={**data, "group": "不存在"},
                           files={"file": ("paper.pdf", pdf())}).status_code == 422
        endpoint = "/api/chat/" + pid
        messages = [{"role": "user", "content": "请解释"}, {"role": "assistant", "content": "第1页"}]
        assert client.put(endpoint, json=messages).is_success
        assert client.get(endpoint).json() == messages
        assert client.get("/api/chat/other").json() == []
        assert client.put(endpoint, json=[]).is_success
        assert client.get(endpoint).json() == []


def test_local_preview_does_not_record_a_read_or_fetch_online():
    pid = "preview01"
    store.save("parsed", pid, dict(root=dict(title="Preview", authors=[]), refs=[]))
    with TestClient(api.app) as client:
        url = f"/api/pdf/{pid}/preview"
        assert client.get(url).status_code == 404
        api.save_local_pdf(pid, pdf())
        preview = client.get(url)
        assert preview.status_code == 200
        assert preview.headers["content-type"] == "image/png"
        thumb = pymupdf.Pixmap(preview.content)
        assert thumb.width == 720
        assert not client.get("/api/reading").json()
        client.put(f"/api/collection/{pid}?saved=true")
        assert client.get("/api/reading?saved=true").json()[0]["has_local_pdf"]
        api.save_local_pdf(pid, b"%PDF-broken")
        assert client.get(url).status_code == 422

def test_library_preview_uses_only_existing_remote_cache(monkeypatch):
    pid, url = "cached01", "https://arxiv.org/pdf/1706.03762"
    store.save("parsed", pid, dict(root=dict(title="Cached", authors=[], pdf=url), refs=[]))
    with TestClient(api.app) as client:
        async def offline(*args, **kwargs):
            raise RuntimeError("offline in test")

        monkeypatch.setattr(api.app.state.fetch, "get", offline)
        client.put(f"/api/collection/{pid}?saved=true")
        preview = f"/api/pdf/{pid}/preview"
        assert client.get(preview).status_code == 404
        cached = api.pdf_path(url)
        cached.parent.mkdir(exist_ok=True)
        cached.write_bytes(pdf())
        item = client.get("/api/reading?saved=true").json()[0]
        assert item["has_cached_pdf"] and not item["has_local_pdf"]
        assert client.get(preview).headers["content-type"] == "image/png"
        # 收藏文献在预览命中缓存后会自动固化到本地 pdfs/{id}.pdf
        assert api.local_pdf_path(pid).is_file()
        assert client.get("/api/reading").json() == []


def test_parse_ignores_word_metadata_and_extracts_page_title_authors():
    with pymupdf.open() as doc:
        doc.set_metadata({"title": "Microsoft Word - 1温忠麟jz14-077-主编特邀_new_.doc", "author": "Administrator"})
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 30, 560, 60), "DOI: 10.3724/SP.J.1042.2014.00731", fontname="china-s", fontsize=8)
        page.insert_textbox(pymupdf.Rect(40, 80, 560, 120), "中介效应分析：方法和模型发展*", fontname="china-s", fontsize=17)
        page.insert_textbox(pymupdf.Rect(40, 130, 560, 155), "温忠麟 1,2 叶宝娟 3", fontname="china-s", fontsize=12)
        page.insert_textbox(pymupdf.Rect(40, 160, 560, 185), "(1 华南师范大学心理学院, 广州 510631)", fontname="china-s", fontsize=9)
        page.insert_textbox(
            pymupdf.Rect(40, 200, 560, 760),
            "摘要 在心理学和其他社科研究领域，大量实证文章建立中介效应模型。\n关键词 中介效应；间接效应\n" + "正文内容。" * 60,
            fontname="china-s", fontsize=9,
        )
        raw = doc.tobytes()
    parsed = LocalFallback.parse(raw)
    assert parsed["title"] == "中介效应分析：方法和模型发展"
    assert parsed["authors"] == ["温忠麟", "叶宝娟"]
    assert parsed["doi"] == "10.3724/sp.j.1042.2014.00731"


def test_history_deduplication_and_saved_open_moves_to_top():
    store.save("parsed", "p1", dict(root=dict(title="Alpha Study", doi="10.1000/alpha", authors=["张三", "李四"]), refs=[]))
    store.save("parsed", "p1_dup", dict(root=dict(title="Alpha Study", doi="10.1000/alpha", authors=["张三", "李四"]), refs=[]))
    store.save("parsed", "p2", dict(root=dict(title="Beta Study", doi="10.1000/beta", authors=["王五"]), refs=[]))
    with TestClient(api.app) as client:
        store.record_reading("p1", "Alpha Study")
        client.put("/api/collection/p1?saved=true")
        time.sleep(0.02)
        store.record_reading("p2", "Beta Study")
        client.put("/api/collection/p2?saved=true")
        # 再次记录同一篇论文的另一任务 ID，阅读历史应自动去重且移到最前。
        time.sleep(0.02)
        store.record_reading("p1_dup", "Alpha Study")
        history = client.get("/api/reading").json()
        assert len(history) == 2
        assert history[0]["title"] == "Alpha Study"
        assert history[1]["title"] == "Beta Study"

        # 在「我的文献」中重新点击打开较早收藏的 p1 后，p1 应跃升到最前面。
        time.sleep(0.02)
        assert client.post("/api/reading/p1/open").status_code == 200
        saved = client.get("/api/reading?saved=true").json()
        assert [x["id"] for x in saved] == ["p1", "p2"]


def test_apa_unnumbered_chinese_and_english_refs_and_pdf_outline():
    raw = _make_pdf_pages([
        "1 引言\n本文介绍中介效应分析的发展。\n1.1 检验流程\n逐步法与抽样法对比。\n2 模型发展\n多种扩展模型。\n"
        "参考文献\n"
        "方杰, 温忠麟, 张敏强, 任皓. (2014). 基于结构方程模型\n的多层中介效应分析. 心理科学进展, 22, 530–539.\n"
        "温忠麟, 叶宝娟. (2014). 有调节的中介模型检验方法: 竞争还是替补? 心理学报, 46, 714–726.\n"
        "Baron,\nR.\nM.,\n&\nKenny,\nD.\nA.\n(1986). The moderator-mediator variable distinction in social psychological research. Journal of Personality and Social Psychology, 51, 1173–1182.\n"
        "Hayes, A. F. (2009). Beyond Baron and Kenny: Statistical mediation analysis in the new millennium. Communication Monographs, 76, 408–420.\n"
    ])
    parsed = LocalFallback.parse(raw)
    refs = parsed["refs"]
    assert len(refs) == 4
    assert refs[0]["title"] == "基于结构方程模型的多层中介效应分析" and refs[0]["year"] == 2014
    assert refs[1]["title"] == "有调节的中介模型检验方法: 竞争还是替补" and refs[1]["year"] == 2014
    assert refs[2]["title"] == "The moderator-mediator variable distinction in social psychological research" and refs[2]["year"] == 1986
    assert refs[3]["title"] == "Beyond Baron and Kenny: Statistical mediation analysis in the new millennium" and refs[3]["year"] == 2009

    # 验证无内嵌书签 PDF 的自动章节目录接口。
    store.save("parsed", "ol01", dict(root=dict(title="Test", authors=[]), refs=[]))
    api.save_local_pdf("ol01", raw)
    with TestClient(api.app) as client:
        res = client.get("/api/pdf/ol01/outline")
        assert res.status_code == 200
        titles = [x["title"] for x in res.json()["items"]]
        assert any("1 引言" in t for t in titles) and any("1.1 检验流程" in t for t in titles)
        assert any("参考文献" in t for t in titles)


def test_cn_abstract_no_colon_year_and_acl_initials_refs():
    raw = _make_pdf_pages([
        "心理科学进展 2014, Vol. 22, No. 5, 731–745\n"
        "摘要 本文系统总结了中介效应分析的最新方法与模型发展，给出完整检验流程。\n"
        "关键词中介效应; 间接效应; 逐步法\n"
        "分类号 B841\n"
        "1 引言\n正文段落。\n"
        "References\n"
        "[Socher et al.2013a] Richard Socher, Alex Perelygin, and Jean Wu. Recursive deep models for semantic compositionality. In EMNLP, 2013.\n"
        "[Bahdanau et al.2015] Dzmitry Bahdanau, Kyunghyun Cho, and Yoshua Bengio. Neural machine translation by jointly learning to align and translate. In ICLR, 2015.\n"
        "[Bell et al.2014] Bell, S., Upchurch, P., Snavely, N., and Bala, K. Material recognition in the wild. In CVPR, 2014.\n"
    ])
    parsed = LocalFallback.parse(raw)
    assert "关键词" not in parsed["abstract"] and "分类号" not in parsed["abstract"]
    assert parsed["year"] == 2014
    assert len(parsed["refs"]) == 3
    assert parsed["refs"][2]["title"] == "Material recognition in the wild"


def test_chat_streaming_sse(monkeypatch):
    from contextlib import contextmanager
    import json
    from backend import chat

    class FakeStream:
        def raise_for_status(self):
            pass

        def iter_lines(self):
            yield 'data: ' + json.dumps({"choices": [{"delta": {"content": "你好"}}]})
            yield 'data: ' + json.dumps({"choices": [{"delta": {"content": "，见第2页"}}]})
            yield 'data: [DONE]'

    @contextmanager
    def fake_stream(method, url, **kwargs):
        assert kwargs["json"]["stream"] is True
        yield FakeStream()

    monkeypatch.setattr(chat, "api_key", lambda: "test")
    monkeypatch.setattr(chat.httpx, "stream", fake_stream)
    store.save("parsed", "stream-demo", {"root": LocalFallback.parse(pdf())})
    with TestClient(api.app) as client:
        res = client.post("/api/chat/stream-demo", data={"question": "请总结", "stream": "true"})
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/event-stream")
        assert '"delta": "你好"' in res.text
        assert '"delta": "，见第2页"' in res.text
        assert "data: [DONE]" in res.text


def test_explain_author_and_keyword(monkeypatch):
    from contextlib import contextmanager
    import json
    from backend import chat

    seen = []

    class FakeStream:
        def raise_for_status(self):
            pass

        def iter_lines(self):
            yield 'data: ' + json.dumps({"choices": [{"delta": {"content": "简明解释"}}]})
            yield 'data: [DONE]'

    @contextmanager
    def fake_stream(method, url, **kwargs):
        seen.append(kwargs["json"]["messages"])
        assert kwargs["json"]["max_tokens"] <= 300
        yield FakeStream()

    monkeypatch.setattr(chat, "api_key", lambda: "test")
    monkeypatch.setattr(chat.httpx, "stream", fake_stream)
    store.save("parsed", "exp-demo", {"root": dict(title="Attention Is All You Need", abstract="Transformer architecture.", authors=["Ashish Vaswani"], keywords=["Transformer"])})
    with TestClient(api.app) as client:
        r1 = client.post("/api/explain/exp-demo", json={"kind": "keyword", "text": "Transformer"})
        assert r1.status_code == 200 and '"delta": "简明解释"' in r1.text
        r2 = client.post("/api/explain/exp-demo", json={"kind": "author", "text": "Ashish Vaswani"})
        assert r2.status_code == 200 and '"delta": "简明解释"' in r2.text
        assert "Attention Is All You Need" in seen[0][1]["content"]
        assert client.post("/api/explain/missing", json={"kind": "keyword", "text": "x"}).status_code == 404
