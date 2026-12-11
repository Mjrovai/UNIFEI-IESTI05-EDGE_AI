"""Retrieval-Augmented Generation over the local plant care sheets.

Two interchangeable retrieval backends:

``bm25`` (default)
    A lexical ranker implemented here in pure Python. It needs no extra model,
    no extra process and no extra RAM, and it is deterministic. On a device that
    already struggles to hold a 0.8B model, that matters.

``embeddings`` (optional)
    Cosine similarity over vectors from a second ``llama-server --embedding``
    instance. Better recall on paraphrases, but it costs a second server, an
    embedding model on disk and roughly 1-2 s per query batch on the MPU. Enable
    it in ``config.yaml`` (``rag.backend: embeddings``) if the board allows.

Both backends return the same structure so the prompt builder is unaware of the
choice: ``{"text": ..., "source": ..., "score": ...}``.
"""

from __future__ import annotations

import math
import os
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

from utils import get_logger

LOGGER = get_logger("rag")

_WORD = re.compile(r"[a-z0-9]+")
_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")

# Domain words that carry no retrieval signal in this corpus.
STOPWORDS = {
    "a", "o", "as", "os", "um", "uma", "de", "do", "da", "dos", "das", "em", "no",
    "na", "nos", "nas", "por", "para", "com", "sem", "que", "e", "ou", "se", "ao",
    "aos", "the", "and", "or", "of", "to", "in", "on", "for", "with", "is", "are",
    "it", "this", "that", "be", "as", "at", "an", "should", "i", "we", "my", "me",
    "quando", "como", "qual", "quais", "quanto", "quer", "posso", "devo", "preciso",
}


