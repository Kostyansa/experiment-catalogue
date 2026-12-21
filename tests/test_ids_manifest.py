from __future__ import annotations

import tempfile
import unittest
from datetime import date
from pathlib import Path

from experiment_catalog.ids import (
    generate_experiment_id,
    normalize_project_code,
    project_code,
    slugify,
)
from experiment_catalog.manifest import (
    MANIFEST_NAME,
    ManifestData,
    read_manifest,
    write_manifest,
)
from experiment_catalog.models import ManifestError, decode_sources, encode_sources


class IdTests(unittest.TestCase):
    def test_slugify_and_project_code(self) -> None:
        self.assertEqual(slugify("Sample A (repeat #2)"), "sample-a-repeat-2")
        self.assertEqual(slugify("***"), "experiment")
        self.assertEqual(project_code(Path("/data/Example Project")), "EXAM")
        self.assertEqual(normalize_project_code("lab-2"), "LAB2")
        with self.assertRaises(ValueError):
            normalize_project_code("---")

    def test_collision_suffixes_and_case_insensitive_check(self) -> None:
        existing = {"TEST-20261218-sample"}
        first = generate_experiment_id("TEST", date(2026, 12, 18), "sample", existing)
        self.assertEqual(first, "TEST-20261218-sample-2")
        existing.add(first)
        second = generate_experiment_id(
            "TEST", date(2026, 12, 18), "sample", existing | {"test-20261218-sample-3"}
        )
        self.assertEqual(second, "TEST-20261218-sample-4")


class ManifestTests(unittest.TestCase):
    def test_roundtrip_is_sparse_and_preserves_extra_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = ManifestData(
                id="TEST-20261218-sample",
                created_at="2026-12-18T10:00:00+00:00",
                title="Pressure sweep",
                tags=["calibration", "low-temp"],
                custom_fields={"operator": "AB"},
                extra={"future_key": "keep me"},
            )
            path = write_manifest(folder, manifest)
            self.assertEqual(path.name, MANIFEST_NAME)
            loaded = read_manifest(folder)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded.id, "TEST-20261218-sample")
            self.assertEqual(loaded.title, "Pressure sweep")
            self.assertEqual(loaded.tags, ["calibration", "low-temp"])
            self.assertEqual(loaded.custom_fields, {"operator": "AB"})
            self.assertEqual(loaded.extra, {"future_key": "keep me"})
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("files:", text)
            self.assertNotIn("file_count", text)
            self.assertLess(path.stat().st_size, 400)

    def test_minimal_draft_manifest_size(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write_manifest(
                folder,
                ManifestData(
                    id="TEST-20261218-sample",
                    created_at="2026-12-18T10:00:00+00:00",
                    updated_at="2026-12-18T10:00:00+00:00",
                ),
            )
            size = (folder / MANIFEST_NAME).stat().st_size
            self.assertGreaterEqual(size, 60)
            self.assertLessEqual(size, 200)

    def test_invalid_manifest_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / MANIFEST_NAME).write_text("- just\n- a list\n", encoding="utf-8")
            with self.assertRaises(ManifestError):
                read_manifest(folder)
            (folder / MANIFEST_NAME).write_text("schema: [unclosed\n", encoding="utf-8")
            with self.assertRaises(ManifestError):
                read_manifest(folder)

    def test_missing_manifest_returns_none(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(read_manifest(Path(tmp)))

    def test_source_encoding_roundtrip(self) -> None:
        sources = {
            "id": "manifest",
            "title": "manual",
            "description": "inferred",
            "status": "inferred",
            "tags": "scan",
            "notes": "manual",
            "owner": "scan",
            "custom_fields": "manifest",
            "aliases": "manifest",
            "created_at": "manifest",
            "updated_at": "manifest",
        }
        encoded = encode_sources(sources)
        self.assertLess(len(encoded), 70)
        self.assertEqual(decode_sources(encoded), sources)


if __name__ == "__main__":
    unittest.main()
