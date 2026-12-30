"""Bibliographic identity, PDF extraction and citation contexts."""

import re
import unicodedata
from collections import Counter
from difflib import SequenceMatcher

import pymupdf

DOI = r'10\.\d{4,9}/[^\s<>"\]]+'
ARX = r"(?:[a-z-]+(?:\.[a-z]+)?/\d{7}|\d{4}\.\d{4,5})(?:v\d+)?"


def norm(s):
    s = (s or "").replace("×", "x")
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


def author_key_parts(name):
    """返回 (姓氏规范化, 名首字母小写)。兼容 'R. Girshick'、'Ronneberger O'、'John Doe' 与中文姓名。"""
    forms = _author_forms(name)
    return forms[0] if forms else ("", "")


def _author_forms(name):
    """候选 (姓, 名首字母) 列表。兼容中文拼音书目的「姓 名」与外部源「名 姓」两种顺序。"""
    name = (name or "").strip()
    if not name:
        return [("", "")]
    if re.search(r"[\u4e00-\u9fff]", name):
        return [(surname_key(name), "")]
    words = [w for w in name.replace(".", " ").split() if w]
    if not words:
        return [("", "")]
    # 末尾全为单字母缩写时为「姓 名首字母」格式，如 Ronneberger O、Liu X J。
    if len(words) > 1 and all(len(w) == 1 and w.isalpha() for w in words[1:]):
        return [(surname_key(words[0]), words[1][0].casefold())]
    initial = words[0][0].casefold() if len(words) > 1 and words[0][0].isalpha() else ""
    forms = [(surname_key(words[-1]), initial)]
    # 首词为完整姓氏（如拼音 Ren Hui）时，补充倒置解释；交换后仍核对对应的名首字母。
    if len(words) == 2 and len(words[0]) > 1 and words[0][0].isalpha():
        forms.append((surname_key(words[0]), words[1][0].casefold()))
    return forms


def _ref_author(ref):
    authors = ref.get("authors")
    if authors and isinstance(authors[0], str) and authors[0].strip() and len(authors[0]) <= 80:
        return authors[0].strip()
    raw = ref.get("raw", "")
    lead = re.split(r"[,，]| and | & |\bet al\b", raw, maxsplit=1)[0]
    return re.split(r"(?<!\b[A-Z])\.\s+(?=[A-Z])", lead)[0]


def select_reference(ref, candidates):
    """书目候选必须同时核对题名、首作者、年份。歧义留给用户核对。"""
    title = norm(ref["title"])
    # 避免把标题前缀或文末出现的另一篇论文当作本条题名。
    first_part = norm(ref["title"].split(". ", 1)[0])
    ref_forms = [f for f in _author_forms(_ref_author(ref)) if f[0]]
    ranked = []
    for row in candidates:
        shared = [k for k in ("doi", "arxiv", "openalex", "s2") if ref.get(k) and row.get(k)]
        if any(ref[k] != row[k] for k in shared):
            continue
        name = norm(row.get("title") or "")
        authors = row.get("authors")
        if not name or not authors or not authors[0].strip() or not row.get("year") or not ref.get("year"):
            continue
        cand_forms = [f for f in _author_forms(authors[0]) if f[0]]
        if not any(
            rs == cs and (not ri or not ci or ri == ci)
            for rs, ri in ref_forms
            for cs, ci in cand_forms
        ):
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


DOCTYPE = r"\[\s*(?:J|M|C|D|R|P|N|S|A|Z|PP|J/OL|C/OL|M/OL|EB/OL|DB/OL|CP/OL)\s*\]"


def join_chinese(text):
    return re.sub(r"(?<=[\u4e00-\u9fff，。；、：])\s+(?=[\u4e00-\u9fff])", "", " ".join(text.split()))


