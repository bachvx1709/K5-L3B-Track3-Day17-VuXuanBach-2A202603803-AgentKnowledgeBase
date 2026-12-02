"""Part 6 — GraphRAG: answer by walking the knowledge graph, not by ranking chunks.

    seeds     entities/symbols named in the question  +  pages BM25 likes best
    expand    breadth-first walk up to `hops`, skipping structural edges and hub nodes
    textualize  typed facts  "head -[REL]-> tail  (source; evidence)"  + best chunk per reached page

Global/community summaries (Edge et al., 2024) are a stretch goal; this is the *local* variant.

    python -m kb.graph_rag "Can I use the 3D view together with map mode?"
    python -m kb.graph_rag --related "map mode"
"""
from __future__ import annotations

import argparse
import json
import re
from collections import deque
from functools import lru_cache

import networkx as nx

from . import config, llm
from .crawl import load_pages
from .flat_rag import generate
from .graph_build import canon, load
from .retriever import get_retriever, tokenize

SKIP_RELATIONS = {"IN_SECTION", "NEXT", "MEMBER_OF"}   # structural: they connect everything to everything
HUB_DEGREE = 40                                        # do not expand *through* nodes busier than this
MAX_FACTS = 40
MAX_PAGES = 6


@lru_cache(maxsize=1)
def graph():
    return load()


def _label(g, n: str) -> str:
    return g.nodes[n].get("label", n)


# --------------------------------------------------------------------------- seeds
def seeds(question: str, g=None, k_pages: int = 3) -> list[str]:
    """Return seed node ids for the question, most specific first, no duplicates:
      1. every Symbol / Entity node whose canonical label occurs in the question
         (match whole words; for single-word labels require length >= 4 to avoid noise),
      2. the pages of the top-`k_pages` BM25 chunks for the question ("page:<slug>").
    """
    g = g or graph()
    q_canon = canon(question)
    candidates = []
    for n, d in g.nodes(data=True):
        if d.get("type") in ("Page", "Section", "Object"):
            continue
        lbl = canon(d.get("label", ""))
        if not lbl:
            continue
        if " " not in lbl and "." not in lbl and len(lbl) < 4:
            continue
        candidates.append((len(lbl), n, lbl))
    candidates.sort(key=lambda x: (-x[0], x[1]))

    out: list[str] = []
    seen: set[str] = set()
    spans: list[tuple[int, int]] = []
    for _, n, lbl in candidates:
        for m in re.finditer(rf"(?<![a-z0-9.]){re.escape(lbl)}(?![a-z0-9.])", q_canon):
            if any(a <= m.start() and m.end() <= b for a, b in spans):
                continue
            spans.append((m.start(), m.end()))
            if n not in seen:
                seen.add(n)
                out.append(n)
            break

    for c in get_retriever().search(question, k_pages):
        p_node = f"page:{c['slug']}"
        if p_node in g and p_node not in seen:
            seen.add(p_node)
            out.append(p_node)
    return out


# --------------------------------------------------------------------------- expand
def expand(g, start: list[str], hops: int = 2) -> tuple[set[str], list[tuple]]:
    """Breadth-first walk from the seeds over edges in BOTH directions (g.out_edges and
    g.in_edges), up to `hops` steps. Ignore edges whose relation is in SKIP_RELATIONS.
    A node with total degree > HUB_DEGREE may be reached but is not expanded further
    (seeds are always expanded). Returns (visited nodes, list of traversed edges as
    (u, v, data) tuples, each edge once)."""
    seed_list = [s for s in start if s in g]
    seed_set = set(seed_list)
    visited = set(seed_list)
    edges: list[tuple] = []
    seen_edges: set[tuple] = set()
    queue = deque((s, 0) for s in seed_list)

    while queue:
        node, depth = queue.popleft()
        if depth >= hops:
            continue
        if node not in seed_set and g.degree(node) > HUB_DEGREE:
            continue
        adj = list(g.out_edges(node, keys=True, data=True)) + list(g.in_edges(node, keys=True, data=True))
        for u, v, key, d in adj:
            if d.get("relation") in SKIP_RELATIONS:
                continue
            ekey = (u, v, key)
            if ekey not in seen_edges:
                seen_edges.add(ekey)
                edges.append((u, v, d))
            nbr = v if u == node else u
            if nbr not in visited:
                visited.add(nbr)
                if nbr in seed_set or g.degree(nbr) <= HUB_DEGREE:
                    queue.append((nbr, depth + 1))

    return visited, edges


# --------------------------------------------------------------------------- textualize
def _edge_score(d: dict, question_tokens: set[str], g, u, v) -> float:
    """Prefer semantic (llm) edges and edges whose endpoints share words with the question."""
    words = set(tokenize(_label(g, u) + " " + _label(g, v)))
    return {"llm": 3.0, "derived": 1.0}.get(d.get("layer"), 0.5) + len(words & question_tokens)


