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
        # 允许 “Bell, S.” 形式里独立的单字母缩写段，只要整个作者前缀中存在至少一个 2 字母以上姓氏。
        if not any(len(w.strip(".")) >= 2 for w in words) and not all(len(w.strip(".")) == 1 for w in words):
            return False
        last_word = words[-1].lower().strip(".")
        if len(last_word) >= 2 and last_word in ("the", "of", "for", "on", "in", "with", "an", "and", "to"):
            return False
    return bool(re.search(r"[^\W\d_]{2,}|[\u4e00-\u9fff]", p))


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
        apa_m = re.search(
            r"\s*\(\s*(?:(?:19|20)\d{2}[a-z]?|印刷中|in\s+press|forthcoming|n\.d\.)\s*\)\.?\s+",
            region[:240],
            re.I,
        )
        if not tag and apa_m:
            apa_prefix = region[: apa_m.start()].rstrip(". ")
            if 2 <= len(apa_prefix) <= 220 and not re.search(r"http|doi:", apa_prefix, re.I):
                authors = _parse_authors(apa_prefix)
                body = region[apa_m.end():].strip()
                m_end = re.search(r"(?<!\b[A-Z])(?<!\bet al)(?:[.?!]\s+|。)", body)
                title = _clean_title(body[: m_end.start()] if m_end else body)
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
        cut = None
        for m in re.finditer(r"\.", region[:260]):
            # 跳过紧跟逗号的姓名缩写句点（如 Bell, S., Upchurch, P.,）
            if region[m.end() : m.end() + 1] == ",":
                continue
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
            # APA 格式：Author(s). (2014). Title. Journal, Vol, Pages.
            apa_year = re.match(
                r"^\(\s*(?:(?:19|20)\d{2}[a-z]?|印刷中|in\s+press|forthcoming|n\.d\.)\s*\)\.?\s*",
                rest,
                re.I,
            )
            if apa_year:
                body = rest[apa_year.end():].strip()
                m_end = re.search(r"(?<!\b[A-Z])(?<!\bet al)(?:[.?!]\s+|。)", body)
                title = _clean_title(body[: m_end.start()] if m_end else body)
            else:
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
        nums = [int(x) for x in re.findall(r"(?m)^[ \t]*\[(\d+)\]", win[:3500])]
        yrs = len(re.findall(r"(?:19|20)\d{2}", win[:3500]))
        labels = re.findall(r"(?m)^[ \t]*\[([^\W\d_][^\]\n]{1,36}\d{2,4}[a-z]?)\]", win[:3500])
        if (nums and nums[0] == 1) or len(labels) >= 2 or (yrs >= 2 and len(rows) >= 3):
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


def _page_blocks(page, skip_margin=False):
    """按块返回 (主字号, 含换行文本, bbox)，剔除假粗体重复 span；双栏按左栏→右栏阅读顺序排序。"""
    result = []
    pw, ph = page.rect.width, page.rect.height
    for b in page.get_text("dict", flags=0)["blocks"]:
        if b.get("type", 0) != 0:
            continue
        bx0, by0, bx1, by1 = b["bbox"]
        # 可选跳过页眉/页脚窄边距块（如“心理科学进展第 22 卷”），防止混入跨页参考文献。
        if skip_margin and (by1 < ph * 0.065 or by0 > ph * 0.945):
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
    # 参考 PyMuPDF-Utilities multi_column 思路：当页面呈现明显双栏结构时按左栏→右栏排序。
    if len(result) >= 4 and pw > 0:
        mid = pw * 0.5
        left = [x for x in result if x[2][2] <= mid + 14]
        right = [x for x in result if x[2][0] >= mid - 14 and x not in left]
        if len(left) >= 2 and len(right) >= 2:
            full_w = [x for x in result if x not in left and x not in right]
            top_full = sorted([x for x in full_w if x[2][1] < min(x[2][1] for x in left + right)], key=lambda x: x[2][1])
            bot_full = sorted([x for x in full_w if x not in top_full], key=lambda x: x[2][1])
            left.sort(key=lambda x: x[2][1])
            right.sort(key=lambda x: x[2][1])
            return top_full + left + right + bot_full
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
            r"(?=\s*(?:【\s*关\s*键\s*词\s*】|\[\s*关\s*键\s*词\s*\]|关\s*键\s*词(?:\s*[:：]|\s+|(?=[\u4e00-\u9fff]))|"
            r"(?:中图)?分类号|文献标[志识]码|收稿日期|【\s*引用格式|Abstract\s*[:：.])|$)",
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


