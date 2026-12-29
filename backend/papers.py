"""Bibliographic identity, PDF extraction and citation contexts."""

import re
import unicodedata

import pymupdf

DOI = r'10\.\d{4,9}/[^\s<>"\]]+'
ARX = r"(?:[a-z-]+(?:\.[a-z]+)?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?"


def norm(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s).casefold())


def identifiers(s):
    ids = {}
    if m := re.search(DOI, s, re.I):
        ids["doi"] = m[0].lower().rstrip(".,;)")
    if m := re.search(
        r"(?:^|arxiv[:. ]+|abs/|arxiv.org/(?:abs|pdf)/)\s*(" + ARX + r")\b", s, re.I
    ):
        ids["arxiv"] = re.sub("v[0-9]+$", "", m[1].lower())
    if m := re.fullmatch(r"(?:https?://openalex.org/)?(W\d+)", s, re.I):
        ids["openalex"] = m[1].upper()
    if m := re.fullmatch(r"(?:openalex:\s*)?(W\d+)", s, re.I):
        ids["openalex"] = m[1].upper()
    if m := re.fullmatch(
        r"(?:(?:s2|semantic ?scholar):\s*|https?://(?:www\.)?semanticscholar.org/paper/(?:[^/]+/)?)?([a-f0-9]{40})/?",
        s,
        re.I,
    ):
        ids["s2"] = m[1].lower()
    if m := re.fullmatch(r"(?:corpusid:|s2:)\s*(\d+)", s, re.I):
        ids["s2"] = "CorpusId:" + m[1]
    return ids


def author_key(name):
    words = name.casefold().split()
    return (norm(words[-1]), words[0][0]) if words else None


def same(a, b):
    # A preprint DOI and the venue DOI can point to the same arXiv version.
    if a.get("arxiv") and a["arxiv"] == b.get("arxiv"):
        return True
    for key in ("doi", "arxiv", "openalex", "s2"):
        if a.get(key) and b.get(key):
            return a[key] == b[key]
    return bool(
        a.get("year")
        and a["year"] == b.get("year")
        and a.get("authors")
        and b.get("authors")
        and author_key(a["authors"][0]) == author_key(b["authors"][0])
        and norm(a["title"]) == norm(b["title"])
    )


def merge(a, b):
    for k, v in b.items():
        if k == "doi" and a.get(k) and v and a[k] != v:
            a["alternate_dois"] = sorted(set(a.get("alternate_dois", []) + [v]))
        elif k == "authors" and v and len(v) > len(a.get(k, [])):
            a[k] = v
        elif k in ("sources", "keywords", "urls", "numbers", "oa", "edges"):
            a[k] = list(dict.fromkeys(a.get(k, []) + v))
        elif v and (
            not a.get(k) or (k == "title" and a.get("raw") and not b.get("raw"))
        ):
            a[k] = v
    return a


def unique(rows):
    result = []
    for row in rows:
        found = next((p for p in result if same(p, row)), None)
        if found:
            merge(found, row)
        else:
            result.append(row)
    return result


def level(p):
    if p.get("chunks"):
        return "full_text_ready"
    return "abstract_only" if p.get("abstract") else "metadata_only"


def reference(raw, n):
    raw = " ".join(re.sub(r"(?<=\w)-\s*\n(?=[a-z])", "", raw).split())
    years = re.findall(r"(?<![\d:–-])(?:19|20)\d{2}(?![\d–-])", raw)
    author = re.split(r",| and |\.\s+(?=[A-Z])", raw)[0]
    authors = [author] if len(author.split()) in (2, 3, 4) else []
    parts = re.split(r"\.\s+(?=[A-Z\u4e00-\u9fff])", raw)
    quoted = re.search('[“"](.+?)[”"]', raw)
    title = (
        quoted[1]
        if quoted
        else next(
            (x for x in parts[1:] if len(x) > 12 and not x.startswith("In ")), raw
        )
    )
    title = re.split(r"[?!] In |\. (?:arXiv|CoRR)", title)[0]
    return dict(
        title=title,
        raw=raw,
        year=int(years[-1]) if years else None,
        authors=authors,
        numbers=[n],
        sources=["bibliography"],
        **identifiers(raw),
    )


