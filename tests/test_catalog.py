from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from experiment_catalog import (
    SOURCE_CSV,
    SOURCE_INFERRED,
    SOURCE_MANIFEST,
    SOURCE_MANUAL,
    Catalog,
    CatalogError,
)
from experiment_catalog.catalog import discover_folders
from experiment_catalog.manifest import MANIFEST_NAME, ManifestData, read_manifest, write_manifest
from experiment_catalog.models import ScanProgress


class CatalogTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.base = Path(self._temp.name)
        self.root = self.base / "StudyData"
        self.root.mkdir()
        self.home = self.base / "catalog-home"
        self.catalog = Catalog(self.home)
        self.catalog.add_root(self.root, project="TEST")

    def tearDown(self) -> None:
        self._temp.cleanup()


class ImportAndCatalogTests(CatalogTestCase):
    def test_every_folder_is_an_experiment_and_direct_files_only(self) -> None:
        exp_a = self.root / "exp_a"
        (exp_a / "child").mkdir(parents=True)
        (exp_a / "data.csv").write_text("a,b,c\n1,2,3\n4,5,6\n", encoding="utf-8")
        (exp_a / "README.md").write_text("# Pressure sweep\nMeasured at 300 K\n", encoding="utf-8")
        (exp_a / "child" / "semi.csv").write_text("x;y\n1;2\n3;4\n5;6\n", encoding="utf-8")
        data_before = (exp_a / "data.csv").read_bytes()
        mtime_before = (exp_a / "data.csv").stat().st_mtime_ns

        summary = self.catalog.scan_all()
        self.assertEqual(summary.errors, [])
        self.assertEqual(summary.added, 3)
        self.assertEqual(summary.folders_scanned, 3)

        experiments = {res.experiment.folder_name: res.experiment for res in self.catalog.search()}
        self.assertEqual(set(experiments), {"StudyData", "exp_a", "child"})

        exp_a_rec = experiments["exp_a"]
        self.assertEqual(exp_a_rec.title, "exp_a")
        self.assertIn("Pressure sweep", exp_a_rec.description)
        self.assertEqual(exp_a_rec.status, "draft")
        self.assertEqual(exp_a_rec.file_count, 2)
        self.assertEqual(exp_a_rec.file_types, {"csv": 1, "md": 1})
        self.assertEqual(exp_a_rec.sources["title"], SOURCE_INFERRED)
        self.assertEqual(exp_a_rec.sources["description"], SOURCE_INFERRED)
        self.assertEqual(exp_a_rec.sources["id"], SOURCE_MANIFEST)
        self.assertEqual(exp_a_rec.owner, os.environ.get("USERNAME") or exp_a_rec.owner)

        files = {record.rel_path: record for record in self.catalog.list_files(exp_a_rec.id)}
        self.assertEqual(set(files), {"data.csv", "README.md"})
        self.assertEqual(files["data.csv"].role, "data")
        self.assertEqual(files["data.csv"].sources["csv"], SOURCE_CSV)
        self.assertEqual(files["data.csv"].sources["role"], SOURCE_INFERRED)
        self.assertNotIn("csv", files["README.md"].sources)
        self.assertEqual(files["README.md"].role, "readme")
        csv_facts = files["data.csv"].csv
        self.assertIsNotNone(csv_facts)
        assert csv_facts is not None
        self.assertEqual(csv_facts.headers, ("a", "b", "c"))
        self.assertEqual(csv_facts.columns, 3)
        self.assertEqual(csv_facts.rows, 2)
        self.assertEqual(csv_facts.delimiter, ",")
        self.assertEqual(csv_facts.encoding, "utf-8")

        child_rec = experiments["child"]
        child_files = self.catalog.list_files(child_rec.id)
        self.assertEqual([record.rel_path for record in child_files], ["semi.csv"])
        child_csv = child_files[0].csv
        self.assertIsNotNone(child_csv)
        assert child_csv is not None
        self.assertEqual(child_csv.delimiter, ";")
        self.assertEqual(child_csv.rows, 3)
        self.assertEqual(child_csv.columns, 2)

        # Import is non-destructive to source data files.
        self.assertEqual((exp_a / "data.csv").read_bytes(), data_before)
        self.assertEqual((exp_a / "data.csv").stat().st_mtime_ns, mtime_before)

        # Sparse draft manifests exist inside every experiment folder.
        for folder in (self.root, exp_a, exp_a / "child"):
            manifest_path = folder / MANIFEST_NAME
            self.assertTrue(manifest_path.is_file())
            self.assertLess(manifest_path.stat().st_size, 250)
            loaded = read_manifest(folder)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertTrue(loaded.id)

    def test_cp1252_and_tab_csv_detection(self) -> None:
        folder = self.root / "encoded"
        folder.mkdir()
        (folder / "table.csv").write_bytes("name\tvalue\ncaf\xe9\t10\n".encode("cp1252"))
        self.catalog.scan_all()
        records = [res.experiment for res in self.catalog.search("encoded")]
        self.assertEqual(len(records), 1)
        files = self.catalog.list_files(records[0].id)
        self.assertEqual(len(files), 1)
        facts = files[0].csv
        self.assertIsNotNone(facts)
        assert facts is not None
        self.assertEqual(facts.encoding, "cp1252")
        self.assertEqual(facts.delimiter, "\t")
        self.assertEqual(facts.headers, ("name", "value"))
        self.assertEqual(facts.rows, 1)

    def test_manifest_loading_and_provenance(self) -> None:
        folder = self.root / "existing"
        folder.mkdir()
        (folder / "data.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        write_manifest(
            folder,
            ManifestData(
                id="LEGACY-20200101-run",
                title="Existing run",
                status="done",
                tags=["alpha", "beta"],
                notes="loaded from manifest",
                owner="Dr. Smith",
                custom_fields={"temperature": "300 K"},
                aliases=["run-old"],
                created_at="2020-01-01T00:00:00+00:00",
                updated_at="2020-01-02T00:00:00+00:00",
            ),
        )
        self.catalog.scan_all()
        experiment = self.catalog.get_experiment("LEGACY-20200101-run")
        self.assertIsNotNone(experiment)
        assert experiment is not None
        self.assertEqual(experiment.title, "Existing run")
        self.assertEqual(experiment.status, "done")
        self.assertEqual(experiment.tags, ("alpha", "beta"))
        self.assertEqual(experiment.notes, "loaded from manifest")
        self.assertEqual(experiment.custom_fields, {"temperature": "300 K"})
        self.assertEqual(experiment.aliases, ("run-old",))
        self.assertEqual(experiment.sources["title"], SOURCE_MANIFEST)
        self.assertEqual(experiment.sources["tags"], SOURCE_MANIFEST)
        self.assertEqual(experiment.file_count, 1)
        self.assertEqual(experiment.file_types, {"csv": 1})

    def test_collision_resolution_for_same_folder_names(self) -> None:
        (self.root / "group1" / "sample").mkdir(parents=True)
        (self.root / "group2" / "sample").mkdir(parents=True)
        self.catalog.scan_all()
        ids = sorted(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "sample"
        )
        self.assertEqual(len(ids), 2)
        self.assertTrue(any(item.endswith("-sample") for item in ids))
        self.assertTrue(any(item.endswith("-sample-2") for item in ids))

    def test_invalid_manifest_reports_error_and_continues(self) -> None:
        bad = self.root / "bad"
        bad.mkdir()
        (bad / MANIFEST_NAME).write_text("- not a mapping\n", encoding="utf-8")
        good = self.root / "good"
        good.mkdir()
        summary = self.catalog.scan_all()
        self.assertEqual(len(summary.errors), 1)
        self.assertIsNotNone(self.catalog.get_experiment(self._id_for_folder("good")))

    def _id_for_folder(self, name: str) -> str:
        for res in self.catalog.search():
            if res.experiment.folder_name == name:
                return res.experiment.id
        self.fail(f"No experiment for folder {name}")


