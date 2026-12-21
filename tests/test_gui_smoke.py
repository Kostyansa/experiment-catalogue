from __future__ import annotations

import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from experiment_catalog import Catalog
from experiment_catalog.gui import CatalogApp


class GuiSmokeTests(unittest.TestCase):
    def test_app_lists_and_displays_experiment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root_dir = base / "data"
            folder = root_dir / "exp1"
            folder.mkdir(parents=True)
            (folder / "data.csv").write_text("a,b\n1,2\n3,4\n", encoding="utf-8")
            catalog = Catalog(base / "catalog")
            catalog.add_root(root_dir, project="GUI")
            catalog.scan_all()

            try:
                window = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(f"Tk display unavailable: {exc}")
            try:
                window.withdraw()
                app = CatalogApp(window, catalog)
                window.update()
                children = app.results_tree.get_children()
                self.assertEqual(len(children), 2)
                exp_id = next(
                    res.experiment.id
                    for res in catalog.search()
                    if res.experiment.folder_name == "exp1"
                )
                app._selected_id = exp_id
                app._select_experiment(exp_id)
                app._on_result_selected(None)
                window.update()
                self.assertIn(exp_id, app.detail_title_var.get())
                self.assertGreaterEqual(len(app.meta_tree.get_children()), 10)
                self.assertEqual(len(app.files_tree.get_children()), 1)
                app.search_var.set("diamond")
                app._run_search()
                window.update()
                self.assertEqual(len(app.results_tree.get_children()), 0)
                app._clear_search()
                app._run_search()
                window.update()
                self.assertEqual(len(app.results_tree.get_children()), 2)
            finally:
                window.destroy()


if __name__ == "__main__":
    unittest.main()
