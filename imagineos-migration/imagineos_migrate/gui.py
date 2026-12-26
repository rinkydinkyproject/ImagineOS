"""Unified Qt6 GUI for ImagineOS Conversion (openSUSE -> ImagineOS) & Cross-Distro Migration."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from . import __app_name__, __version__
from .convert_opensuse import (
    ConversionPlan,
    build_conversion_plan,
    detect_opensuse_environment,
    execute_opensuse_conversion,
)
from .kde_app_migrator import (
    MIGRATION_MANIFEST_PATH,
    export_migration_bundle,
    format_size,
    import_from_mounted_home,
    import_migration_bundle,
    inspect_migration_bundle,
    reinstall_selected_migrated_apps,
    scan_home_for_migration,
    undo_last_kde_import,
)

IMAGINEOS_QSS = """
QMainWindow, QWidget { background-color: #13111c; color: #e2e8f0; font-family: "Noto Sans", "Inter", sans-serif; font-size: 9.5pt; }
QTabWidget::pane { border: 1px solid #2d2647; border-radius: 10px; background: #191626; padding: 6px; }
QTabBar::tab { background: #1c1830; color: #a6adc8; padding: 9px 18px; margin-right: 4px; border-top-left-radius: 8px; border-top-right-radius: 8px; font-weight: 700; }
QTabBar::tab:selected { background: #7c3aed; color: #ffffff; }
QFrame#Card { background: #1d1930; border: 1px solid #322a52; border-radius: 10px; }
QFrame#Banner { background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #4c1d95, stop:1 #7c3aed); border-radius: 10px; }
QPushButton { background: #292342; border: 1px solid #43386b; color: #f3e8ff; border-radius: 8px; padding: 6px 14px; font-weight: 600; }
QPushButton:hover { background: #3b2f63; border-color: #8b5cf6; }
QPushButton[primary="true"] { background: #7c3aed; border: 1px solid #a855f7; color: #ffffff; font-weight: 700; }
QPushButton[primary="true"]:hover { background: #9333ea; }
QPushButton[danger="true"] { background: #7f1d1d; border: 1px solid #ef4444; color: #fecaca; }
QLineEdit, QPlainTextEdit { background: #141120; border: 1px solid #352d54; border-radius: 6px; padding: 5px 8px; color: #f8fafc; }
QTableWidget { background: #141120; alternate-background-color: #1a162b; border: 1px solid #322a52; border-radius: 8px; gridline-color: #292342; }
QHeaderView::section { background: #221c38; color: #d8b4fe; border: none; padding: 6px; font-weight: 700; }
QProgressBar { background: #1c1830; border: 1px solid #352d54; border-radius: 6px; text-align: center; color: #ffffff; height: 18px; }
QProgressBar::chunk { background: #8b5cf6; border-radius: 5px; }
"""


class TaskWorker(QThread):
    log_line = pyqtSignal(str)
    progress = pyqtSignal(int)
    done = pyqtSignal(bool, str, object)

    def __init__(self, fn):
        super().__init__()
        self.fn = fn

    def run(self):
        try:
            ok, msg, payload = self.fn(self.log_line.emit, self.progress.emit)
            self.done.emit(ok, msg, payload)
        except Exception as exc:
            self.log_line.emit(f"[!] Error: {exc}")
            self.done.emit(False, str(exc), None)


class MigrationMainWindow(QMainWindow):
    def __init__(self, initial_tab: int = 0):
        super().__init__()
        self.setWindowTitle(f"{__app_name__} v{__version__}")
        self.resize(1040, 740)
        self.setMinimumSize(760, 560)
        self.setStyleSheet(IMAGINEOS_QSS)

        self._worker: TaskWorker | None = None
        self._env = detect_opensuse_environment()
        self._plan: ConversionPlan | None = None
        self._export_inv: dict | None = None
        self._import_manifest: dict | None = None

        root = QWidget()
        lay = QVBoxLayout(root)
        lay.setContentsMargins(16, 14, 16, 12)
        lay.setSpacing(10)

        # Header Banner
        banner = QFrame()
        banner.setObjectName("Banner")
        bl = QVBoxLayout(banner)
        bl.setContentsMargins(18, 12, 18, 12)
        bl.setSpacing(3)
        bt = QLabel("ImagineOS Conversion & Cross-Distro Migration Assistant")
        bt.setStyleSheet("font-size: 14pt; font-weight: 800; color: #ffffff; background: transparent; border: none;")
        bl.addWidget(bt)
        bs = QLabel(
            "Convert any openSUSE install in-place to ImagineOS, or seamlessly migrate KDE Plasma settings + Native, Flatpak & AppImage data from any Linux distro."
        )
        bs.setWordWrap(True)
        bs.setStyleSheet("font-size: 9pt; color: #ede9fe; background: transparent; border: none;")
        bl.addWidget(bs)
        lay.addWidget(banner)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_opensuse_tab(), "1. Convert openSUSE → ImagineOS")
        self.tabs.addTab(self._build_export_tab(), "2. Export KDE & App Data (Any Linux)")
        self.tabs.addTab(self._build_import_tab(), "3. Import & Reinstall Apps (ImagineOS)")
        self.tabs.setCurrentIndex(max(0, min(2, initial_tab)))
        lay.addWidget(self.tabs, 1)

        # Progress + Log Footer
        self.progress = QProgressBar()
        self.progress.setValue(0)
        lay.addWidget(self.progress)

        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setFixedHeight(125)
        self.console.setPlaceholderText("Live preflight, conversion & migration logs appear here…")
        lay.addWidget(self.console)

        self.setCentralWidget(root)
        self._refresh_opensuse_plan()
        self._load_saved_reinstall_queue()

    def _log(self, line: str) -> None:
        self.console.appendPlainText(line)

    def _run_task(self, fn, on_done=None):
        if self._worker and self._worker.isRunning():
            QMessageBox.information(self, __app_name__, "Another operation is currently running.")
            return
        self.progress.setRange(0, 0)
        self._worker = TaskWorker(fn)
        self._worker.log_line.connect(self._log)
        self._worker.progress.connect(lambda p: (self.progress.setRange(0, 100), self.progress.setValue(p)))
        def _finish(ok, msg, payload):
            self.progress.setRange(0, 100)
            self.progress.setValue(100 if ok else 0)
            self._log(f"[{'+' if ok else '!'}] {msg}")
            if on_done:
                on_done(ok, msg, payload)
        self._worker.done.connect(_finish)
        self._worker.start()

    # ------------------------------------------------------------------
    # Tab 1: Convert openSUSE -> ImagineOS
    # ------------------------------------------------------------------
    def _build_opensuse_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        top = QFrame()
        top.setObjectName("Card")
        tl = QVBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 10)
        self.conv_env_lbl = QLabel("")
        self.conv_env_lbl.setWordWrap(True)
        self.conv_env_lbl.setStyleSheet("font-size: 9.8pt; font-weight: 700; color: #e9d5ff; border: none; background: transparent;")
        tl.addWidget(self.conv_env_lbl)

        opt_row = QHBoxLayout()
        self.rb_full = QRadioButton("Full ImagineOS (KDE Plasma 6 + Repos + Chameleon + Tools)")
        self.rb_full.setChecked(True)
        self.rb_core = QRadioButton("Core Only (Keep my current desktop, add ImagineOS repos & tools)")
        self.rb_full.toggled.connect(self._refresh_opensuse_plan)
        opt_row.addWidget(self.rb_full)
        opt_row.addWidget(self.rb_core)
        tl.addLayout(opt_row)

        chk_row = QHBoxLayout()
        self.chk_apply_theme = QCheckBox("Apply Custom KDE Plasma Desktop theme to my user (backs up ~/.config first)")
        self.chk_apply_theme.setChecked(False)
        self.chk_apply_theme.toggled.connect(self._refresh_opensuse_plan)
        self.chk_selinux = QCheckBox("Switch AppArmor → SELinux (schedules /.autorelabel on reboot)")
        self.chk_selinux.setChecked(False)
        self.chk_selinux.toggled.connect(self._refresh_opensuse_plan)
        chk_row.addWidget(self.chk_apply_theme)
        chk_row.addWidget(self.chk_selinux)
        tl.addLayout(chk_row)
        lay.addWidget(top)

        self.preflight_table = QTableWidget(0, 3)
        self.preflight_table.setHorizontalHeaderLabels(["Status", "Preflight Check", "Details"])
        self.preflight_table.setAlternatingRowColors(True)
        self.preflight_table.verticalHeader().setVisible(False)
        self.preflight_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        hh = self.preflight_table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.preflight_table, 1)

        btn_row = QHBoxLayout()
        btn_refresh = QPushButton("Re-Check System")
        btn_refresh.clicked.connect(lambda: (setattr(self, "_env", detect_opensuse_environment()), self._refresh_opensuse_plan()))
        btn_dry = QPushButton("Preview Plan (Dry Run)")
        btn_dry.clicked.connect(lambda: self._start_opensuse_conversion(dry_run=True))
        self.btn_convert = QPushButton("Convert This System to ImagineOS")
        self.btn_convert.setProperty("primary", "true")
        self.btn_convert.clicked.connect(lambda: self._start_opensuse_conversion(dry_run=False))
        btn_row.addWidget(btn_refresh)
        btn_row.addWidget(btn_dry)
        btn_row.addStretch()
        btn_row.addWidget(self.btn_convert)
        lay.addLayout(btn_row)
        return w

    def _refresh_opensuse_plan(self):
        mode = "full" if self.rb_full.isChecked() else "core"
        self._plan = build_conversion_plan(
            self._env,
            mode=mode,
            apply_theme_to_user=self.chk_apply_theme.isChecked(),
            enable_selinux=self.chk_selinux.isChecked(),
        )
        self.conv_env_lbl.setText(
            f"Detected OS: {self._env.pretty_name}  ·  Flavor: {self._env.flavor}  ·  "
            f"Target: ImagineOS {self._plan.target_edition.title()}  ·  Root FS: {self._env.root_fs or 'unknown'} ({self._env.free_gb:.1f} GB free)"
        )
        self.preflight_table.setRowCount(0)
        colors = {"PASS": "#86efac", "WARN": "#fde68a", "BLOCK": "#fca5a5"}
        for i, chk in enumerate(self._plan.checks):
            self.preflight_table.insertRow(i)
            st_lbl = QLabel(chk.status)
            st_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            st_lbl.setStyleSheet(f"color: {colors.get(chk.status, '#ffffff')}; font-weight: 800; padding: 2px 8px;")
            self.preflight_table.setCellWidget(i, 0, st_lbl)
            self.preflight_table.setItem(i, 1, QTableWidgetItem(chk.title))
            self.preflight_table.setItem(i, 2, QTableWidgetItem(chk.detail))
        self.btn_convert.setEnabled(self._plan.can_proceed)

    def _start_opensuse_conversion(self, dry_run: bool = False):
        if not self._plan:
            return
        if not dry_run:
            ans = QMessageBox.question(
                self,
                "Confirm In-Place Conversion",
                f"Convert {self._env.pretty_name} to ImagineOS ({self._plan.target_edition.title()})?\n\n"
                f"Backups will be saved to {self._plan.backup_dir}"
                + (" and a Btrfs Snapper rollback snapshot will be created." if (self._env.root_fs == "btrfs" and self._env.has_snapper) else "."),
            )
            if ans != QMessageBox.StandardButton.Yes:
                return

        plan = self._plan
        def _job(log_cb, pct_cb):
            ok, msg = execute_opensuse_conversion(plan, dry_run=dry_run, log_cb=log_cb, pct_cb=pct_cb)
            return ok, msg, None

        self._run_task(_job)

    # ------------------------------------------------------------------
    # Tab 2: Export KDE Settings & App Data (Runs on ANY Linux Distro!)
    # ------------------------------------------------------------------
    def _build_export_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        hdr = QLabel("Export KDE Plasma Settings & Saved Application Data (Native + Flatpak + AppImages)")
        hdr.setStyleSheet("font-size: 10.5pt; font-weight: 700; color: #e9d5ff; border: none; background: transparent;")
        cl.addWidget(hdr)

        self.exp_summary_lbl = QLabel("Click 'Scan My Home Folder' to inspect KDE configs, Native/Flatpak/AppImage app data & sizes.")
        self.exp_summary_lbl.setWordWrap(True)
        self.exp_summary_lbl.setStyleSheet("color: #cbd5e1; border: none; background: transparent;")
        cl.addWidget(self.exp_summary_lbl)

        self.chk_exp_kde = QCheckBox("KDE Plasma Settings, Shortcuts, Konsole, Dolphin & Themes (auto-quarantines Plasma 5 widgets)")
        self.chk_exp_kde.setChecked(True)
        self.chk_exp_native = QCheckBox("Native & AppImage Saved App Data (~/.config/*, ~/.local/share/*, Firefox/Thunderbird/VS Code/SSH — caches excluded)")
        self.chk_exp_native.setChecked(True)
        self.chk_exp_flatpak = QCheckBox("Flatpak App List & Saved Sandboxed Data (~/.var/app/*/config & data — caches excluded)")
        self.chk_exp_flatpak.setChecked(True)
        self.chk_exp_ai_bin = QCheckBox("Also bundle ~/Applications/*.AppImage binaries inside archive (larger bundle, zero re-download)")
        self.chk_exp_ai_bin.setChecked(False)
        for c in (self.chk_exp_kde, self.chk_exp_native, self.chk_exp_flatpak, self.chk_exp_ai_bin):
            cl.addWidget(c)

        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Output Bundle:"))
        self.exp_out_edit = QLineEdit(str(Path.home() / f"imagineos-migration-{os.environ.get('USER', 'user')}.tar.gz"))
        out_row.addWidget(self.exp_out_edit, 1)
        btn_browse = QPushButton("Browse…")
        btn_browse.clicked.connect(self._browse_export_out)
        out_row.addWidget(btn_browse)
        cl.addLayout(out_row)
        lay.addWidget(card)

        self.exp_table = QTableWidget(0, 4)
        self.exp_table.setHorizontalHeaderLabels(["Category", "Application / Data Path", "Data Size", "Notes"])
        self.exp_table.setAlternatingRowColors(True)
        self.exp_table.verticalHeader().setVisible(False)
        self.exp_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        eh = self.exp_table.horizontalHeader()
        eh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        eh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        eh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        eh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.exp_table, 1)

        brow = QHBoxLayout()
        btn_scan = QPushButton("Scan My Home Folder")
        btn_scan.clicked.connect(self._scan_export_home)
        btn_export = QPushButton("Export Migration Bundle")
        btn_export.setProperty("primary", "true")
        btn_export.clicked.connect(self._start_export)
        brow.addWidget(btn_scan)
        brow.addStretch()
        brow.addWidget(btn_export)
        lay.addLayout(brow)
        return w

    def _browse_export_out(self):
        fn, _ = QFileDialog.getSaveFileName(self, "Save ImagineOS Migration Bundle", self.exp_out_edit.text(), "Tar Gzip (*.tar.gz)")
        if fn:
            self.exp_out_edit.setText(fn)

    def _scan_export_home(self):
        def _job(log_cb, _pct):
            inv = scan_home_for_migration(Path.home())
            return True, f"Scanned {inv['source_home']} successfully.", inv

        def _done(ok, _msg, inv):
            if not ok or not inv:
                return
            self._export_inv = inv
            q_cnt = len(inv.get("plasmoids_quarantined") or [])
            q_note = f" · ⚠ {q_cnt} Plasma 5 widget(s) will be quarantined" if q_cnt else ""
            c_warn = f" · Note: Chromium profiles ({', '.join(inv['chromium_profiles'])}) use keyring-encrypted passwords." if inv.get("chromium_profiles") else ""
            self.exp_summary_lbl.setText(
                f"KDE Settings: {format_size(inv['kde_bytes'])}  ·  Native App Data: {format_size(inv['native_data_bytes'])}  ·  "
                f"Flatpak Data ({len(inv['flatpaks'])} apps): {format_size(inv['flatpak_data_bytes'])}  ·  "
                f"AppImages ({len(inv['appimages'])}): {format_size(inv['appimage_bytes'])}  ·  "
                f"Mapped Reinstallable Apps: {len(inv['mapped_apps'])}{q_note}{c_warn}"
            )
            self.exp_table.setRowCount(0)
            rows = []
            for d in sorted(inv["native_app_data"], key=lambda x: -x["size_bytes"])[:40]:
                rows.append(("Native Data", d["rel_path"], format_size(d["size_bytes"]), "Restored ready for first launch"))
            for fp in inv["flatpaks"]:
                rows.append(("Flatpak", f"{fp['name']} ({fp['app_id']})", format_size(fp["data_bytes"]), "App + ~/.var/app config/data"))
            for ai in inv["appimages"]:
                rows.append(("AppImage", ai["name"], format_size(ai["size_bytes"]), ai["repo"] or "~/Applications binary"))
            for r_i, (cat, nm, sz, note) in enumerate(rows):
                self.exp_table.insertRow(r_i)
                self.exp_table.setItem(r_i, 0, QTableWidgetItem(cat))
                self.exp_table.setItem(r_i, 1, QTableWidgetItem(nm))
                self.exp_table.setItem(r_i, 2, QTableWidgetItem(sz))
                self.exp_table.setItem(r_i, 3, QTableWidgetItem(note))

        self._run_task(_job, _done)

    def _start_export(self):
        out_p = Path(self.exp_out_edit.text().strip())
        inc_kde = self.chk_exp_kde.isChecked()
        inc_nat = self.chk_exp_native.isChecked()
        inc_fp = self.chk_exp_flatpak.isChecked()
        inc_ai = self.chk_exp_ai_bin.isChecked()

        def _job(log_cb, _pct):
            res = export_migration_bundle(
                out_p,
                include_kde=inc_kde,
                include_native_app_data=inc_nat,
                include_flatpak_data=inc_fp,
                include_appimage_binaries=inc_ai,
                log_cb=log_cb,
            )
            return True, f"Saved migration bundle to {res['bundle_path']}", res

        self._run_task(_job)

    # ------------------------------------------------------------------
    # Tab 3: Import into ImagineOS & Batch-Reinstall Mapped Apps
    # ------------------------------------------------------------------
    def _build_import_tab(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        card = QFrame()
        card.setObjectName("Card")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        src_row = QHBoxLayout()
        src_row.addWidget(QLabel("Migration Source:"))
        self.imp_src_edit = QLineEdit()
        self.imp_src_edit.setPlaceholderText("Select an exported .tar.gz bundle OR a mounted old Linux /home/<user> folder…")
        src_row.addWidget(self.imp_src_edit, 1)
        btn_bfile = QPushButton("Choose Bundle…")
        btn_bfile.clicked.connect(self._browse_import_bundle)
        btn_bdir = QPushButton("Choose Mounted /home…")
        btn_bdir.clicked.connect(self._browse_import_home)
        src_row.addWidget(btn_bfile)
        src_row.addWidget(btn_bdir)
        cl.addLayout(src_row)

        opts = QHBoxLayout()
        self.chk_imp_kde = QCheckBox("KDE Settings (Plasma 6 safe)")
        self.chk_imp_kde.setChecked(True)
        self.chk_imp_nat = QCheckBox("Native App Data")
        self.chk_imp_nat.setChecked(True)
        self.chk_imp_fp = QCheckBox("Flatpak Saved Data")
        self.chk_imp_fp.setChecked(True)
        self.chk_imp_ai = QCheckBox("AppImages & Launchers")
        self.chk_imp_ai.setChecked(True)
        self.chk_imp_bridge = QCheckBox("Bridge Native Data → Flatpak")
        self.chk_imp_bridge.setChecked(True)
        for c in (self.chk_imp_kde, self.chk_imp_nat, self.chk_imp_fp, self.chk_imp_ai, self.chk_imp_bridge):
            opts.addWidget(c)
        cl.addLayout(opts)

        imp_btns = QHBoxLayout()
        btn_imp_go = QPushButton("Import Settings & App Data (with SELinux restorecon)")
        btn_imp_go.setProperty("primary", "true")
        btn_imp_go.clicked.connect(self._start_import)
        btn_undo = QPushButton("Undo Last KDE Import")
        btn_undo.setProperty("danger", "true")
        btn_undo.clicked.connect(self._undo_import)
        imp_btns.addWidget(btn_imp_go)
        imp_btns.addWidget(btn_undo)
        imp_btns.addStretch()
        cl.addLayout(imp_btns)
        lay.addWidget(card)

        qlbl = QLabel("App Reinstall Queue (Settings & data are already staged — install any apps now or later!)")
        qlbl.setStyleSheet("font-size: 10pt; font-weight: 700; color: #e9d5ff;")
        lay.addWidget(qlbl)

        self.reinstall_table = QTableWidget(0, 4)
        self.reinstall_table.setHorizontalHeaderLabels(["Install", "Application", "ImagineOS Target", "Data Status"])
        self.reinstall_table.setAlternatingRowColors(True)
        self.reinstall_table.verticalHeader().setVisible(False)
        self.reinstall_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        rh = self.reinstall_table.horizontalHeader()
        rh.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        rh.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        rh.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.reinstall_table, 1)

        rrow = QHBoxLayout()
        rrow.addStretch()
        btn_reinst = QPushButton("Reinstall Checked Apps on ImagineOS")
        btn_reinst.setProperty("primary", "true")
        btn_reinst.clicked.connect(self._reinstall_checked)
        rrow.addWidget(btn_reinst)
        lay.addLayout(rrow)
        return w

    def _browse_import_bundle(self):
        fn, _ = QFileDialog.getOpenFileName(self, "Select ImagineOS Migration Bundle", str(Path.home()), "Migration Bundle (*.tar.gz *.tgz)")
        if fn:
            self.imp_src_edit.setText(fn)
            try:
                man = inspect_migration_bundle(Path(fn))
                self._populate_reinstall_queue(man)
                self._log(f"[*] Loaded bundle from {man.get('source_user')} ({(man.get('source_distro') or {}).get('pretty_name', 'Linux')}).")
            except Exception as exc:
                QMessageBox.warning(self, __app_name__, f"Could not inspect bundle: {exc}")

    def _browse_import_home(self):
        dn = QFileDialog.getExistingDirectory(self, "Select Mounted Linux User Home Directory", "/run/media")
        if dn:
            self.imp_src_edit.setText(dn)

    def _load_saved_reinstall_queue(self):
        if MIGRATION_MANIFEST_PATH.is_file():
            try:
                man = json.loads(MIGRATION_MANIFEST_PATH.read_text(encoding="utf-8"))
                self._populate_reinstall_queue(man)
            except Exception:
                pass

    def _populate_reinstall_queue(self, manifest: dict):
        self._import_manifest = manifest
        self.reinstall_table.setRowCount(0)
        rows = []
        seen = set()
        for fp in manifest.get("flatpaks") or []:
            aid = fp.get("app_id", "")
            if aid and aid not in seen:
                seen.add(aid)
                rows.append((fp.get("name", aid), "flatpak", aid, "Flatpak ~/.var/app data staged" if fp.get("has_data") else "Flatpak app"))
        for ma in manifest.get("mapped_apps") or []:
            ref = ma.get("target_ref", "")
            if ref and ref not in seen:
                seen.add(ref)
                rows.append((ma.get("name", ref), ma.get("target_type", "rpm"), ref, "Native/Bridged settings ready on launch"))
        self._queue_items = rows
        for i, (nm, ttype, ref, note) in enumerate(rows):
            self.reinstall_table.insertRow(i)
            chk = QCheckBox()
            chk.setChecked(True)
            self.reinstall_table.setCellWidget(i, 0, chk)
            self.reinstall_table.setItem(i, 1, QTableWidgetItem(nm))
            self.reinstall_table.setItem(i, 2, QTableWidgetItem(f"{ttype.upper()}: {ref}"))
            self.reinstall_table.setItem(i, 3, QTableWidgetItem(note))

    def _start_import(self):
        src = Path(self.imp_src_edit.text().strip())
        if not src.exists():
            QMessageBox.warning(self, __app_name__, "Please select an existing migration bundle (.tar.gz) or mounted /home/<user> folder.")
            return

        ik = self.chk_imp_kde.isChecked()
        in_d = self.chk_imp_nat.isChecked()
        ifp = self.chk_imp_fp.isChecked()
        iai = self.chk_imp_ai.isChecked()
        ibr = self.chk_imp_bridge.isChecked()

        def _job(log_cb, _pct):
            if src.is_dir():
                res = import_from_mounted_home(src, import_kde=ik, import_native_app_data=in_d, import_flatpak_data=ifp, import_appimages=iai, bridge_native_to_flatpak=ibr, log_cb=log_cb)
            else:
                res = import_migration_bundle(src, import_kde=ik, import_native_app_data=in_d, import_flatpak_data=ifp, import_appimages=iai, bridge_native_to_flatpak=ibr, log_cb=log_cb)
            return True, "Settings & application data imported! Log out/in to reload KDE Plasma.", res

        self._run_task(_job, lambda ok, _m, _p: ok and self._load_saved_reinstall_queue())

    def _undo_import(self):
        ok, msg = undo_last_kde_import(log_cb=self._log)
        QMessageBox.information(self, __app_name__, msg)

    def _reinstall_checked(self):
        if not getattr(self, "_queue_items", None):
            return
        chosen = []
        for i, (nm, ttype, ref, _note) in enumerate(self._queue_items):
            w = self.reinstall_table.cellWidget(i, 0)
            if isinstance(w, QCheckBox) and w.isChecked():
                chosen.append({"name": nm, "target_type": ttype, "target_ref": ref})
        if not chosen:
            QMessageBox.information(self, __app_name__, "No apps checked for reinstall.")
            return

        def _job(log_cb, _pct):
            ok_c, fail_c = reinstall_selected_migrated_apps(chosen, log_cb=log_cb)
            return fail_c == 0, f"Reinstalled {ok_c} app(s) ({fail_c} failed) — custom settings & data are ready!", None

        self._run_task(_job)


def launch_gui(initial_tab: int = 0) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    win = MigrationMainWindow(initial_tab=initial_tab)
    win.show()
    return app.exec()
