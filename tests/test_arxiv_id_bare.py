"""papers.arxiv_id is always a bare arXiv id ("2612.26898", "math/0501001"), never a link.

OpenAlex reports `ids.arxiv` as "https://arxiv.org/abs/<id>"; stored as is, paper_url built
"https://arxiv.org/abs/https://arxiv.org/abs/<id>" and the arXiv PDF route pointed nowhere.
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.db import Store
from app.pdf_fetch import candidates
from app.source_adapters import openalex_routes, paper_url
from app.sources import bare_arxiv_id, ids_of, slim


def work(**extra):
    base = {"id": "https://openalex.org/W1", "doi": "https://doi.org/10.48550/arxiv.2612.26898",
            "title": "A paper", "ids": {"arxiv": "https://arxiv.org/abs/2612.26898"}}
    base.update(extra)
    return base


class BareArxivIdTest(unittest.TestCase):
    def test_forms(self):
        cases = {
            "2612.26898": "2612.26898",
            "https://arxiv.org/abs/2612.26898": "2612.26898",
            "http://arxiv.org/abs/2612.26898v2": "2612.26898v2",
            "https://www.arxiv.org/pdf/2612.26898.pdf": "2612.26898",
            "https://arxiv.org/abs/https://arxiv.org/abs/2612.26898": "2612.26898",
            "arXiv:2612.26898": "2612.26898",
            "https://doi.org/10.48550/arxiv.2612.26898": "2612.26898",
            "https://arxiv.org/abs/math/0501001": "math/0501001",
            "math/0501001": "math/0501001",
            " 2612.26898 ": "2612.26898",
            "": None, None: None, "   ": None,
        }
        for raw, want in cases.items():
            self.assertEqual(bare_arxiv_id(raw), want, raw)

    def test_openalex_work_gives_bare_id(self):
        self.assertEqual(ids_of(work())["arxiv_id"], "2612.26898")
        self.assertEqual(slim(work())["arxiv_id"], "2612.26898")
        self.assertEqual(ids_of(work(ids={}))["arxiv_id"], "2612.26898")       # from the arXiv DOI

    def test_links_have_one_prefix(self):
        paper = slim(work())
        self.assertEqual(paper_url(paper), "https://arxiv.org/abs/2612.26898")
        self.assertEqual(openalex_routes(paper)[0]["url"], "https://arxiv.org/pdf/2612.26898")
        self.assertEqual(candidates(paper)[0]["url"].count("arxiv.org"), 1)

    def test_stored_link_form_still_reads_as_one_link(self):
        stored = {"arxiv_id": "https://arxiv.org/abs/2612.26898"}       # written by an unfixed build
        self.assertEqual(paper_url(stored), "https://arxiv.org/abs/2612.26898")
        self.assertEqual(openalex_routes(stored)[0]["url"], "https://arxiv.org/pdf/2612.26898")
        self.assertEqual(candidates(stored)[0]["url"], "https://arxiv.org/pdf/2612.26898")


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "t.sqlite"

    def tearDown(self):
        self.tmp.cleanup()

    def test_upsert_stores_bare_id(self):
        store = Store(self.path)
        store.init()
        store.upsert_papers([{"key": "k1", "title": "T", "arxiv_id": "https://arxiv.org/abs/2612.26898"}])
        self.assertEqual(store.conn.execute("SELECT arxiv_id FROM papers").fetchone()[0], "2612.26898")
        store.close()

    def test_init_repairs_stored_links(self):
        store = Store(self.path)
        store.init()
        store.upsert_papers([{"key": "k1", "title": "T"}, {"key": "k2", "title": "U"}, {"key": "k3", "title": "V"}])
        store.conn.execute("UPDATE papers SET arxiv_id='https://arxiv.org/abs/2612.27897' WHERE key='k1'")
        store.conn.execute("UPDATE papers SET arxiv_id='https://arxiv.org/abs/math/0501001' WHERE key='k2'")
        store.conn.execute("UPDATE papers SET arxiv_id='2501.03575' WHERE key='k3'")
        store.conn.commit()
        store.close()
        store = Store(self.path)
        store.init()
        rows = dict(store.conn.execute("SELECT key, arxiv_id FROM papers").fetchall())
        self.assertEqual(rows, {"k1": "2612.27897", "k2": "math/0501001", "k3": "2501.03575"})
        store.close()


if __name__ == "__main__":
    unittest.main()