def normalise(text: str) -> str:
    """Lowercase and strip accents so 'umidade' matches 'humidade'/'umid.'."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def tokenize(text: str) -> list[str]:
    """Tokenise to alphanumeric words, dropping stopwords and 1-char tokens."""
    tokens = []
    for word in _WORD.findall(normalise(text)):
        if len(word) < 2 or word in STOPWORDS:
            continue
        tokens.append(word)
    return tokens


@dataclass
class Chunk:
    """One retrievable unit of the knowledge base."""

    text: str
    source: str
    heading: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "source": self.source, "heading": self.heading}


def chunk_markdown(text: str, source: str, max_chars: int = 700) -> list[Chunk]:
    """Split a Markdown file into heading-scoped chunks of at most ``max_chars``.

    Care sheets in this project are short and structured by heading, so chunking
    by section keeps each retrieved unit self-contained (a paragraph about
    watering never arrives without its "Watering" heading).
    """
    chunks: list[Chunk] = []
    heading = ""
    buffer: list[str] = []

    def flush() -> None:
        if not buffer:
            return
        body = " ".join(part.strip() for part in buffer if part.strip())
        if not body:
            buffer.clear()
            return
        prefix = f"{heading}: " if heading else ""
        # Split very long sections on sentence boundaries.
        if len(prefix) + len(body) <= max_chars:
            pieces = [body]
        else:
            pieces, current = [], ""
            for sentence in re.split(r"(?<=[.!?])\s+", body):
                if len(current) + len(sentence) > max_chars and current:
                    pieces.append(current.strip())
                    current = sentence
                else:
                    current += " " + sentence
            if current.strip():
                pieces.append(current.strip())
        for piece in pieces:
            chunks.append(Chunk(text=f"{prefix}{piece}".strip(), source=source, heading=heading))
        buffer.clear()

    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        match = _HEADING.match(line.strip())
        if match:
            flush()
            heading = match.group(2).strip()
            continue
        if not line.strip():
            flush()
            continue
        buffer.append(line)
    flush()
    return chunks


class BM25Index:
    """Okapi BM25 over the chunk corpus (k1=1.5, b=0.75)."""

    def __init__(self, chunks: Iterable[Chunk], k1: float = 1.5, b: float = 0.75):
        self.chunks: list[Chunk] = list(chunks)
        self.k1 = k1
        self.b = b
        self.doc_tokens: list[list[str]] = [tokenize(chunk.text) for chunk in self.chunks]
        self.doc_len: list[int] = [len(tokens) for tokens in self.doc_tokens]
        self.avg_len = (sum(self.doc_len) / len(self.doc_len)) if self.doc_len else 0.0
        self.df: dict[str, int] = {}
        self.tf: list[dict[str, int]] = []
        for tokens in self.doc_tokens:
            counts: dict[str, int] = {}
            for token in tokens:
                counts[token] = counts.get(token, 0) + 1
            self.tf.append(counts)
            for token in counts:
                self.df[token] = self.df.get(token, 0) + 1
        self.n_docs = max(1, len(self.chunks))

    def _idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        # BM25+ style always-positive idf keeps common terms from going negative.
        return math.log(1.0 + (self.n_docs - df + 0.5) / (df + 0.5))

    def search(self, query: str, top_k: int = 3, min_score: float = 0.0) -> list[dict[str, Any]]:
        """Return the ``top_k`` best chunks for ``query``."""
        terms = tokenize(query)
        if not terms or not self.chunks:
            return []
        scores = [0.0] * self.n_docs
        for term in terms:
            if term not in self.df:
                continue
            idf = self._idf(term)
            for index, counts in enumerate(self.tf):
                freq = counts.get(term, 0)
                if not freq:
                    continue
                denom = freq + self.k1 * (1 - self.b + self.b * self.doc_len[index] / max(self.avg_len, 1e-6))
                scores[index] += idf * (freq * (self.k1 + 1)) / denom

        ranked = sorted(range(self.n_docs), key=lambda i: scores[i], reverse=True)
        results: list[dict[str, Any]] = []
        for index in ranked[: max(top_k, 1) * 2]:
            if scores[index] < min_score:
                continue
            chunk = self.chunks[index]
            results.append(
                {
                    "text": chunk.text,
                    "source": chunk.source,
                    "heading": chunk.heading,
                    "score": round(scores[index], 3),
                }
            )
            if len(results) >= top_k:
                break
        return results


class EmbeddingIndex:
    """Cosine-similarity index over vectors from a llama-server embedding model."""

    def __init__(self, chunks: Iterable[Chunk], client: Any, batch_size: int = 16):
        self.chunks: list[Chunk] = list(chunks)
        self.client = client
        self.batch_size = batch_size
        self.vectors: list[list[float]] = []
        self.ready = False

    def build(self) -> bool:
        """Embed the whole corpus once at start-up. Returns True on success."""
        try:
            vectors: list[list[float]] = []
            for start in range(0, len(self.chunks), self.batch_size):
                batch = [chunk.text for chunk in self.chunks[start : start + self.batch_size]]
                vectors.extend(self.client.embed(batch))
            if len(vectors) != len(self.chunks):
                raise ValueError("embedding count mismatch")
            # Normalise once so cosine reduces to a dot product.
            self.vectors = [self._unit(vector) for vector in vectors]
            self.ready = True
            return True
        except Exception as exc:  # noqa: BLE001 - optional backend must not kill the app
            LOGGER.warning("embedding index unavailable (%s); falling back to BM25", exc)
            return False

    @staticmethod
    def _unit(vector: list[float]) -> list[float]:
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def search(self, query: str, top_k: int = 3, min_score: float = 0.0) -> list[dict[str, Any]]:
        if not self.ready:
            return []
        try:
            query_vector = self._unit(self.client.embed([query])[0])
        except Exception as exc:  # noqa: BLE001
            LOGGER.warning("embedding query failed: %s", exc)
            return []
        scored = []
        for index, vector in enumerate(self.vectors):
            similarity = sum(a * b for a, b in zip(query_vector, vector))
            if similarity >= min_score:
                scored.append((similarity, index))
        scored.sort(reverse=True)
        results = []
        for similarity, index in scored[:top_k]:
            chunk = self.chunks[index]
            results.append(
                {
                    "text": chunk.text,
                    "source": chunk.source,
                    "heading": chunk.heading,
                    "score": round(similarity, 3),
                }
            )
        return results


class Retriever:
    """Facade that loads the knowledge base and answers queries."""

    def __init__(self, rag_config: dict[str, Any], client: Any | None = None, base_dir: str = "."):
        self.config = rag_config or {}
        self.enabled = bool(self.config.get("enabled", True))
        backend = str(self.config.get("backend", "bm25")).lower()
        self.top_k = int(self.config.get("top_k", 3))
        self.min_score = float(self.config.get("min_score", 0.0))
        self.max_chars = int(self.config.get("chunk_chars", 700))
        self.base_dir = base_dir

        self.chunks: list[Chunk] = []
        self.bm25 = BM25Index([])
        self.embeddings: EmbeddingIndex | None = None
        self.backend = "disabled"

        if not self.enabled:
            LOGGER.info("RAG disabled by configuration")
            return

        self._load()
        self.bm25 = BM25Index(self.chunks)
        self.backend = "bm25"
        if backend == "embeddings" and client is not None:
            index = EmbeddingIndex(self.chunks, client)
            if index.build():
                self.embeddings = index
                self.backend = "embeddings"
        LOGGER.info("RAG ready: backend=%s chunks=%d", self.backend, len(self.chunks))

    def _load(self) -> None:
        directory = self.config.get("knowledge_dir", "data/knowledge")
        path = directory if os.path.isabs(directory) else os.path.join(self.base_dir, directory)
        if not os.path.isdir(path):
            LOGGER.warning("knowledge directory not found: %s", path)
            return
        for name in sorted(os.listdir(path)):
            if not name.lower().endswith((".md", ".txt")):
                continue
            try:
                with open(os.path.join(path, name), "r", encoding="utf-8") as handle:
                    text = handle.read()
            except OSError as exc:
                LOGGER.warning("could not read %s: %s", name, exc)
                continue
            self.chunks.extend(chunk_markdown(text, source=name, max_chars=self.max_chars))

    def search(self, query: str, top_k: int | None = None) -> list[dict[str, Any]]:
        """Retrieve care-sheet snippets relevant to ``query``."""
        if not self.enabled or not self.chunks:
            return []
        k = self.top_k if top_k is None else int(top_k)
        if self.embeddings is not None and self.embeddings.ready:
            results = self.embeddings.search(query, top_k=k, min_score=self.min_score)
            if results:
                return results
        return self.bm25.search(query, top_k=k, min_score=self.min_score)

    def sources(self) -> list[str]:
        """List the knowledge files with their chunk counts (for the dashboard)."""
        counts: dict[str, int] = {}
        for chunk in self.chunks:
            counts[chunk.source] = counts.get(chunk.source, 0) + 1
        return [f"{name} ({count} chunks)" for name, count in sorted(counts.items())]

    def stats(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "backend": self.backend,
            "chunks": len(self.chunks),
            "sources": self.sources(),
        }
