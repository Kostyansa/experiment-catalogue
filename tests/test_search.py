from __future__ import annotations

import tempfile
import time
import unittest
from pathlib import Path

from experiment_catalog import Catalog


class SearchTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.root = self.base / "Data"
        self.root.mkdir()
        self.catalog = Catalog(self.base / "home")
        self.catalog.add_root(self.root, project="SRCH")

        folder = self.root / "sample_a"
        folder.mkdir()
        (folder / "run_data.csv").write_text("temp,pressure\n300,1.2\n", encoding="utf-8")
        (folder / "README.md").write_text("Elevated pressure experiment\n", encoding="utf-8")
        self.catalog.scan_all()
        self.exp_id = next(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "sample_a"
        )
        self.catalog.update_experiment(
            self.exp_id,
            {
                "title": "Diamond anvil run",
                "description": "High pressure test",
                "tags": ["physics", "Anvil"],
                "notes": "Needs recalibration in spring",
                "aliases": ["DA-001"],
            },
        )

    def tearDown(self) -> None:
        self._temp.cleanup()

    def test_empty_query_returns_all(self) -> None:
        results = self.catalog.search("")
        self.assertEqual(len(results), 2)
        self.assertTrue(all(result.match_field == "" for result in results))

    def test_keyword_search_across_fields_is_case_insensitive(self) -> None:
        cases = {
            "diamond": "title",
            "HIGH PRESSURE": "description",
            "physics": "tags",
            "RECALIBRATION": "notes",
            "run_data.csv": "file",
        }
        for query, expected_field in cases.items():
            with self.subTest(query=query):
                results = self.catalog.search(query)
                matching = [r for r in results if r.experiment.id == self.exp_id]
                self.assertEqual(len(matching), 1)
                result = matching[0]
                self.assertEqual(result.match_field, expected_field)
                self.assertTrue(result.context)

    def test_file_match_returns_file_and_context(self) -> None:
        result = next(r for r in self.catalog.search("run_data") if r.experiment.id == self.exp_id)
        self.assertEqual(result.match_field, "file")
        self.assertEqual(result.matched_files, ("run_data.csv",))
        self.assertIn("run_data.csv", result.context)

    def test_exact_id_and_alias_lookup(self) -> None:
        by_id = self.catalog.search(self.exp_id.lower())
        self.assertEqual(by_id[0].experiment.id, self.exp_id)
        self.assertEqual(by_id[0].match_field, "id")
        self.assertIn(self.exp_id, by_id[0].context)

        by_alias = self.catalog.search("da-001")
        self.assertEqual(by_alias[0].experiment.id, self.exp_id)
        self.assertEqual(by_alias[0].match_field, "alias")
        self.assertIn("DA-001", by_alias[0].context)

    def test_like_wildcards_are_escaped(self) -> None:
        self.assertEqual(self.catalog.search("%"), [])
        self.assertEqual(self.catalog.search("sample%a"), [])
        underscore_matches = self.catalog.search("_")
        self.assertEqual([r.experiment.id for r in underscore_matches], [self.exp_id])
        self.assertEqual(underscore_matches[0].matched_files, ("run_data.csv",))
        self.assertEqual(self.catalog.search("run_ata"), [])

    def test_no_match_returns_empty_list(self) -> None:
        self.assertEqual(self.catalog.search("nonexistent-keyword"), [])

    def test_search_scale_interactive_budget(self) -> None:
        scale_root = self.base / "ScaleData"
        scale_catalog = Catalog(self.base / "scale-home")
        scale_root.mkdir()
        scale_catalog.add_root(scale_root, project="SCAL")
        for index in range(400):
            folder = scale_root / f"experiment_{index:04d}"
            folder.mkdir()
            (folder / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        scale_catalog.scan_all()
        started = time.perf_counter()
        results = scale_catalog.search("experiment_0399")
        elapsed = time.perf_counter() - started
        self.assertEqual(len(results), 1)
        self.assertLess(elapsed, 0.5)


if __name__ == "__main__":
    unittest.main()
