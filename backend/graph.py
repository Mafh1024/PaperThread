"""Produce the same payload as scripts/export.py, scoped to one analysis."""

import os
from itertools import combinations

import networkx as nx
from neo4j import GraphDatabase

from .papers import level, norm
from .store import key


def identity(p):
    return (
        p.get("openalex")
        or "P"
        + key(
            p.get("doi")
            or p.get("arxiv")
            or p.get("s2")
            or [norm(p["title"]), p.get("year"), p.get("authors", [])[:1], p.get("raw")]
        )[:24]
    )


def evidence(p):
    status = level(p)
    return dict(
        source_tier=status,
        evidence_level={
            "full_text_ready": "全文可核对",
            "abstract_only": "仅摘要推断",
            "metadata_only": "仅书目，低置信度，未核验全文",
        }[status],
    )


def snapshot(root, refs):
    names, papers = {}, {}
    aliases = {}
    for p in [root, *refs]:
        id = identity(p)
        if p.get("openalex"):
            aliases[p["openalex"]] = id
        row = papers[id] = dict(
            title=p["title"],
            year=p.get("year"),
            refs=[],
            urls=p.get("urls", []),
            **evidence(p),
        )
        for layer in ("author", "keyword"):
            row[layer] = []
            for name in p.get(layer + "s", []):
                if not name or not norm(name):
                    continue
                k = layer + ":" + norm(name)
                names.setdefault(k, name.strip())
                if k not in row[layer]:
                    row[layer].append(k)
    for p in [root, *refs]:
        id = identity(p)
        targets = (
            [identity(r) for r in refs]
            if p is root
            else [aliases[x] for x in p.get("edges", []) if x in aliases]
        )
        papers[id]["refs"] = list(dict.fromkeys(x for x in targets if x != id))
    return dict(center=identity(root), papers=papers, names=names)


def network(data):
    g = nx.MultiDiGraph()
    for id, p in data["papers"].items():
        attrs = {k: p[k] for k in ("source_tier", "evidence_level")}
        g.add_node(id, layer="paper", name=p["title"], **attrs)
        for t in p["refs"]:
            g.add_edge(id, t, key="引用", **attrs)
        for layer, rel, pair in [
            ("author", "撰写", "合作"),
            ("keyword", "主题", "共现"),
        ]:
            for x in p[layer]:
                g.add_node(x, layer=layer, name=data["names"][x])
                a, b = (x, id) if layer == "author" else (id, x)
                g.add_edge(a, b, key=rel, **attrs)
            for a, b in combinations(sorted(p[layer]), 2):
                weight = g.get_edge_data(a, b, pair, default={}).get("weight", 0) + 1
                g.add_edge(a, b, key=pair, weight=weight, **attrs)
    return g


def persist(job, data):
    g = network(data)

    def write(tx):
        tx.run(
            "UNWIND $rows AS r MERGE (n:PTNode {job:$job,id:r.id}) SET n += r.attrs",
            job=job,
            rows=[dict(id=i, attrs=a) for i, a in g.nodes(data=True)],
        ).consume()
        for rel in ("引用", "撰写", "合作", "主题", "共现"):
            rows = [
                dict(a=a, b=b, attrs=d)
                for a, b, k, d in g.edges(keys=True, data=True)
                if k == rel
            ]
            tx.run(
                "UNWIND $rows AS r MATCH (a:PTNode {job:$job,id:r.a}), (b:PTNode {job:$job,id:r.b}) "
                f"MERGE (a)-[e:`{rel}`]->(b) SET e += r.attrs",
                job=job,
                rows=rows,
            ).consume()

    with GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=(os.getenv("NEO4J_USER", "neo4j"), os.environ["NEO4J_PASSWORD"]),
        connection_timeout=4,
        max_transaction_retry_time=3,
    ) as driver:
        with driver.session() as session:
            session.execute_write(write)
