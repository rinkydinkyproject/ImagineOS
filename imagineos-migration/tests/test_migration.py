"""Comprehensive unit & headless Qt6 GUI tests for ImagineOS Phases 1 & 2."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from imagineos_migrate import convert_opensuse, kde_app_migrator


class TestOpenSUSEConverter(unittest.TestCase):
    def test_flavor_classification_and_preflight_rules(self):
        # 1. openSUSE Leap 15.6 -> Rolling with Leap ABI warning & repo archiving
        with tempfile.TemporaryDirectory() as td:
            rdir = Path(td)
            (rdir / "repo-oss.repo").write_text(
                "[repo-oss]\nname=Main Repo\nenabled=1\nbaseurl=http://download.opensuse.org/distribution/leap/15.6/repo/oss/\n",
                encoding="utf-8",
            )
            env = convert_opensuse.detect_opensuse_environment(
                os_release_override={"ID": "opensuse-leap", "PRETTY_NAME": "openSUSE Leap 15.6", "VERSION_ID": "15.6"},
                repos_dir_override=rdir,
                is_immutable_override=False,
                root_fs_override="btrfs",
                free_gb_override=35.0,
            )
            self.assertTrue(env.is_opensuse_family)
            self.assertEqual(env.flavor, "leap")
            self.assertEqual(env.target_edition, "rolling")
            self.assertIn("repo-oss", env.conflicting_repos)

            plan = convert_opensuse.build_conversion_plan(env, mode="full", apply_theme_to_user=False, enable_selinux=False)
            self.assertTrue(plan.can_proceed)
            check_ids = {c.id: c.status for c in plan.checks}
            self.assertEqual(check_ids["leap_jump"], "WARN")
            self.assertEqual(check_ids["repos"], "WARN")
            script = convert_opensuse.generate_conversion_script(plan, target_user="alice")
            self.assertIn("--allow-vendor-change --allow-downgrade", script)
            self.assertIn("--force-resolution", script)
            self.assertIn("imagineos-chameleon", script)
            self.assertIn("grub2-branding-upstream", script)
            self.assertIn("download.nvidia.com/opensuse/tumbleweed", script)

    def test_tumbleweed_immutable_and_non_opensuse_blocking(self):
        # Tumbleweed -> Slowroll downgrade warning
        tw = convert_opensuse.detect_opensuse_environment(
            os_release_override={"ID": "opensuse-tumbleweed", "PRETTY_NAME": "openSUSE Tumbleweed"},
            repos_dir_override=Path("/nonexistent"),
            is_immutable_override=False,
            root_fs_override="btrfs",
            free_gb_override=20.0,
        )
        p_tw = convert_opensuse.build_conversion_plan(tw)
        self.assertTrue(p_tw.can_proceed)
        self.assertTrue(any(c.id == "tw_downgrade" for c in p_tw.checks))

        # Kalpa / MicroOS -> Immutable transactional-update path
        kalpa = convert_opensuse.detect_opensuse_environment(
            os_release_override={"ID": "opensuse-kalpa", "PRETTY_NAME": "openSUSE Kalpa"},
            repos_dir_override=Path("/nonexistent"),
            is_immutable_override=True,
            root_fs_override="btrfs",
            free_gb_override=20.0,
        )
        self.assertEqual(kalpa.target_edition, "immutable")
        p_kalpa = convert_opensuse.build_conversion_plan(kalpa, mode="core")
        sc_kalpa = convert_opensuse.generate_conversion_script(p_kalpa)
        self.assertIn("IS_IMMUTABLE=1", sc_kalpa)
        self.assertIn("transactional-update --non-interactive dup", sc_kalpa)

        # Arch / CachyOS -> BLOCKED for in-place conversion (must use Phase 2 migrator)
        arch = convert_opensuse.detect_opensuse_environment(
            os_release_override={"ID": "cachyos", "ID_LIKE": "arch", "PRETTY_NAME": "CachyOS Linux"},
            repos_dir_override=Path("/nonexistent"),
            is_immutable_override=False,
            root_fs_override="btrfs",
            free_gb_override=80.0,
        )
        p_arch = convert_opensuse.build_conversion_plan(arch)
        self.assertFalse(p_arch.can_proceed)
        self.assertTrue(any(c.id == "distro" and c.status == "BLOCK" for c in p_arch.checks))


class TestKDEAndAppDataMigrator(unittest.TestCase):
    def test_export_import_bridge_quarantine_rewrite_and_undo(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            old_home = root / "home" / "oldalice"
            new_home = root / "home" / "newbob"
            old_home.mkdir(parents=True)
            new_home.mkdir(parents=True)

            # Seed source KDE configs (with hardcoded /home/oldalice + X11 kwinrc keys)
            (old_home / ".config").mkdir(parents=True)
            (old_home / ".config" / "kdeglobals").write_text(
                f"[General]\nColorScheme=Catppuccin\nWall={old_home}/Pictures/bg.png\n", encoding="utf-8"
            )
            (old_home / ".config" / "kwinrc").write_text(
                "[Compositing]\nBackend=OpenGL\nGLCore=true\nAnimationSpeed=2\n", encoding="utf-8"
            )
            # Seed Plasma 5 (incompatible) & Plasma 6 (compatible) plasmoids
            p5 = old_home / ".local" / "share" / "plasma" / "plasmoids" / "org.legacy.widget5"
            p5.mkdir(parents=True)
            (p5 / "metadata.desktop").write_text("[Desktop Entry]\nName=Old5\n", encoding="utf-8")
            p6 = old_home / ".local" / "share" / "plasma" / "plasmoids" / "org.modern.widget6"
            p6.mkdir(parents=True)
            (p6 / "metadata.json").write_text(
                json.dumps({"X-Plasma-API-Minimum-Version": "6.0", "KPlugin": {"Name": "Modern6"}}),
                encoding="utf-8",
            )

            # Seed Native app data (OBS Studio -> mapped to Flatpak com.obsproject.Studio + cache exclusion!)
            obs_cfg = old_home / ".config" / "obs-studio"
            (obs_cfg / "basic").mkdir(parents=True)
            (obs_cfg / "basic" / "scenes.json").write_text('{"scene": "Main"}', encoding="utf-8")
            (obs_cfg / "GPUCache").mkdir(parents=True)
            (obs_cfg / "GPUCache" / "huge.bin").write_bytes(b"X" * 4096)

            # Seed SSH key (verify permission tightening!)
            (old_home / ".ssh").mkdir()
            (old_home / ".ssh" / "id_ed25519").write_text("PRIVATE-KEY", encoding="utf-8")
            (old_home / ".ssh" / "id_ed25519.pub").write_text("PUBLIC-KEY", encoding="utf-8")

            # Seed Flatpak saved data (config/data included, cache excluded!)
            fp_dir = old_home / ".var" / "app" / "org.gimp.GIMP"
            (fp_dir / "config" / "GIMP").mkdir(parents=True)
            (fp_dir / "config" / "GIMP" / "gimprc").write_text("(theme dark)\n", encoding="utf-8")
            (fp_dir / "cache").mkdir(parents=True)
            (fp_dir / "cache" / "junk.tmp").write_bytes(b"JUNK")

            # Seed AppImage binary + desktop launcher + registry
            (old_home / "Applications").mkdir()
            (old_home / "Applications" / "MyTool.AppImage").write_bytes(b"ELF-FAKE-AI")
            (old_home / ".config" / "imagineos").mkdir(parents=True)
            (old_home / ".config" / "imagineos" / "appimages.json").write_text(
                json.dumps({"apps": {"mytool": {"name": "MyTool", "file_path": f"{old_home}/Applications/MyTool.AppImage"}}}),
                encoding="utf-8",
            )
            (old_home / ".local" / "share" / "applications").mkdir(parents=True)
            (old_home / ".local" / "share" / "applications" / "mytool.desktop").write_text(
                f"[Desktop Entry]\nName=MyTool\nExec={old_home}/Applications/MyTool.AppImage\n",
                encoding="utf-8",
            )

            # Pre-existing ImagineOS config on target to verify 1-click Undo!
            (new_home / ".config").mkdir(parents=True)
            (new_home / ".config" / "kdeglobals").write_text("[General]\nColorScheme=ImagineOSPurple\n", encoding="utf-8")

            bundle = root / "alice-migration.tar.gz"
            exp = kde_app_migrator.export_migration_bundle(
                bundle,
                home_dir=old_home,
                include_kde=True,
                include_native_app_data=True,
                include_flatpak_data=True,
                include_appimage_binaries=True,
                native_pkgs_override=["obs-studio", "vlc"],
            )
            self.assertTrue(bundle.is_file())
            self.assertEqual(exp["manifest"]["plasmoids_compatible"], ["org.modern.widget6"])
            self.assertEqual(len(exp["manifest"]["plasmoids_quarantined"]), 1)

            imp = kde_app_migrator.import_migration_bundle(
                bundle,
                target_home=new_home,
                import_kde=True,
                import_native_app_data=True,
                import_flatpak_data=True,
                import_appimages=True,
                bridge_native_to_flatpak=True,
                run_restorecon=False,
            )

            # Verify username path rewriting + kwinrc sanitization + Plasma 5 quarantine
            new_kdeg = (new_home / ".config" / "kdeglobals").read_text(encoding="utf-8")
            self.assertIn(f"{new_home}/Pictures/bg.png", new_kdeg)
            self.assertNotIn("oldalice", new_kdeg)
            new_kwin = (new_home / ".config" / "kwinrc").read_text(encoding="utf-8")
            self.assertNotIn("Backend=OpenGL", new_kwin)
            self.assertIn("AnimationSpeed=2", new_kwin)
            self.assertTrue((new_home / ".local/share/plasma/plasmoids/org.modern.widget6/metadata.json").is_file())
            self.assertFalse((new_home / ".local/share/plasma/plasmoids/org.legacy.widget5").exists())

            # Verify Native app data restored, GPUCache excluded, AND bridged to Flatpak sandbox!
            self.assertTrue((new_home / ".config/obs-studio/basic/scenes.json").is_file())
            self.assertFalse((new_home / ".config/obs-studio/GPUCache").exists())
            self.assertTrue(
                (new_home / ".var/app/com.obsproject.Studio/config/obs-studio/basic/scenes.json").is_file()
            )
            self.assertTrue(any("OBS Studio" in b for b in imp["restored"]["bridged"]))

            # Verify Flatpak data restored (without cache)
            self.assertTrue((new_home / ".var/app/org.gimp.GIMP/config/GIMP/gimprc").is_file())
            self.assertFalse((new_home / ".var/app/org.gimp.GIMP/cache").exists())

            # Verify AppImage binary + path-rewritten desktop launcher
            self.assertTrue((new_home / "Applications/MyTool.AppImage").is_file())
            desk_txt = (new_home / ".local/share/applications/mytool.desktop").read_text(encoding="utf-8")
            self.assertIn(f"Exec={new_home}/Applications/MyTool.AppImage", desk_txt)

            # Verify SSH key permissions tightened
            self.assertEqual((new_home / ".ssh/id_ed25519").stat().st_mode & 0o777, 0o600)

            # Verify 1-click Undo restores original ImagineOS kdeglobals!
            ok_u, _msg_u = kde_app_migrator.undo_last_kde_import(target_home=new_home)
            self.assertTrue(ok_u)
            self.assertIn("ImagineOSPurple", (new_home / ".config/kdeglobals").read_text(encoding="utf-8"))

    def test_tar_containment_blocks_escape_paths(self):
        import io
        import tarfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            home = root / "home_target"
            home.mkdir()
            bundle = root / "crafted.tar.gz"
            with tarfile.open(bundle, "w:gz") as tf:
                mf = json.dumps({"source_home": "/home/old"}).encode()
                ti_m = tarfile.TarInfo("manifest.json")
                ti_m.size = len(mf)
                tf.addfile(ti_m, io.BytesIO(mf))

                evil = b"pwned"
                ti_e = tarfile.TarInfo("appdata//tmp/should-not-escape")
                ti_e.size = len(evil)
                tf.addfile(ti_e, io.BytesIO(evil))

            kde_app_migrator.import_migration_bundle(
                bundle, target_home=home, run_restorecon=False
            )
            self.assertFalse(Path("/tmp/should-not-escape").exists())
            self.assertTrue((home / "tmp" / "should-not-escape").is_file())

    def test_qt6_migration_gui_headless(self):
        from PyQt6.QtWidgets import QApplication
        from imagineos_migrate.gui import MigrationMainWindow

        app = QApplication.instance() or QApplication([])
        win = MigrationMainWindow(initial_tab=0)
        self.assertEqual(win.tabs.count(), 3)
        self.assertGreaterEqual(win.preflight_table.rowCount(), 3)
        win.close()


if __name__ == "__main__":
    unittest.main()
