"""Tkinter desktop GUI for the experiment catalog MVP."""

from __future__ import annotations

import queue
import threading
import tkinter as tk
from dataclasses import dataclass
from datetime import datetime
from tkinter import filedialog, messagebox, ttk

from .catalog import Catalog
from .models import (
    SOURCE_LABELS,
    SOURCE_SCAN,
    CatalogError,
    Experiment,
    ScanProgress,
    ScanSummary,
)


@dataclass(frozen=True, slots=True)
class _ProgressEvent:
    progress: ScanProgress


@dataclass(frozen=True, slots=True)
class _DoneEvent:
    summary: ScanSummary


@dataclass(frozen=True, slots=True)
class _ErrorEvent:
    message: str


_ScanEvent = _ProgressEvent | _DoneEvent | _ErrorEvent


def _format_timestamp(value: int) -> str:
    try:
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M")
    except (OSError, OverflowError, ValueError):
        return ""


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    value = size / 1024
    if value < 1024:
        return f"{value:.1f} KB"
    value /= 1024
    if value < 1024:
        return f"{value:.1f} MB"
    return f"{value / 1024:.1f} GB"


def _parse_csv_terms(text: str) -> tuple[str, ...]:
    result: list[str] = []
    seen: set[str] = set()
    for part in text.split(","):
        item = part.strip()
        if item and item.casefold() not in seen:
            seen.add(item.casefold())
            result.append(item)
    return tuple(result)


