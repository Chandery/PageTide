"""论文库 重命名: the person's own title for a paper, with the source title kept to restore."""
import tempfile
import unittest
from pathlib import Path

from app.db import Store
from app.organization import Organization


class RenameTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(Path(self.tmp.name) / "library.sqlite")
        self.store.init()
        self.addCleanup(self.store.close)
        self.store.upsert_papers([{"key": "pdf:abc", "title": "10-BNSFC-2025-0025-online 1..11", "doi": None}])
        self.store.save_to_library("pdf:abc")
        self.org = Organization(self.store)

    def item(self):
        return next(p for p in self.org.snapshot()["items"] if p["key"] == "pdf:abc")

    def test_a_rename_changes_the_shown_title_and_keeps_the_source_title(self):
        result = self.store.rename_paper("pdf:abc", "  具身智能的关键挑战\n和技术 ")
        self.assertEqual(result["title"], "具身智能的关键挑战 和技术")
        self.assertEqual(result["original_title"], "10-BNSFC-2025-0025-online 1..11")
        self.assertEqual(self.item()["title"], "具身智能的关键挑战 和技术")
        self.assertEqual(self.item()["original_title"], "10-BNSFC-2025-0025-online 1..11")

    def test_a_second_rename_keeps_the_first_source_title_and_renaming_back_forgets_it(self):
        self.store.rename_paper("pdf:abc", "第一次")
        self.assertEqual(self.store.rename_paper("pdf:abc", "第二次")["original_title"], "10-BNSFC-2025-0025-online 1..11")
        restored = self.store.rename_paper("pdf:abc", "10-BNSFC-2025-0025-online 1..11")
        self.assertIsNone(restored["original_title"])
        self.assertNotIn("original_title", self.item())

    def test_a_later_metadata_upsert_does_not_undo_the_rename(self):
        self.store.rename_paper("pdf:abc", "我的题名")
        self.store.upsert_papers([{"key": "pdf:abc", "title": "Source title again"}])
        self.assertEqual(self.item()["title"], "我的题名")

    def test_an_empty_or_unknown_rename_is_refused(self):
        with self.assertRaises(ValueError):
            self.store.rename_paper("pdf:abc", "   ")
        with self.assertRaises(ValueError):
            self.store.rename_paper("missing", "题名")
        with self.assertRaises(ValueError):
            self.store.rename_paper("pdf:abc", "x" * 501)
        self.assertEqual(self.item()["title"], "10-BNSFC-2025-0025-online 1..11")


if __name__ == "__main__":
    unittest.main()
