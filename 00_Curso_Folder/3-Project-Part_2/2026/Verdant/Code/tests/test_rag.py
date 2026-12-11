"""Tests for the retrieval layer (chunking, BM25 ranking, facade)."""

from __future__ import annotations

import unittest

import support  # noqa: F401

from rag import BM25Index, Chunk, Retriever, chunk_markdown, normalise, tokenize


class TokenizerTests(unittest.TestCase):
    def test_accents_are_removed(self) -> None:
        self.assertEqual(normalise("Irrigação"), "irrigacao")

    def test_stopwords_and_short_tokens_dropped(self) -> None:
        tokens = tokenize("o VPD da alface e a irrigação")
        self.assertIn("vpd", tokens)
        self.assertIn("alface", tokens)
        self.assertNotIn("o", tokens)
        self.assertNotIn("da", tokens)


class ChunkingTests(unittest.TestCase):
    def test_sections_become_chunks(self) -> None:
        text = "# Titulo\n\nPrimeiro paragrafo.\n\n## Secao\n\nSegundo paragrafo."
        chunks = chunk_markdown(text, "doc.md", max_chars=500)
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[1].heading, "Secao")
        self.assertTrue(chunks[1].text.startswith("Secao:"))

    def test_long_section_is_split(self) -> None:
        sentence = "Esta e uma frase longa sobre irrigacao em estufa. "
        text = "## Longa\n\n" + sentence * 20
        chunks = chunk_markdown(text, "doc.md", max_chars=200)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.text), 260)

    def test_empty_document(self) -> None:
        self.assertEqual(chunk_markdown("", "doc.md"), [])


class BM25Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.retriever = Retriever(
            {"enabled": True, "knowledge_dir": "data/knowledge", "top_k": 3, "backend": "bm25"},
            base_dir=str(support.ROOT),
        )

    def test_corpus_is_loaded(self) -> None:
        self.assertGreater(len(self.retriever.chunks), 10)
        self.assertEqual(self.retriever.backend, "bm25")

    def test_watering_query_finds_watering_note(self) -> None:
        results = self.retriever.search("quando devo irrigar o manjericao")
        self.assertTrue(results)
        joined = " ".join(item["text"].lower() for item in results)
        self.assertTrue("irriga" in joined or "umbid" in joined or "umid" in joined)

    def test_vpd_query_finds_the_physiology_note(self) -> None:
        results = self.retriever.search("o que significa VPD alto")
        self.assertTrue(results)
        self.assertTrue(any("vpd" in item["text"].lower() for item in results))

    def test_lettuce_query_prefers_lettuce_note(self) -> None:
        results = self.retriever.search("alface tip burn calcio")
        self.assertTrue(results)
        self.assertIn("alface", results[0]["source"])

    def test_empty_query_returns_nothing(self) -> None:
        self.assertEqual(self.retriever.search(""), [])

    def test_top_k_is_respected(self) -> None:
        results = self.retriever.search("temperatura umidade irrigacao luz", top_k=2)
        self.assertLessEqual(len(results), 2)

    def test_min_score_filters(self) -> None:
        index = BM25Index([Chunk(text="nada a ver", source="x.md")])
        self.assertEqual(index.search("palavraincomum", min_score=5.0), [])

    def test_disabled_retriever_returns_nothing(self) -> None:
        retriever = Retriever({"enabled": False}, base_dir=str(support.ROOT))
        self.assertEqual(retriever.search("irrigacao"), [])
        self.assertEqual(retriever.backend, "disabled")

    def test_missing_directory_is_tolerated(self) -> None:
        retriever = Retriever({"knowledge_dir": "does/not/exist"}, base_dir=str(support.ROOT))
        self.assertEqual(retriever.search("vpd"), [])

    def test_stats_and_sources(self) -> None:
        stats = self.retriever.stats()
        self.assertTrue(stats["enabled"])
        self.assertEqual(stats["backend"], "bm25")
        self.assertTrue(any("tomate" in source for source in stats["sources"]))


if __name__ == "__main__":
    unittest.main()