def textualize(g, question: str, nodes: set[str], edges: list[tuple]) -> tuple[str, list[str]]:
    """Turn the subgraph into LLM context. Returns (context text, page slugs used).

    * Facts: keep llm-layer and RELATED/LINKS_TO/MENTIONS edges, rank them with _edge_score,
      keep the top MAX_FACTS, one line each:
          Chart.layout -[REQUIRES]-> chart.load   [graph-nexus-api-chart-layout] "evidence..."
      (llm edges carry an evidence quote; other edges just the source slug).
    * Passages: for the reached pages (page:<slug> nodes), rank them by how many kept facts
      cite them, keep MAX_PAGES, and add the best BM25 chunk *from that page* for the question.
      Format passages as "[slug] text" so generate() can cite them.
    """
    q_tokens = set(tokenize(question))
    keep_rels = {"RELATED", "LINKS_TO", "MENTIONS"}
    candidates = [e for e in edges if e[2].get("layer") == "llm" or e[2].get("relation") in keep_rels]
    candidates.sort(key=lambda e: -_edge_score(e[2], q_tokens, g, e[0], e[1]))
    top_edges = candidates[:MAX_FACTS]

    fact_lines = []
    reached_pages = {n[5:] for n in nodes if n.startswith("page:")}
    cite_counts: dict[str, int] = {s: 0 for s in reached_pages}
    for u, v, d in top_edges:
        src = d.get("source", "")
        ev = d.get("evidence", "")
        line = f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}   [{src}]" + (f' "{ev}"' if ev else "")
        fact_lines.append(line)
        touched = {n[5:] for n in (u, v) if n.startswith("page:")}
        if src in reached_pages:
            touched.add(src)
        for s in touched:
            cite_counts[s] = cite_counts.get(s, 0) + 1

    ranked_pages = sorted(reached_pages, key=lambda s: (-cite_counts.get(s, 0), s))[:MAX_PAGES]
    retriever = get_retriever()
    bm25_scores = retriever.bm25.scores(tokenize(question))
    chunks_by_slug: dict[str, list[int]] = {}
    for idx, ch in enumerate(retriever.chunks):
        chunks_by_slug.setdefault(ch["slug"], []).append(idx)

    passages = []
    for slug in ranked_pages:
        idxs = chunks_by_slug.get(slug, [])
        if idxs:
            best_idx = max(idxs, key=lambda i: bm25_scores[i])
            passages.append(f"[{slug}] {retriever.chunks[best_idx]['text']}")

    sections = []
    if fact_lines:
        sections.append("Graph facts:\n" + "\n".join(fact_lines))
    if passages:
        sections.append("\n\n".join(passages))
    return "\n\n".join(sections), ranked_pages


# --------------------------------------------------------------------------- answer
def answer(question: str, hops: int = 2, hybrid: bool = False) -> dict:
    """GraphRAG answer. hybrid=True also appends the flat-RAG top-4 chunks (graph + text)."""
    g = graph()
    start = seeds(question, g)
    nodes, edges = expand(g, start, hops)
    context, pages = textualize(g, question, nodes, edges)
    if hybrid:
        extra = [c for c in get_retriever().search(question, 4) if c["slug"] not in pages]
        context += "\n\n" + "\n\n".join(f"[{c['slug']}] {c['text']}" for c in extra)
        pages += list(dict.fromkeys(c["slug"] for c in extra))
    return {"answer": generate(question, context), "pages": pages, "seeds": start[:10],
            "subgraph": {"nodes": len(nodes), "edges": len(edges)},
            "context_tokens": llm.approx_tokens(context)}


def related(entity: str, g=None) -> list[str]:
    """Every semantic (llm-layer) edge touching an entity, for exploration in class."""
    g = g or graph()
    key = canon(entity)
    nodes = [n for n, d in g.nodes(data=True) if canon(d.get("label", "")) == key]
    out = []
    for n in nodes:
        for u, v, d in list(g.out_edges(n, data=True)) + list(g.in_edges(n, data=True)):
            if d.get("layer") == "llm":
                out.append(f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)}  [{d['source']}]")
    return sorted(set(out))


# ------------------------------------------------------- bonus: global summaries
COMMUNITIES_FILE = config.OUT / "community_summaries.json"

COMMUNITY_SYSTEM = """You summarize one community of the Graph Nexus SDK knowledge graph.
Write a concise factual summary covering the community's pages, APIs, options, defaults,
limitations, and cross-page differences. Preserve exact API names, complete lists (such as
unsupported languages or centrality measures), and [slug] citations for key facts."""

GLOBAL_MAP_SYSTEM = """You extract relevant facts from one Graph Nexus community summary to help answer a question.
Reply with one JSON object and nothing else:
{"score": <integer 0 to 10>, "points": "<concise bullet points with [slug] citations; empty if score is 0>", "pages": ["<slug>", ...]}.
Use ONLY facts stated in the summary. Score 0 if the community has nothing relevant."""


