"""Care-guide retrieval (RAG) for the Virtual Garden.

Based on the course's build_index.py and ask_dengue.py (Lab W13): same SQLite schema
(chunks + FTS5 + embedding BLOB + meta probe), same embedding call, same vector search,
BM25 keyword search and RRF fusion.

What changed from the lab, and why:
  - Source: the sheets in knowledge/*.md (three species + one general sheet adapted from the
    Virginia Extension chapter) instead of a PDF text, so the PDF
    cleaning functions are gone. Each "## " section is a section; the bullets of
    "Common problems" are one chunk each (a symptom per chunk).
  - A `plant` column, so a question can be restricted to one species.
  - search_care_guide(): the interface the agent tool will call.

  python3 rag.py build                          # needs the embedding server on :8082
  python3 rag.py "why are the leaves yellow" pothos
  python3 rag.py --mode keyword "root rot"      # no embedding server needed
"""
import argparse
import os
import re
import sqlite3
import sys
import time
from array import array
from operator import mul
from pathlib import Path

import requests

EMBED_URL = "http://127.0.0.1:8082/v1/embeddings"
HERE = Path(__file__).resolve().parent
KNOWLEDGE_DIR = HERE.parent / "knowledge"
DB_PATH = KNOWLEDGE_DIR / "care_guide.db"

# Same table as the lab (build_index.py / ask_dengue.py).
PREFIXES = {
    "bge-small":      ("Represent this sentence for searching relevant passages: ", ""),
    "minilm":         ("", ""),
    "e5-small":       ("query: ", "passage: "),
    "nomic-embed":    ("search_query: ", "search_document: "),
    "embeddinggemma": ("task: search result | query: ", "title: none | text: "),
}

GENERAL = "general_indoor_care"   # sheet that applies to every plant (Virginia Extension ch. 12)

PROBE = "Pothos needs bright, indirect light."   # stored at build time, checked at load time

session = requests.Session()


# ─── 1. Structure: species sheets -> sections ───────────────────────
def read_sheets(knowledge_dir):
    """One dict per '## ' section of every sheet: plant, title, section, paras."""
    sections = []
    for path in sorted(Path(knowledge_dir).glob("*.md")):
        text = path.read_text(encoding="utf-8")
        title = text.splitlines()[0].lstrip("# ").strip()
        for part in re.split(r"^## ", text, flags=re.M)[1:]:   # [0] is the intro paragraph
            heading, _, body = part.partition("\n")
            heading = heading.strip()
            if heading.lower() == "sources" or not body.strip():
                continue
            paras = []
            for block in re.split(r"\n\s*\n", body.strip()):
                # a bullet list becomes one paragraph per bullet
                for item in re.split(r"\n(?=- )", block):
                    paras.append(" ".join(item.removeprefix("- ").split()))
            sections.append({"plant": path.stem, "title": title,
                             "section": heading, "paras": paras})
    return sections


# ─── 2. Chunking: pack paragraphs up to max_words, with overlap ─────
# Same function as the lab.
def chunk_section(sec, max_words, overlap_words):
    words_of = lambda t: len(t.split())
    chunks, buf = [], []
    for p in sec["paras"]:
        if buf and sum(map(words_of, buf)) + words_of(p) > max_words:
            chunks.append(" ".join(buf))
            tail = " ".join(buf).split()[-overlap_words:] if overlap_words else []
            buf = [" ".join(tail)] if tail else []
        while words_of(p) > max_words:                # one very long paragraph
            w = p.split()
            chunks.append(" ".join(buf + [" ".join(w[:max_words])]))
            buf, p = [], " ".join(w[max_words - overlap_words:])
        buf.append(p)
    if buf:
        chunks.append(" ".join(buf))
    return chunks