def _split_unnumbered_bib(bib: str) -> list[str]:
    """拆分无编号参考文献（兼容中英文 APA (年份) 格式与常规作者-年份格式）。"""
    # 清理跨页页眉、卷期号与孤立页码行（包括被拼入行内的中文期刊卷期页眉）。
    cleaned_lines = []
    for raw_line in bib.splitlines():
        line = re.sub(r"\s*[\u4e00-\u9fff]{2,12}\s*第\s*\d+\s*卷\s*", " ", raw_line).strip()
        if not line:
            continue
        if re.fullmatch(r"\d{1,4}", line):
            continue
        if re.fullmatch(r"[\u4e00-\u9fff]{2,14}\s*第?\s*\d+\s*卷", line):
            continue
        if re.fullmatch(r"第\s*\d+\s*期[^\n]{0,40}", line):
            continue
        cleaned_lines.append(line)
    cleaned = "\n".join(cleaned_lines)
    if not cleaned:
        return []

    # 检测 APA 风格书目（含多处括号年份，如 (2014). / (1986). / (印刷中).）。
    apa_hits = re.findall(r"\(\s*(?:(?:19|20)\d{2}[a-z]?|印刷中|in\s+press)\s*\)", cleaned, re.I)
    if len(apa_hits) >= 3:
        cn_start = re.compile(r"^[\u4e00-\u9fff]{2,4}(?:[,，、\s]+[\u4e00-\u9fff]{2,4})*\.\s*\((?:(?:19|20)\d{2}[a-z]?|印刷中)\)")
        en_start = re.compile(r"^[A-Z][A-Za-z'’\-]{1,24},\s*(?:[A-Z]\.|[A-Z][a-z]+)?$")
        en_inline = re.compile(r"^[A-Z][A-Za-z'’\-]{1,24},\s+[A-Z]\.")
        has_year_re = re.compile(r"\(\s*(?:(?:19|20)\d{2}[a-z]?|印刷中|in\s+press)\s*\)", re.I)
        entries = []
        for idx, line in enumerate(cleaned_lines):
            # 预看后几行拼接，兼容英文 APA 按单词断行（如 Baron,\nR.\nM.,\n&\nKenny,\nD.\nA.\n(1986).）。
            lookahead = " ".join(cleaned_lines[idx : idx + 12])
            is_cn = bool(cn_start.match(line)) or (
                bool(re.match(r"^[\u4e00-\u9fff]{2,4}[,，、\s]", line))
                and bool(cn_start.match(join_chinese(" ".join(cleaned_lines[idx : idx + 3]))))
            )
            is_en = (bool(en_start.match(line)) or bool(en_inline.match(line))) and bool(
                re.match(r"^[A-Z][A-Za-z'’\-]{1,24},\s+[A-Z]\..{0,180}?\(\s*(?:19|20)\d{2}[a-z]?\s*\)", lookahead)
            )
            if not entries:
                entries.append(line)
            elif is_cn or (is_en and has_year_re.search(entries[-1])):
                entries.append(line)
            else:
                sep = "" if re.search(r"[\u4e00-\u9fff]$", entries[-1]) and re.match(r"^[\u4e00-\u9fff]", line) else " "
                entries[-1] = entries[-1] + sep + line
        if len(entries) >= 3:
            return entries

    # 常规无编号书目：常在条目末尾另起一行写年份，续行也可能以作者名开头。
    rows = re.split(r"\n+(?=[A-Z][\w-]+, [A-Z])", cleaned)
    entries = []
    for row in rows:
        if entries and not re.search(r"(?:19|20)\d{2}[a-z]?\)?\.", entries[-1]):
            entries[-1] += "\n" + row
        else:
            entries.append(row)
    if len(entries) == 1:
        entries = re.split(r"\n(?=[A-Z][\w-]+,? [^\n]{0,100}(?:19|20)\d\d)", cleaned)
    return [r for r in entries if r.strip()]