class RescanAndManualEditTests(CatalogTestCase):
    def test_rescan_is_incremental_and_does_not_duplicate(self) -> None:
        folder = self.root / "exp"
        folder.mkdir()
        csv_path = folder / "data.csv"
        csv_path.write_text("a,b\n1,2\n", encoding="utf-8")
        first = self.catalog.scan_all()
        self.assertEqual(first.added, 2)
        exp_id = next(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "exp"
        )

        second = self.catalog.scan_all()
        self.assertEqual(second.added, 0)
        self.assertEqual(second.updated, 2)
        self.assertEqual(len(self.catalog.search()), 2)
        self.assertEqual(len(self.catalog.search(exp_id)), 1)

        csv_path.write_text("a,b,c\n1,2,3\n4,5,6\n", encoding="utf-8")
        (folder / "extra.txt").write_text("notes file", encoding="utf-8")
        third = self.catalog.scan_all()
        self.assertEqual(third.errors, [])
        experiment = self.catalog.get_experiment(exp_id)
        assert experiment is not None
        self.assertEqual(experiment.file_count, 2)
        files = {record.rel_path: record for record in self.catalog.list_files(exp_id)}
        facts = files["data.csv"].csv
        assert facts is not None
        self.assertEqual(facts.rows, 2)
        self.assertEqual(facts.columns, 3)
        self.assertEqual(files["extra.txt"].role, "readme")

        csv_path.unlink()
        fourth = self.catalog.scan_all()
        self.assertEqual(fourth.errors, [])
        experiment = self.catalog.get_experiment(exp_id)
        assert experiment is not None
        self.assertEqual(experiment.file_count, 1)
        self.assertEqual(
            [record.rel_path for record in self.catalog.list_files(exp_id)], ["extra.txt"]
        )

    def test_manual_edits_are_written_to_manifest_and_survive_rescan(self) -> None:
        folder = self.root / "exp"
        folder.mkdir()
        (folder / "data.csv").write_text("a\n1\n2\n3\n", encoding="utf-8")
        self.catalog.scan_all()
        exp_id = next(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "exp"
        )

        updated = self.catalog.update_experiment(
            exp_id,
            {
                "title": "Calibration run",
                "description": "Manual description",
                "status": "done",
                "tags": ["calibration", "Calibration", " low-temp "],
                "notes": "Checked by hand",
                "owner": "Lab A",
                "custom_fields": {"temperature": "300 K"},
                "aliases": ["cal-run", "old-cal"],
            },
        )
        self.assertEqual(updated.title, "Calibration run")
        self.assertEqual(updated.tags, ("calibration", "low-temp"))
        self.assertEqual(updated.sources["title"], SOURCE_MANUAL)
        self.assertEqual(updated.sources["description"], SOURCE_MANUAL)
        self.assertEqual(updated.sources["tags"], SOURCE_MANUAL)
        self.assertEqual(updated.sources["notes"], SOURCE_MANUAL)
        self.assertEqual(updated.sources["owner"], SOURCE_MANUAL)
        self.assertEqual(updated.sources["custom_fields"], SOURCE_MANUAL)
        self.assertEqual(updated.sources["aliases"], SOURCE_MANUAL)
        self.assertEqual(updated.sources["status"], SOURCE_MANUAL)

        manifest_text = (folder / MANIFEST_NAME).read_text(encoding="utf-8")
        self.assertIn("Calibration run", manifest_text)
        self.assertNotIn("files", manifest_text)
        self.assertNotIn("file_count", manifest_text)
        self.assertNotIn("total_size", manifest_text)
        loaded = read_manifest(folder)
        assert loaded is not None
        self.assertEqual(loaded.custom_fields, {"temperature": "300 K"})

        (folder / "added.csv").write_text("x\n1\n", encoding="utf-8")
        summary = self.catalog.scan_all()
        self.assertEqual(summary.errors, [])
        rescanned = self.catalog.get_experiment(exp_id)
        assert rescanned is not None
        self.assertEqual(rescanned.title, "Calibration run")
        self.assertEqual(rescanned.tags, ("calibration", "low-temp"))
        self.assertEqual(rescanned.notes, "Checked by hand")
        self.assertEqual(rescanned.aliases, ("cal-run", "old-cal"))
        self.assertEqual(rescanned.sources["title"], SOURCE_MANUAL)
        self.assertEqual(rescanned.sources["tags"], SOURCE_MANUAL)
        self.assertEqual(rescanned.file_count, 2)

        cleared = self.catalog.update_experiment(exp_id, {"title": "", "tags": []})
        self.assertEqual(cleared.title, "exp")
        self.assertEqual(cleared.tags, ())
        self.assertEqual(cleared.sources["title"], SOURCE_INFERRED)
        self.assertNotIn("title:", (folder / MANIFEST_NAME).read_text(encoding="utf-8"))

    def test_external_manifest_change_reloads_with_manifest_provenance(self) -> None:
        folder = self.root / "exp"
        folder.mkdir()
        self.catalog.scan_all()
        exp_id = next(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "exp"
        )
        self.catalog.update_experiment(exp_id, {"title": "Edited in app"})
        manifest = read_manifest(folder)
        assert manifest is not None
        manifest.title = "Edited outside"
        write_manifest(folder, manifest)
        self.catalog.scan_all()
        experiment = self.catalog.get_experiment(exp_id)
        assert experiment is not None
        self.assertEqual(experiment.title, "Edited outside")
        self.assertEqual(experiment.sources["title"], SOURCE_MANIFEST)

    def test_update_rejects_unknown_fields_and_conflicting_aliases(self) -> None:
        folder_a = self.root / "a"
        folder_b = self.root / "b"
        folder_a.mkdir()
        folder_b.mkdir()
        self.catalog.scan_all()
        id_a = next(
            res.experiment.id for res in self.catalog.search() if res.experiment.folder_name == "a"
        )
        id_b = next(
            res.experiment.id for res in self.catalog.search() if res.experiment.folder_name == "b"
        )
        with self.assertRaises(CatalogError):
            self.catalog.update_experiment(id_a, {"id": "nope"})
        with self.assertRaises(CatalogError):
            self.catalog.update_experiment(id_b, {"aliases": [id_a]})
        with self.assertRaises(CatalogError):
            self.catalog.update_experiment("missing-id", {"title": "x"})


