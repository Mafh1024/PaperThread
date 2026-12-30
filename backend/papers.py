"""Bibliographic identity, PDF extraction and citation contexts."""

import re
import unicodedata
from difflib import SequenceMatcher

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


def surname_key(name):
    # PDF 可能把重音拆成独立字符，例如 Mont´ufar 与 Montúfar。
    return norm("".join(c for c in unicodedata.normalize("NFKD", name)
                        if not unicodedata.combining(c)))


def select_reference(ref, candidates):
    """书目候选必须同时核对题名、首作者、年份。歧义留给用户核对。"""
    raw = ref["raw"]
    title = norm(ref["title"])
    # 避免把标题前缀或文末出现的另一篇论文当作本条题名。
    first_part = norm(ref["title"].split(". ", 1)[0])
    lead = re.split(r",| and | & |\bet al\b", raw, maxsplit=1)[0]
    lead = re.split(r"(?<!\b[A-Z])\.\s+(?=[A-Z])", lead)[0]
    words = lead.split()
    ranked = []
    for row in candidates:
        shared = [k for k in ("doi", "arxiv", "openalex", "s2") if ref.get(k) and row.get(k)]
        if any(ref[k] != row[k] for k in shared):
            continue
        name = norm(row.get("title") or "")
        authors = row.get("authors")
        if not name or not authors or not authors[0].strip() or not row.get("year") or not ref.get("year"):
            continue
        surname = surname_key(authors[0].split()[-1])
        if not words or not surname or surname != surname_key(words[-1]):
            continue
        if len(words) > 1 and len(authors[0].split()) > 1 and norm(words[0])[:1] != norm(authors[0])[:1]:
            continue
        gap = abs(row["year"] - ref["year"])
        exact = name == title or (len(name) >= 15 and name == first_part)
        if not exact and (name.startswith(title) or title.startswith(name)):
            continue
        if gap > 1 or (gap and (not exact or len(name) < 18)):
            continue
        if not exact:
            if min(len(title), len(name)) < 25 or re.findall(r"\d+", name) != re.findall(r"\d+", title):
                continue
            # 只容许轻微排版差异，禁止把副标题、续篇和勘误当原作。
            if abs(len(name) - len(title)) > 2 or SequenceMatcher(None, title, name).ratio() < 0.97:
                continue
        # 题录年份可能沿用初稿，优先采用出版日期与原文一致的候选。
        dated = (row.get("date") or "")[:4] == str(ref["year"])
        ranked.append(((bool(shared), exact, -gap, dated), row))
    if not ranked:
        return None
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    score, best = ranked[0]
    for rank, other in ranked[1:]:
        if rank != score or same(best, other):
            continue
        # 同年同题名且作者顺序一致时，正式出版物优先于预印本。
        def surnames(p):
            return [surname_key(a.split()[-1]) for a in p["authors"] if a.strip()]

        if (len(best["authors"]) < 2 or surnames(best) != surnames(other)
                or bool(best.get("arxiv")) == bool(other.get("arxiv"))):
            return None
        if best.get("arxiv"):
            best = other
    return best


def same(a, b):
    for key in ("doi", "arxiv", "openalex", "s2"):
        if a.get(key) and b.get(key):
            if a[key] != b[key]:
                return False
    if any(a.get(k) and b.get(k) for k in ("doi", "arxiv", "openalex", "s2")):
        return True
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
            not a.get(k) or (k == "title" and a.get("raw") and not b.get("raw") and norm(v) in norm(a["raw"]))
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
    author = re.split(r",| and |(?<!\b[A-Z])\.\s+(?=[A-Z])", raw)[0]
    authors = [author] if len(author.split()) in (2, 3, 4) or (not n and author) else []
    parts = re.split(r"\.\s+(?=[A-Z\u4e00-\u9fff])", raw if not n else re.sub(r"\b([A-Z])\. (?=[A-Z])", r"\1 ", raw))
    quoted = re.search('[“"](.+?)[”"]', raw)
    title = (
        quoted[1]
        if quoted
        else next(
            (x for x in parts[1:] if len(x) > 12 and not x.startswith("In ")), raw
        )
    )
    title = re.split(r"[?!] In |\. (?:arXiv|CoRR)", title)[0]
    # 姓氏在前的会议格式，以及 Fast R-CNN 等短题名。
    if not quoted and ".: " in raw:
        title = raw.split(".: ", 1)[1].split(". In:")[0].split(". In ")[0]
    elif not quoted and len(parts) > 2 and parts[2].startswith("In ") and len(parts[1]) >= 5:
        title = parts[1]
    return dict(
        title=title,
        raw=raw,
        year=int(years[-1]) if years else None,
        authors=authors,
        numbers=[n] if n else [],
        sources=["bibliography"],
        **identifiers(raw),
    )


