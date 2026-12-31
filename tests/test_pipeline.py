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
        answer = dict(contributions=[dict(title="方法", sentence=0, references=[9, 7], explanation="解读")])
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": json.dumps(answer)}}]})

    monkeypatch.setenv("DEEPSEEK_API_KEY", "test")
    monkeypatch.setattr(httpx.AsyncClient, "post", mock_post)
    parsed = dict(root=dict(title="Study", abstract="Original text."),
                  refs=[dict(title="B", numbers=[9]), dict(title="A", numbers=[2])])
    item = asyncio.run(generate(parsed))[0]
    assert item["quote"]["text"] == "Original text."
    assert item["related"] == [1]
