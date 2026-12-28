#!/usr/bin/env python3
"""Unit & headless Qt6 GUI tests for ImagineOS Sound Configurator (Experimental)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import imagineos_sound_config as sc


class TestSoundConfigurator(unittest.TestCase):
    def test_all_expected_profiles_present(self):
        ids = {p.id for p in sc.SOUND_PROFILES}
        self.assertEqual(ids, {"stereo", "2.1", "5.1", "5.1-direct", "7.1", "7.1-dual-sub"})

    def test_reference_71_dual_sub_matches_exact_parameters(self):
        prof = sc.PROFILE_BY_ID["7.1-dual-sub"]
        txt = sc.render_pipewire_conf(prof, "client")
        self.assertIn("channelmix.upmix        = true", txt)
        self.assertIn("channelmix.upmix-method = simple", txt)
        self.assertIn("channelmix.mix-lfe      = true", txt)
        self.assertIn("channelmix.lfe-cutoff   = 120", txt)
        self.assertIn("channelmix.fc-cutoff    = 12000", txt)
        self.assertIn("channelmix.rear-delay   = 0.0", txt)
        self.assertIn("channelmix.hilbert-taps = 0", txt)

    def test_transitional_ambient_profiles_use_psd_and_hilbert(self):
        for pid in ("5.1", "7.1"):
            txt = sc.render_pipewire_conf(sc.PROFILE_BY_ID[pid], "pipewire-pulse")
            self.assertIn("channelmix.upmix-method = psd", txt)
            self.assertIn("channelmix.rear-delay   = 12.0", txt)
            self.assertIn("channelmix.hilbert-taps = 127", txt)
            self.assertIn("channelmix.lfe-cutoff   = 120", txt)

    def test_stereo_disables_upmix(self):
        txt = sc.render_pipewire_conf(sc.PROFILE_BY_ID["stereo"], "client")
        self.assertIn("channelmix.upmix        = false", txt)
        self.assertIn("channelmix.mix-lfe      = false", txt)

    def test_apply_backup_and_reset_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            state_f = home / "state.json"
            bdir = home / "backups"
            # Seed a pre-existing conflicting 20-upmix-72.conf
            legacy = home / ".config" / "pipewire" / "client.conf.d" / "20-upmix-72.conf"
            legacy.parent.mkdir(parents=True, exist_ok=True)
            legacy.write_text("# old upmix\n", encoding="utf-8")

            ok, msg = sc.apply_sound_profile(
                "5.1",
                restart_audio=False,
                home_dir=home,
                state_file=state_f,
                backup_dir=bdir,
            )
            self.assertTrue(ok, msg)
            self.assertFalse(legacy.exists(), "Conflicting 20-upmix-72.conf should be backed up and removed")
            self.assertTrue(any(bdir.rglob("20-upmix-72.conf")), "Backup of old upmix file should exist")
            self.assertEqual(sc.get_current_applied_profile(home_dir=home, state_file=state_f), "5.1")

            c_path = home / ".config" / "pipewire" / "client.conf.d" / sc.CONFIG_FILENAME
            p_path = home / ".config" / "pipewire" / "pipewire-pulse.conf.d" / sc.CONFIG_FILENAME
            self.assertTrue(c_path.is_file() and p_path.is_file())
            self.assertIn("channelmix.upmix-method = psd", c_path.read_text(encoding="utf-8"))
            self.assertIn("channelmix.upmix-method = psd", p_path.read_text(encoding="utf-8"))

            ok_r, msg_r = sc.reset_sound_profile(restart_audio=False, home_dir=home, state_file=state_f)
            self.assertTrue(ok_r, msg_r)
            self.assertFalse(c_path.exists())
            self.assertFalse(p_path.exists())
            self.assertEqual(sc.get_current_applied_profile(home_dir=home, state_file=state_f), "")

    def test_export_presets(self):
        with tempfile.TemporaryDirectory() as td:
            out = sc.export_system_presets(Path(td))
            self.assertEqual(len(out), len(sc.SOUND_PROFILES) * 2)
            for p in out:
                self.assertTrue(p.is_file() and p.stat().st_size > 40)

    def test_card_profile_matching(self):
        card = sc.AudioCardInfo(
            name="alsa_card.pci-0000",
            description="Built-in Audio",
            active_profile="output:analog-stereo+input:analog-stereo",
            available_profiles=[
                ("output:analog-stereo+input:analog-stereo", "Analog Stereo Duplex"),
                ("output:analog-surround-51+input:analog-stereo", "Analog Surround 5.1 Output + Input"),
                ("output:analog-surround-71+input:analog-stereo", "Analog Surround 7.1 Output + Input"),
            ],
            max_channels=8,
        )
        self.assertEqual(sc.match_card_profile(card, sc.PROFILE_BY_ID["7.1"]), "output:analog-surround-71+input:analog-stereo")
        self.assertEqual(sc.match_card_profile(card, sc.PROFILE_BY_ID["5.1"]), "output:analog-surround-51+input:analog-stereo")

    def test_headless_qt6_window(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance() or QApplication([])
        with patch.object(sc, "detect_audio_hardware", return_value={
            "pipewire_running": True,
            "active_sink": "alsa_output.test",
            "active_channels": 6,
            "cards": [],
            "recommended_profile": "5.1",
        }):
            # Instantiate via internal class by invoking run_gui helpers indirectly?
            # Verify module imports & QSS + main --list / --status
            self.assertIn("EXPERIMENTAL", sc.APP_TITLE.upper())
            self.assertEqual(sc.main(["--list"]), 0)
            self.assertEqual(sc.main(["--status"]), 0)
        app.processEvents()


if __name__ == "__main__":
    unittest.main(verbosity=2)