def contexts(p, ref):
    nums = set(ref.get("numbers", []))
    author = (ref.get("authors") or [ref.get("raw", "").split(",")[0]])[0].split()
    surname = author[-1] if author else ""

    def excerpt(c, m):
        # 只用引用所在句，避免把相邻句的用途算到同一篇文献。
        text = c["text"]
        left = re.split(r"(?<!et al\.)(?<=[.!?])\s+|(?<=[。！？])", text[:m.start()])[-1]
        right = re.split(r"(?<!et al\.)(?<=[.!?])\s+|(?<=[。！？])", text[m.end():])[0]
        sentence = (left[-350:] + m[0] + right[:350]).strip()
        return dict(page=c["page"], section=c["section"], text=sentence,
                    intent=citation_intent(sentence))

    hits = []
    for c in p.get("chunks", []):
        for m in re.finditer(r"\[([0-9, –\-]+)\]", c["text"]):
            if any(
                int(x) <= n <= int(y or x)
                for x, y in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", m[1])
                for n in nums
            ):
                hits.append(excerpt(c, m))
        if surname and ref.get("year"):
            for m in re.finditer(
                r"\b" + re.escape(surname) + r"\b.{0,35}?" + str(ref["year"]),
                c["text"],
                re.I,
            ):
                hits.append(excerpt(c, m))
    return hits


def bibliography_start(text):
    heading = re.search(
        r"(?im)^\s*(?:\d+\.?\s*)?(?:references|bibliography|参\s*考\s*文\s*献)\s*[:：]?\s*$",
        text,
    )
    if heading:
        return heading.start(), heading.end()

    # 借鉴队友的顺序扫描。无标题时要求至少五个连续行首编号，排除正文短引文。
    run = []
    for match in re.finditer(r"(?m)^[ \t]*\[(\d+)\]", text):
        if int(match[1]) != len(run) + 1:
            run = []
        if int(match[1]) == len(run) + 1:
            run.append(match.start())
            if len(run) == 5 and all(
                len(row.strip()) >= 15 and re.search(r"(?:19|20)\d\d", row)
                for row in (text[a:b] for a, b in zip(run, run[1:]))
            ):
                return run[0], run[0]
    return len(text), len(text)