def contexts(p, ref):
    nums = set(ref.get("numbers", []))
    author = (ref.get("authors") or [ref.get("raw", "").split(",")[0]])[0].split()
    surname = author[-1] if author else ""
    hits = []
    for c in p.get("chunks", []):
        for m in re.finditer(r"\[([0-9, –\-]+)\]", c["text"]):
            if any(
                int(x) <= n <= int(y or x)
                for x, y in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", m[1])
                for n in nums
            ):
                hits.append(
                    dict(
                        page=c["page"],
                        section=c["section"],
                        text=c["text"][max(0, m.start() - 130) : m.end() + 130],
                    )
                )
        if surname and ref.get("year"):
            for m in re.finditer(
                r"\b" + re.escape(surname) + r"\b.{0,35}?" + str(ref["year"]),
                c["text"],
                re.I,
            ):
                hits.append(
                    dict(
                        page=c["page"],
                        section=c["section"],
                        text=c["text"][max(0, m.start() - 100) : m.end() + 100],
                    )
                )
    return hits


class LocalFallback:
    @staticmethod
    def parse(data):
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or len(doc) > 300:
                raise ValueError("PDF 加密或超过 300 页")
            meta = doc.metadata
            spans = [
                (s["size"], s["text"].strip())
                for b in doc[0].get_text("dict", flags=0)["blocks"]
                for line in b["lines"]
                if line["dir"][0] > 0.9
                for s in line["spans"]
                if s["text"].strip()
            ]
            largest = max(spans, default=(0, ""))[1]
            pages = [page.get_text() for page in doc]
        text = "\n".join(pages)
        if not text.strip():
            raise ValueError("没有可提取的文字，请上传文字版 PDF")
        heading = re.search(
            r"(?im)^\s*(?:\d+\.?\s*)?(?:references|bibliography|参考文献)\s*$", text
        )
        bib = (
            re.split(
                r"(?im)^\s*(?:appendix|附录|acknowledgements)\b", text[heading.end() :]
            )[0]
            if heading
            else ""
        )
        pieces = re.split(r"(?m)^\s*(?:\[(\d+)\]|(\d+)\.)\s+", bib)
        refs = [
            reference(pieces[i + 2], int(pieces[i] or pieces[i + 1]))
            for i in range(1, len(pieces), 3)
            if pieces[i + 2].strip()
        ]
        if not refs and bib.strip():
            rows = re.split(r"\n(?=[A-Z][\w-]+,? [^\n]{0,100}(?:19|20)\d\d)", bib)
            refs = [reference(r, None) for r in rows if r.strip()]
            for r in refs:
                r["numbers"] = []
        chunks = []
        section = "正文"
        for i, page in enumerate(pages, 1):
            end = re.search(
                r"(?im)^\s*(?:\d+\.?\s*)?(?:references|bibliography|参考文献)\s*$", page
            )
            body = page[: end.start()] if end else page
            for j, s in enumerate(
                re.split(
                    r"(?im)^\s*(?:\d+(?:\.\d+)*\.?\s*)?(abstract|摘要|introduction|引言|related work|method\w*|方法|experiments?|实验|results|conclusions?|结论|limitations)\s*$",
                    body,
                )
            ):
                if j % 2:
                    section = s.lower()
                    continue
                s = " ".join(s.split())
                # Prefer a sentence boundary so evidence and citation markers stay together.
                while s:
                    end_at = len(s)
                    if end_at > 1100:
                        split = max(
                            s.rfind(stop, 0, 1100) for stop in (". ", "。", "? ", "! ")
                        )
                        end_at = split + 1 if split >= 450 else 1100
                    chunks.append(dict(page=i, section=section, text=s[:end_at]))
                    s = s[end_at:].lstrip()
            if end:
                break
        if not chunks:
            raise ValueError("缺少论文正文")
        first = next(x.strip() for x in text.splitlines() if x.strip())
        kw = re.search(r"(?im)^(?:keywords|关键词)\s*[:：—-]?\s*(.+)", text[:5000])
        authors = [
            x.strip() for x in re.split("[;,，]", meta.get("author") or "") if x.strip()
        ]
        if not authors:
            authors = re.findall(
                r"^([\w.-]+(?: [\w.-]+){1,3})[∗*†‡]+\s*$", pages[0], re.M
            )
        inline = re.search(
            r"(?ims)^\s*(?:摘\s*要|abstract)\s*[:：—-]\s*(.+?)(?=\n\s*(?:关键词|keywords|1[ .]|introduction)|\Z)",
            pages[0],
        )
        return dict(
            abstract=" ".join(inline[1].split()) if inline else "",
            title=meta.get("title") or largest or first,
            authors=authors,
            keywords=re.split("[,;，；]", kw[1]) if kw else [],
            chunks=chunks,
            refs=refs,
            bibliography=bib,
            sources=["upload"],
            **identifiers(
                next(
                    (x for x in pages[0].splitlines() if re.match(r"(?i)^arxiv:", x)),
                    "",
                )
            ),
        )