def extract_pdf_outline(source) -> list[dict]:
    """提取 PDF 目录：优先读取内嵌书签，无书签时从正文自动识别章节标题与页码。"""
    kwargs = {"stream": source, "filetype": "pdf"} if isinstance(source, (bytes, bytearray)) else {"filename": str(source)}
    with pymupdf.open(**kwargs) as doc:
        toc = doc.get_toc()
        if toc:
            return [
                dict(level=max(1, int(lv)), title=" ".join(str(t).split()), page=max(1, int(p)))
                for lv, t, p in toc
                if str(t).strip() and p >= 1
            ]
        # 无内嵌书签：统计全文正文字号并识别编号章节与常见结构标题。
        size_weights = Counter()
        page_lines = []
        for pno, page in enumerate(doc, 1):
            blocks = _page_blocks(page)
            lines = []
            for sz, text, _ in blocks:
                for ln in text.splitlines():
                    s = " ".join(ln.split()).strip()
                    if not s:
                        continue
                    size_weights[sz] += len(s)
                    lines.append((sz, s))
            page_lines.append((pno, lines))
        body_size = size_weights.most_common(1)[0][0] if size_weights else 10.0

        items = []
        seen = set()
        num_l1 = re.compile(r"^(?:[1-9]|1[0-5])(?:\.|、|\s+)\s*[\u4e00-\u9fffA-Za-z]")
        num_l2 = re.compile(r"^(?:[1-9]|1[0-5])\.[1-9](?:\.[1-9])?\s+[\u4e00-\u9fffA-Za-z]")
        cn_l1 = re.compile(r"^[一二三四五六七八九十]+[、.．]\s*[\u4e00-\u9fff]")
        cn_l2 = re.compile(r"^（[一二三四五六七八九十]+）\s*[\u4e00-\u9fff]")
        std_sec = re.compile(
            r"^(?:abstract|introduction|background|related work|method(?:ology|s)?|experiments?|results?|discussion|conclusions?|acknowledg(?:e)?ments?|references|appendix|"
            r"摘\s*要|引\s*言|前\s*言|结\s*论|讨\s*论|参考文献|附\s*录)$",
            re.I,
        )
        for pno, lines in page_lines:
            for sz, s in lines:
                if len(s) < 2 or len(s) > 60:
                    continue
                if s.endswith(("。", "，", ",", ";", "；")):
                    continue
                if re.search(r"(?:19|20)\d{2}\s*,|\bVol\.|\bNo\.|DOI\s*:", s, re.I):
                    continue
                level_val = None
                if std_sec.match(s):
                    level_val = 1
                elif num_l2.match(s):
                    level_val = 2
                elif num_l1.match(s) and (sz >= body_size or len(s) <= 32):
                    if not re.search(r"(?:大学|学院|研究所|中心|医院|年|月|日|%|个|种|项|条)", s[:16]):
                        level_val = 1
                elif cn_l1.match(s):
                    level_val = 1
                elif cn_l2.match(s):
                    level_val = 2
                if level_val is None:
                    continue
                clean_t = join_chinese(s) if re.search(r"[\u4e00-\u9fff]", s) else s
                key_t = (pno, clean_t)
                if key_t not in seen:
                    seen.add(key_t)
                    items.append(dict(level=level_val, title=clean_t, page=pno))
        return items[:80]


def _is_garbled(pages):
    sample = "".join(pages[:2])
    non_space = [c for c in sample if not c.isspace()]
    if len(non_space) < 200:
        return False
    cjk = sum(1 for c in non_space if "\u4e00" <= c <= "\u9fff")
    # 自定义字体错码常把汉字映射成 ! " # $ % & ' 区间符号，正常论文该区间占比不足 0.01。
    odd = sum(1 for c in non_space if c in "!\"#$%&'")
    return cjk == 0 and odd / len(non_space) > 0.05


_BAD_TITLE_RE = re.compile(
    r"(?i)(?:^(?:microsoft\s+(?:word|powerpoint|excel)|wps\s*office|untitled|slide\s*\d+|未知|无标题)"
    r"|\.(?:docx?|pdf|tex|dvi|wps|pptx?|rtf|md|txt)$)"
)
_BAD_AUTHOR_RE = re.compile(
    r"(?i)^(?:administrator|admin|user|owner|author|guest|unknown|pc|mac|apple|lenovo|asus|dell|hp|acer|microsoft.*|windows.*|wps.*)$"
)
_NON_NAME_WORD_RE = re.compile(
    r"(?:摘要|关键词|分类号|收稿|基金|编辑|特邀|作者|通讯|大学|学院|中心|研究|学校|医院|实验|科学|进展|心理|学报|期刊|杂志|编者按)"
)


def bad_meta_title(title):
    t = (title or "").strip()
    return not t or bool(_BAD_TITLE_RE.search(t))


def bad_meta_author(author):
    a = (author or "").strip()
    return not a or bool(_BAD_AUTHOR_RE.match(a))