def make_chunks(knowledge_dir, max_words=110, overlap=15):
    rows = []   # (plant, section, text)
    for sec in read_sheets(knowledge_dir):
        # Symptoms are separate bullets: keep one per chunk so each can be found alone.
        if sec["section"].lower() == "common problems":
            texts = sec["paras"]
        else:
            texts = chunk_section(sec, max_words, overlap)
        for text in texts:
            # Contextual header, as in the lab: the species and section travel with the chunk.
            rows.append((sec["plant"], sec["section"],
                         f"{sec['title']} - {sec['section']}\n{text}"))
    return rows


# ─── 3. Embedding: one HTTP call per batch of chunks (same as the lab) ──
def embed(texts):
    r = session.post(EMBED_URL, json={"input": texts}, timeout=600)
    r.raise_for_status()
    data = r.json()
    vecs = [d["embedding"] for d in sorted(data["data"], key=lambda d: d["index"])]
    return vecs, data["usage"]["prompt_tokens"]


def build_index(db_path=DB_PATH, knowledge_dir=KNOWLEDGE_DIR, model="bge-small",
                max_words=110, overlap=15, batch=8):
    rows = make_chunks(knowledge_dir, max_words, overlap)
    print(f"{len(rows)} chunks (max {max_words} words, overlap {overlap})")
    db = sqlite3.connect(db_path)
    db.executescript("""
        DROP TABLE IF EXISTS chunks;
        DROP TABLE IF EXISTS chunks_fts;
        DROP TABLE IF EXISTS meta;
        CREATE TABLE chunks (id INTEGER PRIMARY KEY, plant TEXT, section TEXT,
                             text TEXT, n_tokens INTEGER, emb BLOB);
        CREATE VIRTUAL TABLE chunks_fts USING fts5(text, content='chunks',
                                                   content_rowid='id');
        CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    doc_prefix = PREFIXES[model][1]
    t0, total_tokens, dim = time.perf_counter(), 0, 0
    for i in range(0, len(rows), batch):
        part = rows[i:i + batch]
        vecs, n_tok = embed([doc_prefix + r[2] for r in part])
        total_tokens += n_tok
        dim = len(vecs[0])
        for (plant, section, text), vec in zip(part, vecs):
            db.execute("INSERT INTO chunks (plant, section, text, n_tokens, emb) "
                       "VALUES (?, ?, ?, ?, ?)",
                       (plant, section, text, len(text.split()), array("f", vec).tobytes()))
    elapsed = time.perf_counter() - t0
    db.execute("INSERT INTO chunks_fts (chunks_fts) VALUES ('rebuild')")
    probe = embed([PROBE])[0][0]
    db.executemany("INSERT INTO meta VALUES (?, ?)",
                   [("model", model), ("dim", str(dim)), ("max_words", str(max_words)),
                    ("probe", array("f", probe).tobytes().hex())])
    db.commit()
    print(f"Indexed {len(rows)} chunks, {total_tokens} tokens in {elapsed:.1f} s -> {db_path}")


# ─── 4. Loading the index and searching (from ask_dengue.py) ────────
class Index:
    def __init__(self, path=DB_PATH):
        # sqlite3.connect creates an empty file if the path does not exist,
        # which later fails with a confusing "no such table".
        if not os.path.exists(path):
            raise FileNotFoundError(
                f"index not found at {path}; run 'python3 rag.py build'")
        self.db = sqlite3.connect(path, check_same_thread=False)
        meta = dict(self.db.execute("SELECT key, value FROM meta"))
        self.model = meta["model"]
        self.query_prefix = PREFIXES[self.model][0]
        self.rows = []                          # (id, plant, section, text, vec)
        for cid, plant, sec, text, blob in self.db.execute(
                "SELECT id, plant, section, text, emb FROM chunks"):
            vec = array("f")
            vec.frombytes(blob)
            self.rows.append((cid, plant, sec, text, vec))
        self.by_id = {r[0]: r for r in self.rows}
        self.plants = sorted({r[1] for r in self.rows})
        self.probe_hex = meta.get("probe")

    def check_model(self):
        """Vectors from different models are not comparable: fail loudly."""
        if not self.probe_hex:
            return
        stored = array("f")
        stored.frombytes(bytes.fromhex(self.probe_hex))
        now = embed([PROBE])[0][0]
        if len(now) != len(stored) or sum(map(mul, now, stored)) < 0.99:
            raise RuntimeError(f"The embedding server on {EMBED_URL} is not running the "
                               f"model this index was built with ({self.model}).")

    def embed_query(self, question):
        r = session.post(EMBED_URL, json={"input": [self.query_prefix + question]},
                         timeout=60)
        r.raise_for_status()
        return r.json()["data"][0]["embedding"]

    # Vectors are unit length, so cosine similarity is a plain dot product.
    def vector_search(self, qvec, k, plant=None):
        scored = [(sum(map(mul, qvec, r[4])), r[0]) for r in self.rows
                  if plant is None or r[1] in (plant, GENERAL)]
        scored.sort(reverse=True)
        return scored[:k]

    # SQLite's FTS5 ranks by BM25: exact words, no embeddings involved.
    def keyword_search(self, question, k, plant=None):
        words = re.findall(r"[A-Za-z0-9]{3,}", question)
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in words)
        sql = ("SELECT rowid, bm25(chunks_fts) FROM chunks_fts "
               "WHERE chunks_fts MATCH ? ")
        args = [match]
        if plant:   # that species plus the general sheet (the FTS rowid is the chunk id)
            sql += "AND rowid IN (SELECT id FROM chunks WHERE plant IN (?, ?)) "
            args += [plant, GENERAL]
        sql += "ORDER BY bm25(chunks_fts) LIMIT ?"
        args.append(k)
        return [(-score, cid) for cid, score in self.db.execute(sql, args).fetchall()]


def rrf(rankings, k=60):
    """Reciprocal Rank Fusion: merge ranked lists without comparing scores. (Lab code.)"""
    fused = {}
    for ranking in rankings:
        for rank, (_, cid) in enumerate(ranking):
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (k + rank + 1)
    return sorted(((s, cid) for cid, s in fused.items()), reverse=True)


def retrieve(question, index, k=3, mode="hybrid", plant=None):
    """Lab's retrieve(), without the reranker. mode: vector, keyword or hybrid."""
    pool = 4 * k if mode == "hybrid" else k
    if mode == "keyword":
        hits = index.keyword_search(question, k, plant)
    else:
        vec_hits = index.vector_search(index.embed_query(question), pool, plant)
        hits = rrf([vec_hits, index.keyword_search(question, pool, plant)]) \
            if mode == "hybrid" else vec_hits
    return hits[:k]


def search_care_guide(question, plant=None, k=3, mode="hybrid", index=None):
    """What the agent tool calls. plant: sheet id ('pothos', 'snake_plant', 'jade_plant')
    or None for all; a plant also searches the general sheet, which applies to every plant.
    Returns a list of dicts: plant, section, text."""
    index = index or Index()
    return [{"plant": index.by_id[cid][1], "section": index.by_id[cid][2],
             "text": index.by_id[cid][3]}
            for _, cid in retrieve(question, index, k, mode, plant)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("question", help='a question, or "build" to (re)build the index')
    ap.add_argument("plant", nargs="?")
    ap.add_argument("--mode", default="hybrid", choices=["vector", "keyword", "hybrid"])
    ap.add_argument("--k", type=int, default=3)
    ap.add_argument("--model", default="bge-small", choices=PREFIXES)
    args = ap.parse_args()
    if args.question == "build":
        return build_index(model=args.model)
    index = Index()
    if args.mode != "keyword":
        index.check_model()
    for h in search_care_guide(args.question, args.plant, args.k, args.mode, index):
        print(f"[{h['plant']} / {h['section']}]\n  {h['text'][:220]}\n")


if __name__ == "__main__":
    sys.exit(main())