def _looks_like_authors(prefix):
    p = prefix.strip()
    if not p or len(p) > 180 or "http" in p.lower():
        return False
    p = re.sub(r"(?:,?\s*(?:et al\.?|等))$", "", p, flags=re.I).strip()
    segs = [s.strip() for s in re.split(r"[,，、;；]|\s+and\s+|\s*&\s*", p) if s.strip()]
    if not segs or len(segs) > 12:
        return False
    for seg in segs:
        words = seg.split()
        if re.search(r"[\u4e00-\u9fff]", seg):
            if len(words) > 2 or not re.fullmatch(r"[\u4e00-\u9fff\s·]{2,30}", seg):
                return False
            continue
        if len(words) > 5 or not all(re.fullmatch(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*\.?", w) for w in words):
            return False
        if any(w.strip(".").lower() in ("of", "the", "for", "in", "on", "with") for w in words):
            return False
        if not any(len(w.strip(".")) >= 2 for w in words):
            return False
        last_word = words[-1].lower().strip(".")
        if len(last_word) >= 2 and last_word in ("the", "of", "for", "on", "in", "with", "an", "and", "to"):
            return False
    return True


def _parse_authors(auth_str):
    s = re.sub(r"(?:,?\s*(?:et al\.?|等))$", "", auth_str.strip(), flags=re.I)
    items = [x.strip() for x in re.split(r"[,，、;；]\s*|\s+and\s+|\s*&\s*", s) if x.strip()]
    return [x for x in items if len(x) <= 60][:15]


def _clean_title(t):
    t = re.sub(DOCTYPE, "", t).strip().strip("“”\"'‘’ \t")
    t = join_chinese(t) if re.search(r"[\u4e00-\u9fff]", t) else " ".join(t.split())
    return t.strip(" .,;:，。；：")


def reference(raw, n):
    raw = unicodedata.normalize("NFKC", raw)
    raw = " ".join(re.sub(r"(?<=\w)-\s*\n(?=[a-z])", "", raw).split())
    # 去掉卷期页码后的回引页码列表（如 2024. 2, 5, 12），避免干扰年份和题名。
    raw = re.sub(r"(\b(?:19|20)\d{2}\.)\s+\d+(?:,\s*\d+)+\s*$", r"\1", raw)
    ytext = re.sub(r"\[\s*(?:19|20)\d{2}\s*[-–]\s*\d{1,2}\s*[-–]\s*\d{1,2}\s*\]", " ", raw)
    ytext = re.sub(r"arxiv\s*:\s*" + ARX, " ", ytext, flags=re.I)
    ytext = re.sub(ARX, " ", ytext)
    years = re.findall(r"(?<![\d/:–-])((?:19|20)\d{2})(?![\d–-]|\.\d)", ytext)
    year = int(years[-1]) if years else None

    authors, title = [], ""
    quoted = re.search('[“"](.+?)[”"]', raw)
    if quoted and len(quoted[1]) >= 5:
        title = _clean_title(quoted[1])
        authors = _parse_authors(raw[: quoted.start()]) if _looks_like_authors(raw[: quoted.start()]) else []
    else:
        tag = re.search(DOCTYPE, raw)
        region = raw[: tag.start()] if tag else raw
        cut = None
        for m in re.finditer(r"\.", region):
            prefix = region[: m.start()]
            if _looks_like_authors(prefix):
                cut = m.end()
                authors = _parse_authors(prefix)
                break
        if tag:
            rest = region[cut:].strip() if cut is not None else region.strip()
            title = _clean_title(rest)
        else:
            rest = region[cut:].strip() if cut is not None else ""
            comma_rest = None
            if not rest or re.match(r"^[^,\s.]{2,},\s+", rest):
                # APS/数学信件格式：Authors, Title, Journal Vol, Page (Year)。
                # 取前 180 字符内最右的合法作者列表逗号边界，兼容逗号分隔的多作者。
                bounds = [
                    m for m in re.finditer(r",\s+", raw[:180])
                    if len(raw[: m.start()]) <= 170 and _looks_like_authors(raw[: m.start()])
                ]
                if bounds:
                    end = bounds[-1].end()
                    authors = _parse_authors(raw[: bounds[-1].start()])
                    comma_rest = raw[end:]
            if comma_rest:
                m_end = re.search(
                    r",\s+(?:[A-Z][A-Za-z. ]{1,45}?\s+\d+(?:\([^)]*\))?(?:,\s*[\d-]+)?\s*\(\d{4}\)|\(?\s*(?:19|20)\d{2}\b\s*\)?|arXiv\b|CoRR\b|https?://)",
                    comma_rest,
                )
                title = _clean_title(comma_rest[: m_end.start()] if m_end else comma_rest)
            else:
                m_end = re.search(r"\.\s+(?=In\b|arXiv\b|CoRR\b|(?:19|20)\d{2}\b)", rest)
                title = _clean_title(rest[: m_end.start()] if m_end else rest)
                if len(title) < 5:
                    title = _clean_title(raw[:160])
    return dict(
        title=title,
        raw=raw,
        year=year,
        authors=authors,
        numbers=[n] if n else [],
        sources=["bibliography"],
        **identifiers(raw),
    )


def _raw_surname(name):
    name = (name or "").strip()
    if re.search(r"[\u4e00-\u9fff]", name):
        return name
    words = [w for w in name.replace(".", " ").split() if w]
    if len(words) > 1 and all(len(w) == 1 and w.isalpha() for w in words[1:]):
        return words[0]
    return words[-1] if words else ""


def contexts(p, ref):
    nums = set(ref.get("numbers", []))
    surname = _raw_surname(_ref_author(ref))

    def excerpt(c, text, m):
        # 只用引用所在句，避免把相邻句的用途算到同一篇文献。
        left = re.split(r"(?<!et al\.)(?<=[.!?])\s+|(?<=[。！？])", text[:m.start()])[-1]
        right = re.split(r"(?<!et al\.)(?<=[.!?])\s+|(?<=[。！？])", text[m.end():])[0]
        sentence = (left[-350:] + m[0] + right[:350]).strip()
        return dict(page=c["page"], section=c["section"], text=sentence,
                    intent=citation_intent(sentence))

    hits = []
    for c in p.get("chunks", []):
        text = unicodedata.normalize("NFKC", c["text"])
        for m in re.finditer(r"\[([0-9, –\-]+)\]", text):
            if any(
                int(x) <= n <= int(y or x)
                for x, y in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", m[1])
                for n in nums
            ):
                hits.append(excerpt(c, text, m))
        if surname and ref.get("year") and surname_key(surname):
            # 西文姓氏按词边界匹配，中文姓名直接匹配；允许中间出现 et al./等/逗号。
            pattern = (
                re.escape(surname) + r"(?:等|\s+et\s+al\.?)?\W{0,8}?" + str(ref["year"])
                if re.search(r"[\u4e00-\u9fff]", surname)
                else r"\b" + re.escape(surname) + r"\b.{0,35}?" + str(ref["year"])
            )
            for m in re.finditer(pattern, text, re.I):
                hits.append(excerpt(c, text, m))
    return hits


def bibliography_start(text):
    heading = re.compile(
        r"(?im)^[ \t]*(?:\d+\.?\s*)?[【\[]?\s*(?:references|bibliography|参\s*考\s*文\s*献)\s*[】\]]?\s*[:：]?(?:\s*（续）)?[ \t]*$"
    )
    for m in heading.finditer(text):
        win = text[m.end() : m.end() + 5000]
        rows = [r.strip() for r in win.splitlines() if r.strip()][:20]
        if not rows:
            continue
        # 目录页里的 References 条目后紧跟页码或点引线，排除这类误命中。
        if "...." in " ".join(rows[:5]) or re.fullmatch(r"\d{1,4}", rows[0]):
            continue
        nums = [int(x) for x in re.findall(r"(?m)^[ \t]*\[(\d+)\]", win[:3000])]
        yrs = sum(1 for r in rows[:12] if re.search(r"(?:19|20)\d{2}", r))
        labels = re.findall(r"(?m)^[ \t]*\[([^\W\d_][\w+]{1,9}\d{2}[a-z]?)\]", win)
        if (nums and nums[0] == 1) or len(labels) >= 3 or (yrs >= 2 and len(rows) >= 3):
            return m.start(), m.end()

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


def _page_blocks(page):
    """按块返回 (主字号, 含换行文本, bbox)，剔除同坐标重复描边的假粗体 span。"""
    result = []
    for b in page.get_text("dict", flags=0)["blocks"]:
        if b.get("type", 0) != 0:
            continue
        lines, recent = [], []
        for line in b.get("lines", []):
            if line.get("dir", (1, 0))[0] < 0.5:
                continue
            spans = []
            for s in line["spans"]:
                if not s["text"].strip():
                    continue
                x0, y0 = s["bbox"][0], s["bbox"][1]
                if any(
                    abs(x0 - px) < 1.2 and abs(y0 - py) < 1.2 and s["text"] == pt
                    for pt, px, py in recent[-60:]
                ):
                    continue
                spans.append(s)
                recent.append((s["text"], x0, y0))
            if not spans:
                continue
            text, prev = "", None
            for s in spans:
                if prev is not None and s["bbox"][0] - prev["bbox"][2] > s["size"] * 0.25:
                    text += " "
                text += s["text"]
                prev = s
            lines.append((text, round(spans[0]["size"], 1)))
        if lines:
            size = Counter(sz for _, sz in lines).most_common(1)[0][0]
            result.append((size, "\n".join(t for t, _ in lines), b["bbox"]))
    return result


def _small_font_abstract(blocks):
    """无 Abstract/(Dated:) 标记的物理期刊摘要：定位正文前小一号的独立散文块。"""
    big = [(sz, t) for sz, t, _ in blocks if len(t) >= 150]
    if not big:
        return ""
    body_size = Counter(sz for sz, t in big for _ in range(len(t))).most_common(1)[0][0]
    for sz, t, _ in blocks:
        flat = " ".join(t.split())
        if not (body_size * 0.78 <= sz <= body_size * 0.94 and 150 <= len(flat) <= 4000):
            continue
        letters = sum(c.isalpha() for c in flat)
        inst = re.findall(
            r"\b(?:University|Department|Institute|School|Academy|College|Laboratory)\b", flat
        )
        if letters / max(1, len(flat)) > 0.6 and len(flat.split()) >= 25 and len(inst) < 2:
            return flat
    return ""


def _extract_abstract(pages, small_abs):
    for page in pages[:4]:
        cn = re.search(
            r"(?:【\s*摘\s*要\s*】|\[\s*摘\s*要\s*\]|摘\s*要)\s*[:：—-]?\s*(.+?)"
            r"(?=\s*(?:【\s*关\s*键\s*词\s*】|\[\s*关\s*键\s*词\s*\]|关\s*键\s*词\s*[:：]|"
            r"中图分类号|文献标[志识]码|【\s*引用格式|Abstract\s*[:：.])|$)",
            page,
            re.S,
        )
        if cn:
            val = join_chinese(cn[1])
            if len(val) >= 20:
                return val
    p0 = pages[0]
    en = re.search(
        r"(?is)\babstract\b\s*[:：.—-]?\s*(.+?)"
        r"(?=\n\s*(?:keywords?\b|key\s*words\b|pacs\b|【?\s*关\s*键\s*词)"
        r"|\n\s*(?:1|I)\s*\.\s*\n?\s*(?:introduction|INTRODUCTION)\b"
        r"|\n\s*1\s+(?:Introduction|INTRODUCTION)\b|\n\s*Introduction\s*(?:[.．–—:-]))",
        p0,
    )
    if en:
        val = " ".join(en[1].split())
        if len(val) >= 60:
            return val
    dt = re.search(
        r"\(Dated:[^)]*\)\s*(.+?)(?=\n\s*(?:I|1)\s*\.\s*\n?\s*(?:INTRODUCTION|Introduction)\b|\n\s*Introduction\s*(?:[.．–—:-]))",
        p0,
        re.S,
    )
    if dt:
        val = " ".join(dt[1].split())
        letters = sum(c.isalpha() for c in val)
        if 80 <= len(val) <= 4000 and letters / len(val) > 0.5:
            return val
    return small_abs


def _is_garbled(pages):
    sample = "".join(pages[:2])
    non_space = [c for c in sample if not c.isspace()]
    if len(non_space) < 200:
        return False
    cjk = sum(1 for c in non_space if "\u4e00" <= c <= "\u9fff")
    # 自定义字体错码常把汉字映射成 ! " # $ % & ' 区间符号，正常论文该区间占比不足 0.01。
    odd = sum(1 for c in non_space if c in "!\"#$%&'")
    return cjk == 0 and odd / len(non_space) > 0.05


class LocalFallback:
    @staticmethod
    def parse(data):
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or len(doc) > 300:
                raise ValueError("PDF 加密或超过 300 页")
            meta = doc.metadata
            p0_blocks = _page_blocks(doc[0])
            small_abs = _small_font_abstract(p0_blocks)
            spans = [
                (s["size"], s["text"].strip())
                for b in doc[0].get_text("dict", flags=0)["blocks"]
                for line in b.get("lines", [])
                if line.get("dir", (1, 0))[0] > 0.9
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
                text = "\n".join(t for _, t, _ in _page_blocks(page) if t)
                # 书目跨页时，页首整幅插图的标签和图注不属于上一条文献。
                if pages and re.search(r"“[^”\n]+$", pages[-1].rstrip()) and re.search(r"(?m)^\[\d+\]", pages[-1]):
                    blocks = page.get_text("blocks")
                    for index, block in enumerate(blocks):
                        if re.match(r"^(?:Fig\.|Figure)\s+\d+", block[4]) and index >= 5:
                            text = "".join(b[4] for b in blocks[index + 1:])
                            break
                pages.append(unicodedata.normalize("NFKC", text))
        text = "\n".join(pages)
        if not text.strip():
            raise ValueError("没有可提取的文字，请上传文字版 PDF")
        if _is_garbled(pages):
            raise ValueError("PDF 文字层编码异常（疑似自定义字体编码），请换用文字版 PDF")
        abstract = _extract_abstract(pages, small_abs)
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
            for i in range(1, len(pieces) - 2, 3)
            if pieces[i + 2].strip()
        ]
        if len(refs) < 3:
            # 数学期刊常见的字母年份标签编号，如 [Adi26]、[AKO+26]，按无编号条目处理。
            lp = re.split(r"(?m)^[ \t]*\[([^\W\d_][\w+]{1,9}\d{2}[a-z]?)\]\s*", bib)
            if len(lp) >= 9:
                refs = [
                    reference(re.sub(r"\.\s+\d+(?:,\s*\d+)*\s*$", ".", lp[i + 1]), None)
                    for i in range(1, len(lp) - 1, 2)
                    if lp[i + 1].strip()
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
        kw = re.search(
            r"(?im)^\s*[【\[]?\s*(?:keywords|关\s*键\s*词)\s*[】\]]?\s*[:：—-]?\s*(.+)$",
            text[:8000],
        )
        authors = [
            x.strip() for x in re.split("[;,，]", meta.get("author") or "") if x.strip()
        ]
        if not authors:
            authors = re.findall(
                r"^([\w.-]+(?: [\w.-]+){1,3})[∗*†‡]+\s*$", pages[0], re.M
            )
        title = meta.get("title") or largest or first
        # 知网网络首发页的最大字号通常是刊名，论文题名和作者在下方字段中。
        if "网络首发" in pages[0]:
            cover = re.search(
                r"题\s*目\s*[:：]\s*(.*?)\s*作\s*者\s*[:：]\s*(.*?)(?:DOI|收稿日期|网络首发日期|引用格式)",
                pages[0], re.S,
            )
            if cover:
                title = join_chinese(cover[1])
                authors = [a for a in re.split(r"[,，、;；]\s*", join_chinese(cover[2])) if a]
        keywords = [x.strip() for x in re.split(r"[,;，；、]", kw[1]) if x.strip()][:12] if kw else []
        return dict(
            abstract=abstract,
            title=title,
            authors=authors,
            keywords=keywords,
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