class CatalogApp:
    """Main application window."""

    def __init__(self, root: tk.Tk, catalog: Catalog) -> None:
        self.root = root
        self.catalog = catalog
        self._iid_to_id: dict[str, str] = {}
        self._selected_id: str | None = None
        self._roots: list[str] = []
        self._scan_active = False
        self._scan_thread: threading.Thread | None = None
        self._scan_queue: queue.Queue[_ScanEvent] = queue.Queue()
        self._search_after_id: str | None = None

        self.root.title("Experiment Catalog")
        self.root.geometry("1280x780")
        self.root.minsize(960, 600)

        self.root_var = tk.StringVar()
        self.search_var = tk.StringVar()
        self.status_var = tk.StringVar(value="Ready")
        self.count_var = tk.StringVar(value="0 experiments")
        self.detail_title_var = tk.StringVar(value="Select an experiment")

        self._build_layout()
        self._bind_shortcuts()
        self._refresh_roots()
        self._run_search()

    # ------------------------------------------------------------------ layout

    def _build_layout(self) -> None:
        top = ttk.Frame(self.root, padding=(8, 8, 8, 4))
        top.pack(fill=tk.X)
        top.columnconfigure(1, weight=1)

        ttk.Label(top, text="Data root:").grid(row=0, column=0, sticky=tk.W, padx=(0, 4))
        self.root_combo = ttk.Combobox(top, state="readonly", textvariable=self.root_var, height=12)
        self.root_combo.grid(row=0, column=1, sticky=tk.EW, padx=(0, 8))

        buttons = [
            ("Add Root…", self._add_root),
            ("Rescan Root", self._rescan_selected_root),
            ("Rescan All", self._rescan_all),
            ("Remove Root", self._remove_selected_root),
            ("Rebuild Index", self._rebuild_index),
        ]
        for offset, (label, command) in enumerate(buttons):
            btn = ttk.Button(top, text=label, command=command)
            btn.grid(row=0, column=2 + offset, padx=(0, 4))

        search_frame = ttk.Frame(self.root, padding=(8, 4))
        search_frame.pack(fill=tk.X)
        search_frame.columnconfigure(1, weight=1)
        ttk.Label(search_frame, text="Search:").grid(row=0, column=0, padx=(0, 4))
        self.search_entry = ttk.Entry(search_frame, textvariable=self.search_var)
        self.search_entry.grid(row=0, column=1, sticky=tk.EW, padx=(0, 6))
        ttk.Button(search_frame, text="Search", command=self._run_search).grid(
            row=0, column=2, padx=(0, 4)
        )
        ttk.Button(search_frame, text="Clear", command=self._clear_search).grid(
            row=0, column=3, padx=(0, 12)
        )
        ttk.Label(search_frame, textvariable=self.count_var).grid(row=0, column=4)
        self.search_var.trace_add("write", self._on_search_changed)

        progress_frame = ttk.Frame(self.root, padding=(8, 2, 8, 4))
        progress_frame.pack(fill=tk.X)
        progress_frame.columnconfigure(0, weight=1)
        self.progress = ttk.Progressbar(progress_frame, mode="determinate", maximum=1)
        self.progress.grid(row=0, column=0, sticky=tk.EW, padx=(0, 8))
        ttk.Label(progress_frame, textvariable=self.status_var, width=52).grid(row=0, column=1)

        paned = ttk.Panedwindow(self.root, orient=tk.HORIZONTAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=8, pady=(0, 8))

        left = ttk.Frame(paned, padding=4)
        paned.add(left, weight=3)
        left.rowconfigure(0, weight=1)
        left.columnconfigure(0, weight=1)
        result_columns = ("id", "title", "date", "path", "context")
        self.results_tree = ttk.Treeview(
            left, columns=result_columns, show="headings", selectmode="browse"
        )
        headings = {
            "id": ("ID", 190),
            "title": ("Title", 180),
            "date": ("Date", 125),
            "path": ("Path", 240),
            "context": ("Match context", 230),
        }
        for column in result_columns:
            text, width = headings[column]
            self.results_tree.heading(column, text=text)
            self.results_tree.column(column, width=width, stretch=column in {"title", "context"})
        y_scroll = ttk.Scrollbar(left, orient=tk.VERTICAL, command=self.results_tree.yview)
        x_scroll = ttk.Scrollbar(left, orient=tk.HORIZONTAL, command=self.results_tree.xview)
        self.results_tree.configure(yscrollcommand=y_scroll.set, xscrollcommand=x_scroll.set)
        self.results_tree.grid(row=0, column=0, sticky="nsew")
        y_scroll.grid(row=0, column=1, sticky="ns")
        x_scroll.grid(row=1, column=0, sticky="ew")
        self.results_tree.bind("<<TreeviewSelect>>", self._on_result_selected)

        right = ttk.Frame(paned, padding=4)
        paned.add(right, weight=2)
        right.columnconfigure(0, weight=1)
        right.rowconfigure(1, weight=2)
        right.rowconfigure(4, weight=3)

        header = ttk.Frame(right)
        header.grid(row=0, column=0, sticky=tk.EW)
        header.columnconfigure(0, weight=1)
        ttk.Label(
            header, textvariable=self.detail_title_var, font=("TkDefaultFont", 11, "bold")
        ).grid(row=0, column=0, sticky=tk.W)
        self.edit_button = ttk.Button(header, text="Edit…", command=self._edit_selected)
        self.edit_button.grid(row=0, column=1, padx=(4, 4))
        self.remove_button = ttk.Button(
            header, text="Remove from Catalog", command=self._remove_selected
        )
        self.remove_button.grid(row=0, column=2)

        ttk.Label(right, text="Metadata and provenance").grid(
            row=1, column=0, sticky=tk.SW, pady=(8, 2)
        )
        meta_frame = ttk.Frame(right)
        meta_frame.grid(row=2, column=0, sticky="nsew")
        meta_frame.columnconfigure(0, weight=1)
        meta_frame.rowconfigure(0, weight=1)
        right.rowconfigure(2, weight=2)
        self.meta_tree = ttk.Treeview(
            meta_frame, columns=("field", "value", "source"), show="headings", height=10
        )
        self.meta_tree.heading("field", text="Field")
        self.meta_tree.heading("value", text="Value")
        self.meta_tree.heading("source", text="Provenance")
        self.meta_tree.column("field", width=130, stretch=False)
        self.meta_tree.column("value", width=360)
        self.meta_tree.column("source", width=170, stretch=False)
        meta_y = ttk.Scrollbar(meta_frame, orient=tk.VERTICAL, command=self.meta_tree.yview)
        meta_x = ttk.Scrollbar(meta_frame, orient=tk.HORIZONTAL, command=self.meta_tree.xview)
        self.meta_tree.configure(yscrollcommand=meta_y.set, xscrollcommand=meta_x.set)
        self.meta_tree.grid(row=0, column=0, sticky="nsew")
        meta_y.grid(row=0, column=1, sticky="ns")
        meta_x.grid(row=1, column=0, sticky="ew")

        ttk.Label(right, text="Files").grid(row=3, column=0, sticky=tk.SW, pady=(8, 2))
        files_frame = ttk.Frame(right)
        files_frame.grid(row=4, column=0, sticky="nsew")
        files_frame.columnconfigure(0, weight=1)
        files_frame.rowconfigure(0, weight=1)
        self.files_tree = ttk.Treeview(
            files_frame,
            columns=("path", "type", "role", "size", "details"),
            show="headings",
            height=8,
        )
        file_headings = {
            "path": ("Relative path", 180),
            "type": ("Type", 60),
            "role": ("Role (inferred)", 100),
            "size": ("Size", 75),
            "details": ("Extracted facts (CSV extractor)", 300),
        }
        for column, (text, width) in file_headings.items():
            self.files_tree.heading(column, text=text)
            self.files_tree.column(column, width=width, stretch=column in {"path", "details"})
        files_y = ttk.Scrollbar(files_frame, orient=tk.VERTICAL, command=self.files_tree.yview)
        files_x = ttk.Scrollbar(files_frame, orient=tk.HORIZONTAL, command=self.files_tree.xview)
        self.files_tree.configure(yscrollcommand=files_y.set, xscrollcommand=files_x.set)
        self.files_tree.grid(row=0, column=0, sticky="nsew")
        files_y.grid(row=0, column=1, sticky="ns")
        files_x.grid(row=1, column=0, sticky="ew")

    def _bind_shortcuts(self) -> None:
        self.search_entry.bind("<Return>", lambda _event: self._run_search())
        self.root.bind("<F5>", lambda _event: self._rescan_all())

    # ------------------------------------------------------------------ roots and scanning

    def _refresh_roots(self) -> None:
        roots = self.catalog.list_roots()
        self._roots = [root.path for root in roots]
        self.root_combo.configure(values=self._roots)
        if self._roots and self.root_var.get() not in self._roots:
            self.root_var.set(self._roots[0])
        elif not self._roots:
            self.root_var.set("")

    def _add_root(self) -> None:
        chosen = filedialog.askdirectory(title="Choose a data root folder")
        if not chosen:
            return
        try:
            root = self.catalog.add_root(chosen)
        except CatalogError as exc:
            messagebox.showerror("Add root failed", str(exc), parent=self.root)
            return
        self._refresh_roots()
        self.root_var.set(root.path)
        self._start_scan(root.path, rebuild=False)

    def _rescan_selected_root(self) -> None:
        path = self.root_var.get()
        if not path:
            messagebox.showinfo("Rescan", "Add a data root first.", parent=self.root)
            return
        self._start_scan(path, rebuild=False)

    def _rescan_all(self) -> None:
        if not self._roots:
            messagebox.showinfo("Rescan", "Add a data root first.", parent=self.root)
            return
        self._start_scan(None, rebuild=False)

    def _remove_selected_root(self) -> None:
        path = self.root_var.get()
        if not path:
            return
        if not messagebox.askyesno(
            "Remove data root",
            "Remove this root from the catalog?\n"
            "Only catalog records are removed; data files and manifests are untouched.",
            parent=self.root,
        ):
            return
        self.catalog.remove_root(path)
        self._selected_id = None
        self._refresh_roots()
        self._clear_details()
        self._run_search()
        self.status_var.set(f"Removed root from catalog: {path}")

    def _rebuild_index(self) -> None:
        if not self._roots:
            messagebox.showinfo("Rebuild index", "Add a data root first.", parent=self.root)
            return
        if not messagebox.askyesno(
            "Rebuild index",
            "Delete the SQLite index and rebuild it by rescanning all roots?",
            parent=self.root,
        ):
            return
        self._start_scan(None, rebuild=True)

    def _start_scan(self, root_path: str | None, rebuild: bool) -> None:
        if self._scan_active:
            messagebox.showinfo(
                "Scan in progress", "Please wait for the current scan to finish.", parent=self.root
            )
            return
        self._scan_active = True
        self._set_busy(True)
        self.progress.configure(mode="indeterminate", maximum=1, value=0)
        self.progress.start(12)
        self.status_var.set("Scanning…")

        def worker() -> None:
            def report(progress: ScanProgress) -> None:
                self._scan_queue.put(_ProgressEvent(progress))

            try:
                if rebuild:
                    summary = self.catalog.rebuild_index(progress=report)
                elif root_path is None:
                    summary = self.catalog.scan_all(progress=report)
                else:
                    summary = self.catalog.scan_root(root_path, progress=report)
                self._scan_queue.put(_DoneEvent(summary))
            except Exception as exc:  # surface errors in the UI instead of losing the thread
                self._scan_queue.put(_ErrorEvent(str(exc)))

        thread = threading.Thread(target=worker, name="catalog-scan", daemon=True)
        self._scan_thread = thread
        thread.start()
        self.root.after(100, self._poll_scan)

    def _poll_scan(self) -> None:
        finished = False
        while True:
            try:
                event = self._scan_queue.get_nowait()
            except queue.Empty:
                break
            if isinstance(event, _ProgressEvent):
                info = event.progress
                if info.total > 0:
                    if str(self.progress.cget("mode")) != "determinate":
                        self.progress.stop()
                        self.progress.configure(mode="determinate")
                    self.progress.configure(maximum=info.total, value=info.done)
                current = info.current
                if len(current) > 60:
                    current = "…" + current[-59:]
                self.status_var.set(f"Scanning {info.done}/{info.total}: {current}")
            elif isinstance(event, _DoneEvent):
                finished = True
                self._finish_scan(event.summary)
            elif isinstance(event, _ErrorEvent):
                finished = True
                self._scan_active = False
                self._scan_thread = None
                self.progress.stop()
                self.progress.configure(mode="determinate", maximum=1, value=0)
                self._set_busy(False)
                self.status_var.set("Scan failed")
                messagebox.showerror("Scan failed", event.message, parent=self.root)
        if not finished and self._scan_active:
            self.root.after(100, self._poll_scan)

    def _finish_scan(self, summary: ScanSummary) -> None:
        self._scan_active = False
        self._scan_thread = None
        self.progress.stop()
        self.progress.configure(mode="determinate", maximum=1, value=1)
        self._set_busy(False)
        state = "cancelled" if summary.cancelled else "complete"
        message = (
            f"Scan {state}: {summary.folders_scanned} folders "
            f"({summary.added} added, {summary.updated} updated, {summary.removed} removed)"
        )
        if summary.errors:
            message += f", {len(summary.errors)} error(s)"
        self.status_var.set(message)
        self._refresh_roots()
        self._run_search()
        if summary.errors:
            shown = "\n".join(summary.errors[:10])
            more = len(summary.errors) - 10
            if more > 0:
                shown += f"\n… and {more} more"
            messagebox.showwarning("Scan completed with errors", shown, parent=self.root)

    def _set_busy(self, busy: bool) -> None:
        state = "disabled" if busy else "normal"
        self.edit_button.configure(state=state)
        self.remove_button.configure(state=state)

    # ------------------------------------------------------------------ search and details

    def _on_search_changed(self, *_args: object) -> None:
        if self._search_after_id is not None:
            self.root.after_cancel(self._search_after_id)
        self._search_after_id = self.root.after(250, self._debounced_search)

    def _debounced_search(self) -> None:
        self._search_after_id = None
        self._run_search()

    def _clear_search(self) -> None:
        self.search_var.set("")

    def _run_search(self) -> None:
        if self._search_after_id is not None:
            self.root.after_cancel(self._search_after_id)
            self._search_after_id = None
        query = self.search_var.get()
        try:
            results = self.catalog.search(query)
        except Exception as exc:
            self.status_var.set(f"Search failed: {exc}")
            return
        self.results_tree.delete(*self.results_tree.get_children())
        self._iid_to_id.clear()
        selected_iid: str | None = None
        for index, result in enumerate(results):
            experiment = result.experiment
            iid = str(index)
            self._iid_to_id[iid] = experiment.id
            self.results_tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    experiment.id,
                    experiment.title,
                    _format_timestamp(experiment.fs_modified_at),
                    experiment.abs_path,
                    result.context,
                ),
            )
            if experiment.id == self._selected_id:
                selected_iid = iid
        self.count_var.set(f"{len(results)} experiment" + ("" if len(results) == 1 else "s"))
        if selected_iid is not None:
            self.results_tree.selection_set(selected_iid)
            self.results_tree.focus(selected_iid)
            self.results_tree.see(selected_iid)

    def _select_experiment(self, experiment_id: str) -> None:
        for iid, exp_id in self._iid_to_id.items():
            if exp_id == experiment_id:
                self.results_tree.selection_set(iid)
                self.results_tree.focus(iid)
                self.results_tree.see(iid)
                return

    def _on_result_selected(self, _event: object) -> None:
        selection = self.results_tree.selection()
        if not selection:
            return
        experiment_id = self._iid_to_id.get(selection[0])
        if experiment_id is None:
            return
        experiment = self.catalog.get_experiment(experiment_id)
        if experiment is None:
            self._clear_details()
            return
        self._selected_id = experiment.id
        self._show_details(experiment)

    def _clear_details(self) -> None:
        self.detail_title_var.set("Select an experiment")
        self.meta_tree.delete(*self.meta_tree.get_children())
        self.files_tree.delete(*self.files_tree.get_children())

    def _show_details(self, experiment: Experiment) -> None:
        self.detail_title_var.set(f"{experiment.id} — {experiment.title}")
        self.meta_tree.delete(*self.meta_tree.get_children())

        def source_label(field: str) -> str:
            return SOURCE_LABELS.get(
                experiment.sources.get(field, SOURCE_SCAN),
                experiment.sources.get(field, SOURCE_SCAN),
            )

        file_types = ", ".join(
            f"{key}: {value}" for key, value in sorted(experiment.file_types.items())
        )
        custom = "; ".join(
            f"{key}={value}" for key, value in sorted(experiment.custom_fields.items())
        )
        metadata_rows = [
            ("ID", experiment.id, source_label("id")),
            ("Title", experiment.title, source_label("title")),
            ("Description", experiment.description, source_label("description")),
            ("Status", experiment.status, source_label("status")),
            ("Tags", ", ".join(experiment.tags), source_label("tags")),
            ("Notes", experiment.notes, source_label("notes")),
            ("Owner", experiment.owner, source_label("owner")),
            ("Aliases", ", ".join(experiment.aliases), source_label("aliases")),
            ("Custom fields", custom, source_label("custom_fields")),
            ("Created (metadata)", experiment.created_at, source_label("created_at")),
            ("Updated (metadata)", experiment.updated_at, source_label("updated_at")),
            ("Folder path", experiment.abs_path, SOURCE_LABELS[SOURCE_SCAN]),
            (
                "Folder modified",
                _format_timestamp(experiment.fs_modified_at),
                SOURCE_LABELS[SOURCE_SCAN],
            ),
            ("File count", str(experiment.file_count), SOURCE_LABELS[SOURCE_SCAN]),
            ("Total size", _format_size(experiment.total_size), SOURCE_LABELS[SOURCE_SCAN]),
            ("File types", file_types, SOURCE_LABELS[SOURCE_SCAN]),
        ]
        for field, value, source in metadata_rows:
            self.meta_tree.insert("", "end", values=(field, value, source))

        self.files_tree.delete(*self.files_tree.get_children())
        try:
            files = self.catalog.list_files(experiment.id)
        except Exception as exc:
            self.status_var.set(f"Cannot load files: {exc}")
            return
        for record in files:
            details = ""
            if record.csv is not None:
                facts = record.csv
                delimiter = "TAB" if facts.delimiter == "\t" else facts.delimiter
                details = (
                    f"CSV extractor: {facts.rows} rows x {facts.columns} cols; "
                    f"delimiter={delimiter!r}; encoding={facts.encoding}; "
                    f"headers: {', '.join(facts.headers)}"
                )
            self.files_tree.insert(
                "",
                "end",
                values=(
                    record.rel_path,
                    record.file_type,
                    record.role,
                    _format_size(record.size),
                    details,
                ),
            )

    # ------------------------------------------------------------------ edit / remove

    def _current_experiment(self) -> Experiment | None:
        if self._selected_id is None:
            messagebox.showinfo("Experiment", "Select an experiment first.", parent=self.root)
            return None
        experiment = self.catalog.get_experiment(self._selected_id)
        if experiment is None:
            messagebox.showwarning(
                "Experiment", "This experiment is no longer in the catalog.", parent=self.root
            )
            return None
        return experiment

    def _edit_selected(self) -> None:
        experiment = self._current_experiment()
        if experiment is None:
            return
        dialog = tk.Toplevel(self.root)
        dialog.title(f"Edit {experiment.id}")
        dialog.geometry("680x560")
        dialog.minsize(560, 460)
        dialog.transient(self.root)
        dialog.grab_set()
        dialog.columnconfigure(1, weight=1)
        dialog.rowconfigure(2, weight=1)
        dialog.rowconfigure(4, weight=1)
        dialog.rowconfigure(9, weight=2)

        title_var = tk.StringVar(value=experiment.title)
        status_var = tk.StringVar(value=experiment.status)
        owner_var = tk.StringVar(value=experiment.owner)
        tags_var = tk.StringVar(value=", ".join(experiment.tags))
        aliases_var = tk.StringVar(value=", ".join(experiment.aliases))

        ttk.Label(dialog, text="Title").grid(row=0, column=0, sticky=tk.W, padx=10, pady=(10, 4))
        ttk.Entry(dialog, textvariable=title_var).grid(
            row=0, column=1, sticky=tk.EW, padx=10, pady=(10, 4)
        )

        ttk.Label(dialog, text="Status").grid(row=1, column=0, sticky=tk.W, padx=10, pady=4)
        status_combo = ttk.Combobox(
            dialog,
            textvariable=status_var,
            values=("draft", "planned", "running", "done", "failed", "archived"),
        )
        status_combo.grid(row=1, column=1, sticky=tk.EW, padx=10, pady=4)
        dialog.rowconfigure(1, weight=0)

        ttk.Label(dialog, text="Description").grid(row=2, column=0, sticky=tk.NW, padx=10, pady=4)
        description_text = tk.Text(dialog, height=3, wrap=tk.WORD)
        description_text.grid(row=2, column=1, sticky="nsew", padx=10, pady=4)
        description_text.insert("1.0", experiment.description)

        ttk.Label(dialog, text="Tags (comma-separated)").grid(
            row=3, column=0, sticky=tk.W, padx=10, pady=4
        )
        ttk.Entry(dialog, textvariable=tags_var).grid(
            row=3, column=1, sticky=tk.EW, padx=10, pady=4
        )

        ttk.Label(dialog, text="Notes").grid(row=4, column=0, sticky=tk.NW, padx=10, pady=4)
        notes_text = tk.Text(dialog, height=4, wrap=tk.WORD)
        notes_text.grid(row=4, column=1, sticky="nsew", padx=10, pady=4)
        notes_text.insert("1.0", experiment.notes)

        ttk.Label(dialog, text="Owner").grid(row=5, column=0, sticky=tk.W, padx=10, pady=4)
        ttk.Entry(dialog, textvariable=owner_var).grid(
            row=5, column=1, sticky=tk.EW, padx=10, pady=4
        )

        ttk.Label(dialog, text="Aliases (comma-separated)").grid(
            row=6, column=0, sticky=tk.W, padx=10, pady=4
        )
        ttk.Entry(dialog, textvariable=aliases_var).grid(
            row=6, column=1, sticky=tk.EW, padx=10, pady=4
        )

        ttk.Label(dialog, text="Custom fields (one key=value per line)").grid(
            row=7, column=0, sticky=tk.NW, padx=10, pady=4
        )
        custom_text = tk.Text(dialog, height=3, wrap=tk.WORD)
        custom_text.grid(row=7, column=1, sticky="nsew", padx=10, pady=4)
        custom_text.insert(
            "1.0",
            "\n".join(f"{key}={value}" for key, value in sorted(experiment.custom_fields.items())),
        )

        button_frame = ttk.Frame(dialog, padding=(10, 4, 10, 10))
        button_frame.grid(row=8, column=0, columnspan=2, sticky=tk.E)
        dialog.rowconfigure(8, weight=0)

        def save() -> None:
            try:
                new_custom: dict[str, str] = {}
                for line_number, raw_line in enumerate(
                    custom_text.get("1.0", tk.END).splitlines(), start=1
                ):
                    line = raw_line.strip()
                    if not line:
                        continue
                    if "=" not in line:
                        raise CatalogError(f"Custom field line {line_number} must be key=value")
                    key, value = line.split("=", 1)
                    key = key.strip()
                    if not key:
                        raise CatalogError(f"Custom field line {line_number} has an empty key")
                    new_custom[key] = value.strip()
                new_values: dict[str, object] = {
                    "title": title_var.get().strip(),
                    "description": description_text.get("1.0", tk.END).strip(),
                    "status": status_var.get().strip(),
                    "tags": _parse_csv_terms(tags_var.get()),
                    "notes": notes_text.get("1.0", tk.END).strip(),
                    "owner": owner_var.get().strip(),
                    "aliases": _parse_csv_terms(aliases_var.get()),
                    "custom_fields": new_custom,
                }
                old_values: dict[str, object] = {
                    "title": experiment.title,
                    "description": experiment.description,
                    "status": experiment.status,
                    "tags": experiment.tags,
                    "notes": experiment.notes,
                    "owner": experiment.owner,
                    "aliases": experiment.aliases,
                    "custom_fields": experiment.custom_fields,
                }
                changes = {
                    key: value for key, value in new_values.items() if value != old_values[key]
                }
                if not changes:
                    dialog.destroy()
                    return
                self.catalog.update_experiment(experiment.id, changes)
            except Exception as exc:
                messagebox.showerror("Edit failed", str(exc), parent=dialog)
                return
            dialog.destroy()
            self._selected_id = experiment.id
            self._run_search()
            self._select_experiment(experiment.id)
            refreshed = self.catalog.get_experiment(experiment.id)
            if refreshed is not None:
                self._show_details(refreshed)
            self.status_var.set(f"Saved metadata for {experiment.id}")

        ttk.Button(button_frame, text="Save", command=save).pack(side=tk.RIGHT, padx=(6, 0))
        ttk.Button(button_frame, text="Cancel", command=dialog.destroy).pack(side=tk.RIGHT)
        dialog.protocol("WM_DELETE_WINDOW", dialog.destroy)
        status_combo.bind("<Return>", lambda _event: save())
        dialog.after(10, lambda: dialog.focus_force())

    def _remove_selected(self) -> None:
        experiment = self._current_experiment()
        if experiment is None:
            return
        if not messagebox.askyesno(
            "Remove from catalog",
            f"Remove {experiment.id} from the catalog?\n"
            "Data files and experiment.yaml sidecar are left untouched. "
            "Rescanning will skip this folder unless the root is re-added.",
            parent=self.root,
        ):
            return
        try:
            self.catalog.remove_experiment(experiment.id)
        except CatalogError as exc:
            messagebox.showerror("Remove failed", str(exc), parent=self.root)
            return
        self._selected_id = None
        self._clear_details()
        self._run_search()
        self.status_var.set(f"Removed from catalog: {experiment.id}")


def main() -> None:
    root = tk.Tk()
    catalog = Catalog()
    CatalogApp(root, catalog)
    root.mainloop()
