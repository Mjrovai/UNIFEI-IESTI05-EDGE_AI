import json
import math
import os
import re
import time
import requests

STOPWORDS = {
    "de", "da", "do", "das", "dos", "e", "em", "na", "no", "nas", "nos",
    "a", "o", "as", "os", "para", "por", "com", "um", "uma", "que", "se",
    "ao", "ou", "como", "mais", "entre", "sobre", "pela", "pelo", "esta",
}


def _tokenize(text: str) -> set:
    tokens = re.findall(r"[a-z0-9à-ú]+", text.lower())
    return {t for t in tokens if len(t) > 2 and t not in STOPWORDS}


def _cos_sim(a: list, b: list) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def parse_markdown_sections(kb_path: str) -> list:
    with open(kb_path, "r", encoding="utf-8") as f:
        raw = f.read()

    sections = re.split(r"(?=^##\s+)", raw, flags=re.MULTILINE)
    chunks = []
    for sec in sections:
        sec = sec.strip()
        if not sec:
            continue
        lines = sec.splitlines()
        title = lines[0].lstrip("#").strip()
        body = " ".join(line.strip() for line in lines[1:] if line.strip())
        if body:
            sec_id = title.split("]")[0].lstrip("[") if "[" in title else f"SEC-{len(chunks)+1:02d}"
            chunks.append(
                {
                    "id": sec_id,
                    "title": title,
                    "text": f"{title}: {body}",
                    "embedding": None,
                }
            )
    return chunks


class MeatRAG:
    def __init__(self, base_dir: str, rag_cfg: dict, host_ip: str):
        self.enabled = bool(rag_cfg.get("enabled", True))
        self.kb_path = os.path.join(base_dir, rag_cfg["kb_file"])
        self.index_path = os.path.join(base_dir, rag_cfg["index_file"])
        self.emb_model = rag_cfg.get("embedding_model", "bge-small")
        self.emb_url = self._resolve_embedding_url(host_ip, int(rag_cfg.get("embedding_port", 8082)))
        self.chunks = []
        if self.enabled:
            self._load_or_build_index()

    def _resolve_embedding_url(self, host_ip: str, port: int):
        for host in dict.fromkeys([host_ip, "127.0.0.1"]):
            url = f"http://{host}:{port}"
            try:
                r = requests.get(f"{url}/health", timeout=1.5)
                if r.status_code == 200:
                    return f"{url}/v1/embeddings"
            except requests.RequestException:
                continue
        return None

    def _embed(self, text: str):
        if not self.emb_url:
            return None
        try:
            r = requests.post(
                self.emb_url,
                json={"model": self.emb_model, "input": text},
                timeout=15,
            )
            r.raise_for_status()
            return r.json()["data"][0]["embedding"]
        except Exception:
            return None

    def _load_or_build_index(self):
        if os.path.exists(self.index_path) and os.path.exists(self.kb_path):
            if os.path.getmtime(self.index_path) >= os.path.getmtime(self.kb_path):
                with open(self.index_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                self.chunks = data.get("chunks", [])
                if self.emb_url and any(c.get("embedding") is None for c in self.chunks):
                    self._compute_and_save()
                return

        if os.path.exists(self.kb_path):
            self.chunks = parse_markdown_sections(self.kb_path)
            self._compute_and_save()

    def _compute_and_save(self):
        for c in self.chunks:
            if c.get("embedding") is None:
                c["embedding"] = self._embed(c["text"])
        os.makedirs(os.path.dirname(self.index_path), exist_ok=True)
        with open(self.index_path, "w", encoding="utf-8") as f:
            json.dump({"chunks": self.chunks}, f, ensure_ascii=False)

    def retrieve(self, query: str, k: int = 1) -> tuple:
        t0 = time.perf_counter()
        if not self.enabled or not self.chunks:
            return [], "disabled", 0.0

        q_vec = self._embed(query)
        q_toks = _tokenize(query)
        mode = "hybrid" if q_vec is not None else "lexical_fallback"

        scored = []
        for c in self.chunks:
            c_toks = _tokenize(c["text"])
            lex = len(q_toks & c_toks) / max(1, len(q_toks))
            if q_vec is not None and c.get("embedding"):
                vec = _cos_sim(q_vec, c["embedding"])
                score = 0.5 * vec + 0.5 * lex
            else:
                score = lex
            scored.append((score, c))

        scored.sort(key=lambda x: x[0], reverse=True)
        top = [
            {"id": c["id"], "title": c["title"], "text": c["text"], "score": round(s, 3)}
            for s, c in scored[:k]
        ]
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return top, mode, elapsed_ms