class MoveRebuildRemoveTests(CatalogTestCase):
    def test_moving_folder_keeps_stable_id_and_exact_search(self) -> None:
        folder = self.root / "exp"
        folder.mkdir()
        (folder / "data.csv").write_text("a\n1\n", encoding="utf-8")
        self.catalog.scan_all()
        exp_id = next(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "exp"
        )
        self.catalog.update_experiment(exp_id, {"title": "Movable run", "aliases": ["move-alias"]})
        moved = self.root / "renamed-exp"
        shutil.move(str(folder), str(moved))
        summary = self.catalog.scan_all()
        self.assertEqual(summary.errors, [])
        experiment = self.catalog.get_experiment(exp_id)
        self.assertIsNotNone(experiment)
        assert experiment is not None
        self.assertEqual(experiment.abs_path, str(moved.resolve()))
        self.assertEqual(experiment.title, "Movable run")
        self.assertEqual(experiment.sources["title"], SOURCE_MANUAL)
        matches = self.catalog.search(exp_id)
        self.assertEqual([res.experiment.id for res in matches], [exp_id])
        alias_matches = self.catalog.search("move-alias")
        self.assertEqual([res.experiment.id for res in alias_matches], [exp_id])
        self.assertEqual(alias_matches[0].match_field, "alias")
        self.assertEqual(len(self.catalog.search()), 2)

    def test_rebuild_index_from_config_and_manifests(self) -> None:
        folder = self.root / "exp"
        folder.mkdir()
        (folder / "data.csv").write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
        self.catalog.scan_all()
        exp_id = next(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "exp"
        )
        self.catalog.update_experiment(exp_id, {"title": "Keep me", "tags": ["persisted"]})

        summary = self.catalog.rebuild_index()
        self.assertEqual(summary.errors, [])
        rebuilt = self.catalog.get_experiment(exp_id)
        assert rebuilt is not None
        self.assertEqual(rebuilt.title, "Keep me")
        self.assertEqual(rebuilt.tags, ("persisted",))
        self.assertEqual(rebuilt.file_count, 1)
        self.assertEqual(rebuilt.sources["title"], SOURCE_MANIFEST)

        # Deleting the SQLite index entirely still allows a rebuild from config + manifests.
        for suffix in ("", "-wal", "-shm"):
            candidate = Path(str(self.catalog.db_path) + suffix)
            candidate.unlink(missing_ok=True)
        fresh = Catalog(self.home)
        self.assertEqual([root.path for root in fresh.list_roots()], [str(self.root.resolve())])
        fresh.scan_all()
        rebuilt_again = fresh.get_experiment(exp_id)
        assert rebuilt_again is not None
        self.assertEqual(rebuilt_again.title, "Keep me")
        self.assertEqual([r.experiment.id for r in fresh.search("keep me")], [exp_id])

    def test_remove_experiment_is_non_destructive_and_survives_rescan(self) -> None:
        folder = self.root / "exp"
        folder.mkdir()
        data = folder / "data.csv"
        data.write_text("a\n1\n", encoding="utf-8")
        self.catalog.scan_all()
        exp_id = next(
            res.experiment.id
            for res in self.catalog.search()
            if res.experiment.folder_name == "exp"
        )
        manifest_path = folder / MANIFEST_NAME
        manifest_before = manifest_path.read_bytes()
        self.catalog.remove_experiment(exp_id)
        self.assertIsNone(self.catalog.get_experiment(exp_id))
        self.assertTrue(data.is_file())
        self.assertEqual(data.read_text(encoding="utf-8"), "a\n1\n")
        self.assertEqual(manifest_path.read_bytes(), manifest_before)

        self.catalog.scan_all()
        self.assertFalse(any(res.experiment.id == exp_id for res in self.catalog.search()))
        self.assertEqual([r.experiment.folder_name for r in self.catalog.search()], ["StudyData"])

        # Re-adding the root clears the ignore marker and imports it again with the same ID.
        self.catalog.add_root(self.root, project="TEST")
        self.catalog.scan_all()
        self.assertIsNotNone(self.catalog.get_experiment(exp_id))

    def test_remove_root_removes_index_records_only(self) -> None:
        folder = self.root / "exp"
        folder.mkdir()
        data = folder / "data.csv"
        data.write_text("a\n1\n", encoding="utf-8")
        self.catalog.scan_all()
        self.assertGreater(len(self.catalog.search()), 1)
        self.assertTrue(self.catalog.remove_root(self.root))
        self.assertEqual(self.catalog.list_roots(), [])
        self.assertEqual(self.catalog.search(), [])
        self.assertTrue(data.is_file())
        self.assertTrue((folder / MANIFEST_NAME).is_file())

    def test_unavailable_root_preserves_index(self) -> None:
        (self.root / "experiment").mkdir()
        self.catalog.scan_all()
        before = {result.experiment.id for result in self.catalog.search()}
        self.root.rename(self.base / "offline")
        summary = self.catalog.scan_all()
        self.assertTrue(summary.errors)
        self.assertEqual(summary.removed, 0)
        self.assertEqual({result.experiment.id for result in self.catalog.search()}, before)

    def test_skipped_housekeeping_folders_and_symlink_dirs(self) -> None:
        (self.root / ".git").mkdir()
        (self.root / "real").mkdir()
        link = self.root / "link"
        with contextlib.suppress(OSError):
            link.symlink_to(self.root / "real", target_is_directory=True)
        folders = discover_folders(self.root)
        names = {folder.name for folder in folders}
        self.assertNotIn(".git", names)
        self.assertNotIn("link", names)
        self.assertIn("real", names)

    def test_scan_progress_and_cancellation(self) -> None:
        for index in range(4):
            (self.root / f"exp{index}").mkdir()
        events: list[ScanProgress] = []
        summary = self.catalog.scan_all(progress=events.append)
        self.assertFalse(summary.cancelled)
        self.assertTrue(events)
        self.assertEqual(events[-1].done, events[-1].total)
        self.assertEqual(summary.folders_scanned, 5)

        import threading

        cancel = threading.Event()
        cancel.set()
        cancelled = self.catalog.scan_all(cancel_event=cancel)
        self.assertTrue(cancelled.cancelled)
        self.assertEqual(cancelled.folders_scanned, 0)

    def test_config_contains_roots_and_ignored_paths(self) -> None:
        config = json.loads((self.home / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["roots"][0]["path"], str(self.root.resolve()))
        self.assertEqual(config["ignored"], [])


if __name__ == "__main__":
    unittest.main()