def build_community_summaries(g=None, force: bool = False) -> tuple[list[dict], dict]:
    """Group the graph with Louvain communities and summarize each community (fast tier)."""
    if COMMUNITIES_FILE.exists() and not force:
        return json.loads(COMMUNITIES_FILE.read_text()), {"cached": True}

    g = g or graph()
    ug = nx.Graph()
    for u, v, d in g.edges(data=True):
        if d.get("relation") in SKIP_RELATIONS:
            continue
        ug.add_edge(u, v, weight=(ug[u][v]["weight"] + 1) if ug.has_edge(u, v) else 1)

    comms = sorted(nx.community.louvain_communities(ug, weight="weight", seed=42), key=len, reverse=True)
    pages_by_slug = {p["slug"]: p for p in load_pages()}

    prompts, meta = [], []
    for cid, comm_nodes in enumerate(comms):
        page_slugs = sorted(n[5:] for n in comm_nodes if n.startswith("page:") and n[5:] in pages_by_slug)
        llm_edges, other_edges = [], []
        for u, v, d in g.edges(data=True):
            if u in comm_nodes and v in comm_nodes and d.get("relation") not in SKIP_RELATIONS:
                line = f"{_label(g, u)} -[{d['relation']}]-> {_label(g, v)} [{d.get('source', '')}]"
                if d.get("evidence"):
                    line += f' "{d["evidence"]}"'
                (llm_edges if d.get("layer") == "llm" else other_edges).append(line)

        per_page = min(4800, 14000 // max(1, len(page_slugs)))
        excerpts = [f"[{s}] {pages_by_slug[s]['title']}\n{pages_by_slug[s]['markdown'][:per_page]}"
                    for s in page_slugs]
        facts_text = "\n".join((llm_edges + other_edges)[:50]) or "(none)"
        prompts.append(
            f"Community C{cid:02d} ({len(comm_nodes)} nodes, {len(page_slugs)} pages)\n\n"
            f"Graph relations:\n{facts_text}\n\n"
            f"Page excerpts:\n" + ("\n\n".join(excerpts) or "(none)")
        )
        meta.append((cid, len(comm_nodes), page_slugs))

    llm.reset_usage()
    summaries = llm.pmap(lambda p: llm.chat(p, system=COMMUNITY_SYSTEM, tier="fast", max_tokens=4000).strip(), prompts)
    u = llm.reset_usage()
    out = [{"id": cid, "nodes": n_cnt, "pages": p_slugs, "summary": summ}
           for (cid, n_cnt, p_slugs), summ in zip(meta, summaries)]
    COMMUNITIES_FILE.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    stats = {"communities": len(out), "calls": u.calls, "input_tokens": u.input_tokens,
             "output_tokens": u.output_tokens, "cost_usd": round(u.cost_usd(), 4)}
    return out, stats


def global_answer(question: str, top_k: int = 6) -> dict:
    """GraphRAG Global Search (map-reduce over Louvain community summaries)."""
    communities, _ = build_community_summaries()
    known = {p["slug"] for p in load_pages()}

    def _map_one(c: dict) -> tuple[int, str, list[str]]:
        prompt = f"Question: {question}\n\nCommunity C{c['id']:02d} (pages: {', '.join(c['pages'])}):\n{c['summary']}"
        raw = llm.chat(prompt, system=GLOBAL_MAP_SYSTEM, tier="fast", max_tokens=1500)
        data = llm.parse_json(raw, default={})
        if not isinstance(data, dict):
            return 0, "", []
        try:
            score = int(data.get("score", 0))
        except (TypeError, ValueError):
            score = 0
        points = str(data.get("points") or "").strip()
        pgs = [str(s).strip() for s in (data.get("pages") or []) if str(s).strip() in known]
        return score, points, pgs

    mapped = llm.pmap(_map_one, communities)
    relevant = sorted([(sc, pts, pgs, c["id"]) for (sc, pts, pgs), c in zip(mapped, communities)
                       if sc > 0 and pts], key=lambda x: -x[0])[:top_k]

    context = "\n\n".join(f"[Community C{cid:02d}, score={sc}]\n{pts}" for sc, pts, _, cid in relevant)
    cited = list(dict.fromkeys(
        [s for _, _, pgs, _ in relevant for s in pgs]
        + [s for s in re.findall(r"\[([a-z0-9][a-z0-9-]*)", context) if s in known]
    ))
    return {"answer": generate(question, context) if context else generate(question, "No relevant community summaries."),
            "pages": cited, "communities_used": len(relevant), "context_tokens": llm.approx_tokens(context)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="*")
    ap.add_argument("--related")
    ap.add_argument("--hybrid", action="store_true")
    ap.add_argument("--global", dest="use_global", action="store_true", help="Global search over Louvain communities")
    args = ap.parse_args()
    if args.related:
        print("\n".join(related(args.related)) or "(no semantic edges: did you build with the LLM layer?)")
    elif args.use_global:
        q = " ".join(args.question) or "Which centrality measures use link direction?"
        out = global_answer(q)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]), "| communities_used:", out["communities_used"])
    else:
        q = " ".join(args.question) or "Can I use the 3D view together with map mode?"
        out = answer(q, hybrid=args.hybrid)
        print(out["answer"], "\n\npages:", ", ".join(out["pages"]))
        print("seeds:", out["seeds"], "| subgraph:", out["subgraph"])