def join_chinese(text):
    return re.sub(r"(?<=[\u4e00-\u9fff，。；]) +(?=[\u4e00-\u9fff])", "", " ".join(text.split()))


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
            size, largest = max(spans, default=(0, ""))
            # 合并同一标题中拆开的字形及跨行部分。
            heading = " ".join(t for h, t in spans if h >= size * 0.97)
            if size and len(heading) <= 220 and len(largest) < len(heading) and len(largest) > 1:
                largest = heading
            pages = []
            for page in doc:
                text = page.get_text()
                # 书目跨页时，页首整幅插图的标签和图注不属于上一条文献。
                if pages and re.search(r"“[^”\n]+$", pages[-1].rstrip()) and re.search(r"(?m)^\[\d+\]", pages[-1]):
                    blocks = page.get_text("blocks")
                    for index, block in enumerate(blocks):
                        if re.match(r"^(?:Fig\.|Figure)\s+\d+", block[4]) and index >= 5:
                            text = "".join(b[4] for b in blocks[index + 1:])
                            break
                pages.append(text)
        text = "\n".join(pages)
        if not text.strip():
            raise ValueError("没有可提取的文字，请上传文字版 PDF")
        body_end, start = bibliography_start(text)
        bib = re.split(
            r"(?m)^[ \t]*(?i:appendix|附录|acknowledgements|end matter)\b"
            r"|(?:^[0-9]+\s*\n\s*\n(?:A\. )?[A-Z][a-z]+ [A-Z][a-z]+)",
            text[start:],
        )[0]
        bib = re.sub(r"(?m)^\d{1,3}\s*$|^Published as a conference paper at [^\n]+$", "", bib)
        # 部分中文期刊在书目后附英文题名、摘要和关键词。
        if re.search(r"(?im)^Abstract\s*[:：]", bib) and "关键词" in text:
            last = max((m.start() for m in re.finditer(r"(?m)^\[\d+\]", bib)), default=-1)
            if last >= 0:
                bib = bib[:last] + re.split(
                    r"(?m)^[A-Z][a-z]+ (?:[a-z]+ )*[A-Z][a-z]+ ", bib[last:]
                )[0]
        # 中文编号后可以直接接作者，裸数字编号要求空白，避免将年份当作编号。
        pieces = re.split(r"(?m)^[ \t]*(?:\[(\d+)\]\s*|([1-9]\d{0,2})\.\s+)", bib)
        refs = [
            reference(pieces[i + 2], int(pieces[i] or pieces[i + 1]))
            for i in range(1, len(pieces), 3)
            if pieces[i + 2].strip()
        ]
        if not refs and bib.strip():
            # 无编号书目常在条目末尾另起一行写年份，续行也可能以作者名开头。
            rows = re.split(r"\n+(?=[A-Z][\w-]+, [A-Z])", bib.strip())
            entries = []
            for row in rows:
                if entries and not re.search(r"(?:19|20)\d{2}[a-z]?\.", entries[-1]):
                    entries[-1] += "\n" + row
                else:
                    entries.append(row)
            if len(entries) == 1:
                entries = re.split(r"\n(?=[A-Z][\w-]+,? [^\n]{0,100}(?:19|20)\d\d)", bib)
            refs = [reference(r, None) for r in entries if r.strip()]
        chunks = []
        section = "正文"
        for i, page in enumerate(pages, 1):
            if body_end <= 0:
                break
            body = page[:body_end]
            body_end -= len(page) + 1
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
        title = meta.get("title") or largest or first
        abstract = " ".join(inline[1].split()) if inline else ""
        # 知网网络首发页的最大字号通常是刊名，论文题名和作者在下方字段中。
        if "网络首发" in pages[0]:
            cover = re.search(
                r"题\s*目\s*[:：](.*?)作\s*者\s*[:：](.*?)(?:DOI|收稿日期|网络首发日期|引用格式)",
                pages[0], re.S,
            )
            if cover:
                title = join_chinese(cover[1])
                authors = re.split(r"[,，、;；]\s*", join_chinese(cover[2]))
        for page in pages[:6]:
            cn = re.search(
                r"(?:\[\s*摘\s*要\s*\]|摘\s*要\s*[:：])(.+?)"
                r"(?=\[?关\s*键\s*词|中图分类号|文献标[志识]码|Abstract\s*[:：])",
                page, re.S,
            )
            if cn:
                abstract = join_chinese(cn[1])
                break
        return dict(
            abstract=abstract,
            title=title,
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


def citation_intent(sentence):
    """按 SciCite 的三类用途标注有明确措辞的句子。"""
    # PDF 表格经常与段落拼到一起，数值密集行不推断用途。
    if len(re.findall(r"\d+\.\d+", sentence)) >= 4:
        return None
    patterns = [
        ("结果对比", r"\b(?:outperform\w*|baseline[s]?|compared? (?:to|with)|better than|versus)\b|优于|相比|对比|基线"),
        ("方法采用", r"\b(?:we (?:also )?(?:use[d]?|adopted|adopt|follow|employed|employ|apply|build on)|we (?:are )?based on|using|following the)\b|采用|基于|沿用|使用了"),
        ("研究背景", r"\b(?:prior|previous|recent|related|earlier) (?:work|studies|research|methods)|\b(?:proposed|introduced|showed|demonstrated|have become|has been used|have been used|have since|forms the foundation)\b|已有研究|相关工作|曾提出|研究表明"),
    ]
    for name, pattern in patterns:
        if re.search(pattern, sentence, re.I):
            return name
