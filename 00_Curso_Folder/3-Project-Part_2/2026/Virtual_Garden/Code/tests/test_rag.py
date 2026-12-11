"""RAG: the general sheet is indexed, and asking about one plant also finds it."""
import tempfile
import unittest
from pathlib import Path

import _helpers  # noqa: F401
import rag


def fake_embed(texts):
    return [[1.0] + [0.0] * 3 for _ in texts], 0           # no embedding server in tests


class Rag(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rag.embed = fake_embed
        cls.db = Path(tempfile.mkdtemp(prefix="vg_rag_")) / "care.db"
        rag.build_index(db_path=cls.db, knowledge_dir=rag.KNOWLEDGE_DIR)
        cls.index = rag.Index(cls.db)

    def search(self, q, plant=None):
        return rag.search_care_guide(q, plant, k=3, mode="keyword", index=self.index)

    def test_every_sheet_is_indexed(self):
        plants = {r[1] for r in self.index.rows}
        self.assertEqual(plants, {"snake_plant", "pothos", "jade_plant", rag.GENERAL})

    def test_a_plant_question_also_reaches_the_general_sheet(self):
        hits = self.search("brown leaf tips soluble salts leach", "jade_plant")
        self.assertIn(rag.GENERAL, {h["plant"] for h in hits})
        self.assertNotIn("pothos", {h["plant"] for h in hits})      # other species stay out

    def test_chunks_name_their_source(self):
        hits = self.search("overwatering yellow leaves water less often")
        self.assertTrue(any("Virginia Extension" in h["text"] for h in hits))


if __name__ == "__main__":
    unittest.main()