def _extract_page_title_and_authors(p0_blocks, pages):
    """从首页正文版式提取真实大字号标题和作者，避免被 Word 打印元数据覆盖。"""
    if not p0_blocks:
        return "", []
    # 按字符数加权估计首页正文字号。
    size_weights = Counter()
    for sz, t, _ in p0_blocks:
        flat = "".join(t.split())
        if len(flat) >= 20:
            size_weights[sz] += len(flat)
    body_size = size_weights.most_common(1)[0][0] if size_weights else 10.0

    # 只在摘要/关键词出现之前查找标题块。
    header_blocks = []
    for item in p0_blocks:
        _, t, _ = item
        compact = "".join(t.split())
        if re.match(r"(?i)^(?:摘\s*要|【摘\s*要】|abstract\b|关键词|keywords?\b)", compact):
            break
        header_blocks.append(item)
    if not header_blocks:
        header_blocks = p0_blocks[:8]

    # 找明显大于正文的主标题块。
    min_title_sz = max(body_size + 2.0, 13.0)
    candidates = [
        (idx, sz, t) for idx, (sz, t, _) in enumerate(header_blocks)
        if sz >= min_title_sz and len(re.sub(r"[\s*∗†‡]+", "", t)) >= 2
    ]
    page_title, title_end_idx = "", -1
    if candidates:
        max_sz = max(sz for _, sz, _ in candidates)
        first_idx = next(idx for idx, sz, _ in candidates if sz >= max_sz * 0.94)
        parts = []
        last_idx = first_idx
        for idx in range(first_idx, len(header_blocks)):
            sz, t, _ = header_blocks[idx]
            if sz >= max_sz * 0.94:
                cleaned = re.sub(r"[\s*∗†‡]+$", "", t).strip()
                cleaned = re.sub(r"^[\s*∗†‡]+", "", cleaned).strip()
                if cleaned:
                    parts.append(cleaned)
                    last_idx = idx
            elif idx > first_idx:
                break
        if parts:
            raw_title = " ".join(parts)
            page_title = join_chinese(raw_title) if re.search(r"[\u4e00-\u9fff]", raw_title) else " ".join(raw_title.split())
            page_title = page_title.strip(" *∗†‡")
            title_end_idx = last_idx

    # 从标题下方提取作者。
    page_authors = []
    start_idx = title_end_idx + 1 if title_end_idx >= 0 else 0
    for _, t, _ in header_blocks[start_idx:]:
        compact = "".join(t.split())
        if not compact:
            continue
        if re.match(r"^\s*[（(]?\s*\d*\s*[^)）]*(?:大学|学院|研究所|中心|医院|实验室|学校|局)", compact):
            if page_authors:
                break
            continue
        if re.search(r"[\u4e00-\u9fff]", t):
            # 替换上标数字、标点与脚注符号后切分中文姓名。
            stripped = re.sub(r"[0-9,，;；、*∗†‡#△▲()（）/·\s]+", " ", t)
            tokens = [w.strip() for w in stripped.split() if w.strip()]
            names = [
                w for w in tokens
                if re.fullmatch(r"[\u4e00-\u9fff]{2,4}", w) and not _NON_NAME_WORD_RE.search(w)
            ]
            if names and len(names) == len(tokens):
                page_authors.extend(names)
                break
    if not page_authors:
        en_authors = re.findall(
            r"^([^\W\d_][\w.-]+(?: [^\W\d_][\w.-]*){1,3})\s*[∗*†‡]+\s*$", pages[0], re.M
        )
        if en_authors:
            page_authors = [a.strip() for a in en_authors]
    if not page_authors:
        corr = re.search(r"通讯作者\s*[:：]\s*([\u4e00-\u9fff]{2,4})", pages[0])
        if corr and not _NON_NAME_WORD_RE.search(corr[1]):
            page_authors = [corr[1]]
    return page_title, list(dict.fromkeys(page_authors))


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
            for p_idx, page in enumerate(doc):
                # 第 1 页保留页眉以便提取期刊年份与 DOI，后续页过滤页眉页脚避免混入参考文献。
                text = "\n".join(t for _, t, _ in _page_blocks(page, skip_margin=(p_idx > 0)) if t)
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
        # 先识别 ACL/Natbib 风格作者-年份方括号标签，如 [Socher et al.2013a]、[Bahdanau et al.2015]。
        acl_labels = re.split(r"(?m)^[ \t]*\[([^\W\d_][^\]\n]{1,36}\d{2,4}[a-z]?)\]\s*", bib)
        if len(acl_labels) >= 7:
            refs = [
                reference(re.sub(r"\.\s+\d+(?:,\s*\d+)*\s*$", ".", acl_labels[i + 1]), None)
                for i in range(1, len(acl_labels) - 1, 2)
                if acl_labels[i + 1].strip()
            ]
        else:
            # 中文编号后可以直接接作者，裸数字编号要求空白且从较小编号开始，避免把页码 809. 当编号。
            pieces = re.split(r"(?m)^[ \t]*(?:\[(\d+)\]\s*|([1-9]\d{0,2})\.\s+)", bib)
            raw_refs = [
                (int(pieces[i] or pieces[i + 1]), pieces[i + 2].strip())
                for i in range(1, len(pieces) - 2, 3)
                if pieces[i + 2].strip()
            ]
            if raw_refs and (len(raw_refs) >= 2 or raw_refs[0][0] <= 5):
                refs = [reference(txt, num) for num, txt in raw_refs]
            else:
                refs = []
        if len(refs) < 3 and len(acl_labels) < 7:
            # 数学期刊常见的字母年份标签编号，如 [Adi26]、[AKO+26]，按无编号条目处理。
            lp = re.split(r"(?m)^[ \t]*\[([^\W\d_][\w+]{1,9}\d{2}[a-z]?)\]\s*", bib)
            if len(lp) >= 9:
                refs = [
                    reference(re.sub(r"\.\s+\d+(?:,\s*\d+)*\s*$", ".", lp[i + 1]), None)
                    for i in range(1, len(lp) - 1, 2)
                    if lp[i + 1].strip()
                ]
        if not refs and bib.strip():
            refs = [reference(r, None) for r in _split_unnumbered_bib(bib) if r.strip()]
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
        page_title, page_authors = _extract_page_title_and_authors(p0_blocks, pages)
        meta_title = (meta.get("title") or "").strip()
        meta_authors = [
            x.strip() for x in re.split("[;,，]", meta.get("author") or "")
            if x.strip() and not bad_meta_author(x)
        ]
        title = page_title or (meta_title if not bad_meta_title(meta_title) else "") or largest or first
        authors = page_authors or meta_authors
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
        ids = identifiers(
            next(
                (x for x in pages[0].splitlines() if re.match(r"(?i)^arxiv:", x)),
                "",
            )
        )
        if not ids.get("doi"):
            if m_doi := re.search(r"(?i)\bdoi\s*[:：]\s*(" + DOI + r")", pages[0][:2500]):
                ids.update(identifiers(m_doi[1]))
        # 从首页提取发表年份与日期（如 "2014, Vol. 22, No. 5"、"2014年5月"、"arXiv:1706.03762"）。
        year_val, date_val = None, None
        head_txt = pages[0][:1500]
        if m_pub := re.search(r"\b((?:19|20)\d{2})\s*[,，]\s*(?:Vol\.|第\s*\d+\s*卷)", head_txt, re.I):
            year_val = int(m_pub[1])
            date_val = m_pub[1]
        elif m_cn_date := re.search(r"((?:19|20)\d{2})\s*年(?:\s*(\d{1,2})\s*月)?", head_txt):
            year_val = int(m_cn_date[1])
            date_val = f"{m_cn_date[1]}-{int(m_cn_date[2]):02d}" if m_cn_date[2] else m_cn_date[1]
        elif m_iso := re.search(r"(?:发表日期|出版日期|Published|Date)\s*[:：]?\s*((?:19|20)\d{2}(?:-\d{2}(?:-\d{2})?)?)", head_txt, re.I):
            year_val = int(m_iso[1][:4])
            date_val = m_iso[1]
        elif m_recv := re.search(r"收稿日期\s*[:：]\s*((?:19|20)\d{2})", pages[0]):
            year_val = int(m_recv[1])
            date_val = m_recv[1]
        elif ids.get("arxiv") and re.match(r"^\d{4}\.", ids["arxiv"]):
            yy = int(ids["arxiv"][:2])
            year_val = (2000 + yy) if yy < 90 else (1900 + yy)
            date_val = f"{year_val}-{ids['arxiv'][2:4]}"
        return dict(
            abstract=abstract,
            title=title,
            authors=authors,
            keywords=keywords,
            chunks=chunks,
            refs=refs,
            bibliography=bib,
            sources=["upload"],
            **(dict(year=year_val) if year_val else {}),
            **(dict(date=date_val) if date_val else {}),
            **ids,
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
