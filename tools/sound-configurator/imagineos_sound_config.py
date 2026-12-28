#!/usr/bin/env python3
"""ImagineOS Sound Configurator (Experimental) — PipeWire Surround & Upmix Manager.

Provides zero-friction Stereo, 2.1, 5.1, and 7.1 / 7.2 PipeWire surround upmixing
profiles across both native PipeWire apps (`client.conf.d/`) and PulseAudio-API
apps (`pipewire-pulse.conf.d/` — browsers, Discord, Steam, VLC, Lutris, etc.),
with hardware auto-detection, live PipeWire reload, optional fine-tuning, and
built-in speaker channel testing.

True multi-channel sources (native 5.1 / 7.1 movies & games) bypass upmixing
automatically and play discrete.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__version__ = "0.1.0-EXPERIMENTAL"
APP_TITLE = "ImagineOS Sound Configurator (Experimental)"

CONFIG_FILENAME = "20-imagineos-sound.conf"
STATE_DIR = Path(os.path.expanduser("~/.local/state/imagineos-sound"))
STATE_FILE = STATE_DIR / "state.json"
BACKUP_DIR = STATE_DIR / "backups"
SYSTEM_PRESETS_DIR = Path("/usr/share/imagineos/sound-profiles")


@dataclass(frozen=True)
class SoundProfile:
    id: str
    title: str
    short_label: str
    channels: int
    card_profile_hints: tuple[str, ...]
    upmix: bool
    upmix_method: str  # "none" | "psd" | "simple"
    mix_lfe: bool
    lfe_cutoff: int
    fc_cutoff: int
    rear_delay: float
    hilbert_taps: int
    badge: str
    summary: str
    details: str


SOUND_PROFILES: tuple[SoundProfile, ...] = (
    SoundProfile(
        id="stereo",
        title="Stereo (2.0 — Native / Headphones)",
        short_label="2.0 Stereo",
        channels=2,
        card_profile_hints=("analog-stereo", "hdmi-stereo", "iec958-stereo", "pro-audio"),
        upmix=False,
        upmix_method="none",
        mix_lfe=False,
        lfe_cutoff=0,
        fc_cutoff=0,
        rear_delay=0.0,
        hilbert_taps=0,
        badge="Reference · Zero Upmix",
        summary="Clean, bit-transparent 2.0 stereo passthrough with upmixing disabled.",
        details=(
            "Best for headphones, laptops, studio monitors, and 2.0 desktop speakers. "
            "Removes surround upmixing so stereo audio plays unmodified."
        ),
    ),
    SoundProfile(
        id="2.1",
        title="2.1 Stereo + Subwoofer",
        short_label="2.1 + Sub",
        channels=3,
        card_profile_hints=("analog-surround-21", "surround-21", "analog-stereo"),
        upmix=True,
        upmix_method="simple",
        mix_lfe=True,
        lfe_cutoff=120,
        fc_cutoff=12000,
        rear_delay=0.0,
        hilbert_taps=0,
        badge="LFE Crossover · 120 Hz",
        summary="Routes deep bass (<120 Hz) cleanly to your subwoofer while keeping stereo L/R crisp.",
        details=(
            "Enables PipeWire LFE bass management (120 Hz low-pass crossover) with zero rear delay "
            "so desktop 2.1 speaker sets get punchy, phase-aligned subwoofer output on music, videos, and games."
        ),
    ),
    SoundProfile(
        id="5.1",
        title="5.1 Surround — Smooth Ambient Upmix (PSD)",
        short_label="5.1 Ambient",
        channels=6,
        card_profile_hints=("analog-surround-51", "hdmi-surround", "surround-51"),
        upmix=True,
        upmix_method="psd",
        mix_lfe=True,
        lfe_cutoff=120,
        fc_cutoff=12000,
        rear_delay=12.0,
        hilbert_taps=127,
        badge="Recommended 5.1 · Transitional Spatial",
        summary="Natural cinema-style 5.1 upmix with smooth ambient rear transitions & center vocal extraction.",
        details=(
            "Uses PipeWire's PSD spatial decorrelator with a 12 ms Haas rear transition and 127-tap Hilbert "
            "phase filter so stereo music and YouTube wrap smoothly around the room without harsh echo, "
            "while true 5.1 movies and games bypass upmixing automatically and play discrete."
        ),
    ),
    SoundProfile(
        id="5.1-direct",
        title="5.1 Surround — Direct / Phase-Aligned Bass",
        short_label="5.1 Direct",
        channels=6,
        card_profile_hints=("analog-surround-51", "hdmi-surround", "surround-51"),
        upmix=True,
        upmix_method="simple",
        mix_lfe=True,
        lfe_cutoff=120,
        fc_cutoff=12000,
        rear_delay=0.0,
        hilbert_taps=0,
        badge="5.1 Full-Range / Dual-Sub Safe",
        summary="Full-energy 5.1 speaker fill with zero rear delay for phase-aligned low-end bass.",
        details=(
            "Uses 'simple' upmix with 0.0 ms rear delay so full mono low-end stays in phase across "
            "subwoofer and rear speakers (ideal for full-range rears or secondary subs sharing Rear L/R)."
        ),
    ),
    SoundProfile(
        id="7.1",
        title="7.1 Surround — Smooth Ambient Upmix (PSD)",
        short_label="7.1 Ambient",
        channels=8,
        card_profile_hints=("analog-surround-71", "hdmi-surround71", "surround-71", "surround71"),
        upmix=True,
        upmix_method="psd",
        mix_lfe=True,
        lfe_cutoff=120,
        fc_cutoff=12000,
        rear_delay=12.0,
        hilbert_taps=127,
        badge="Recommended 7.1 · Transitional Spatial",
        summary="Immersive 7.1 surround upmix with smooth ambient side/rear transitions & 120 Hz LFE crossover.",
        details=(
            "Uses PSD spatial decorrelation with 12 ms rear transition and 127-tap Hilbert filter for "
            "seamless front-to-side-to-rear surround immersion on stereo sources, while native 5.1 and 7.1 "
            "movies & games remain 100% discrete."
        ),
    ),
    SoundProfile(
        id="7.1-dual-sub",
        title="7.1 / 7.2 Dual-Subwoofer — Phase-Aligned Direct",
        short_label="7.1/7.2 Dual-Sub",
        channels=8,
        card_profile_hints=("analog-surround-71", "hdmi-surround71", "surround-71", "surround71"),
        upmix=True,
        upmix_method="simple",
        mix_lfe=True,
        lfe_cutoff=120,
        fc_cutoff=12000,
        rear_delay=0.0,
        hilbert_taps=0,
        badge="Dual-Subwoofer · Zero Bass Cancellation",
        summary="Tuned for 7.2 setups (Sub #1 on LFE + Sub #2 on Rear L/R) with zero phase cancellation.",
        details=(
            "Preserves full mono low-end bass on Rear L/R ('simple' upmix) and keeps 'rear-delay = 0.0' "
            "so Sub #2 (Rear) and Sub #1 (LFE) stay phase-aligned with zero ~42 Hz comb-filter cancellation. "
            "True 5.1 / 7.1 sources bypass upmixing automatically and play discrete."
        ),
    ),
)

PROFILE_BY_ID: dict[str, SoundProfile] = {p.id: p for p in SOUND_PROFILES}


def render_pipewire_conf(
    profile: SoundProfile,
    target_kind: str = "client",
    overrides: dict[str, Any] | None = None,
) -> str:
    """Render a PipeWire `client.conf.d` or `pipewire-pulse.conf.d` drop-in config."""
    ov = overrides or {}
    upmix = bool(ov.get("upmix", profile.upmix))
    method = str(ov.get("upmix_method", profile.upmix_method))
    mix_lfe = bool(ov.get("mix_lfe", profile.mix_lfe))
    lfe_cut = int(ov.get("lfe_cutoff", profile.lfe_cutoff))
    fc_cut = int(ov.get("fc_cutoff", profile.fc_cutoff))
    rear_delay = float(ov.get("rear_delay", profile.rear_delay))
    hilbert = int(ov.get("hilbert_taps", profile.hilbert_taps))

    scope_desc = (
        "native PipeWire apps & EasyEffects"
        if target_kind == "client"
        else "PulseAudio-API apps (browsers, Discord, Steam, VLC, Lutris, etc.)"
    )
    header = [
        f"# ImagineOS Sound Configurator (Experimental) — Profile: {profile.title} [{profile.id}]",
        f"# Scope: {scope_desc}",
        "# Managed automatically by imagineos-sound-config. True 5.1/7.1 sources play discrete.",
        "",
    ]
    if not upmix or method == "none":
        body = [
            "stream.properties = {",
            "    channelmix.upmix        = false",
            "    channelmix.mix-lfe      = false",
            "}",
            "",
        ]
    else:
        body = [
            "stream.properties = {",
            "    channelmix.upmix        = true",
            f"    channelmix.upmix-method = {method}",
            f"    channelmix.mix-lfe      = {'true' if mix_lfe else 'false'}",
            f"    channelmix.lfe-cutoff   = {lfe_cut}",
            f"    channelmix.fc-cutoff    = {fc_cut}",
            f"    channelmix.rear-delay   = {rear_delay:.1f}",
            f"    channelmix.hilbert-taps = {hilbert}",
            "}",
            "",
        ]
    return "\n".join(header + body)


def export_system_presets(dest_dir: Path) -> list[Path]:
    """Export reusable PipeWire profile templates into `dest_dir` (e.g. /usr/share/imagineos/sound-profiles)."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for p in SOUND_PROFILES:
        for kind in ("client", "pipewire-pulse"):
            fp = dest_dir / f"{p.id}.{kind}.conf"
            fp.write_text(render_pipewire_conf(p, target_kind=kind), encoding="utf-8")
            written.append(fp)
    return written


def _pipewire_config_paths(home_dir: Path | None = None) -> tuple[Path, Path]:
    base = (home_dir or Path(os.path.expanduser("~"))) / ".config" / "pipewire"
    return (
        base / "client.conf.d" / CONFIG_FILENAME,
        base / "pipewire-pulse.conf.d" / CONFIG_FILENAME,
    )


def _run_cmd(cmd: list[str], timeout: int = 8) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except Exception as exc:
        return 1, "", str(exc)


@dataclass
class AudioCardInfo:
    name: str
    description: str
    active_profile: str
    available_profiles: list[tuple[str, str]] = field(default_factory=list)  # (profile_name, human_desc)
    max_channels: int = 2


def detect_audio_hardware() -> dict[str, Any]:
    """Detect PipeWire / PulseAudio cards, active sink channels, and recommended profile."""
    cards: list[AudioCardInfo] = []
    active_sink_name = ""
    active_sink_channels = 2
    pipewire_running = False

    if shutil.which("pactl"):
        rc, out, _ = _run_cmd(["pactl", "info"], timeout=5)
        if rc == 0:
            pipewire_running = "pipewire" in out.lower() or bool(out.strip())
            m = re.search(r"Default Sink:\s*(.+)", out)
            if m:
                active_sink_name = m.group(1).strip()

        # Detect active sink channel count
        rc_s, out_s, _ = _run_cmd(["pactl", "--format=json", "list", "sinks"], timeout=6)
        if rc_s == 0 and out_s.strip():
            try:
                sinks = json.loads(out_s)
                for sk in sinks:
                    if not active_sink_name or sk.get("name") == active_sink_name:
                        ch = int((sk.get("sample_specification") or "").split("ch")[0].split()[-1]) if "ch" in str(sk.get("sample_specification") or "") else 0
                        if not ch and isinstance(sk.get("channel_map"), str):
                            ch = len([c for c in sk["channel_map"].split(",") if c.strip()])
                        if ch > 0:
                            active_sink_channels = max(active_sink_channels, ch)
            except Exception:
                pass

        # Parse audio cards + output profiles
        rc_c, out_c, _ = _run_cmd(["pactl", "--format=json", "list", "cards"], timeout=6)
        if rc_c == 0 and out_c.strip():
            try:
                raw_cards = json.loads(out_c)
                for c in raw_cards:
                    props = c.get("properties") or {}
                    desc = str(
                        props.get("device.description")
                        or props.get("alsa.card_name")
                        or c.get("name")
                        or "Audio Device"
                    )
                    active_prof = str(c.get("active_profile") or "")
                    profs_obj = c.get("profiles") or {}
                    avail: list[tuple[str, str]] = []
                    max_ch = 2
                    for pname, pmeta in profs_obj.items():
                        if not isinstance(pmeta, dict):
                            continue
                        if str(pmeta.get("available", "yes")).lower() == "no":
                            continue
                        if pname == "off" or pname.startswith("input:"):
                            continue
                        pdesc = str(pmeta.get("description") or pname)
                        avail.append((pname, pdesc))
                        low = (pname + " " + pdesc).lower()
                        if "7.1" in low or "surround-71" in low or "surround71" in low:
                            max_ch = max(max_ch, 8)
                        elif "5.1" in low or "surround-51" in low or "hdmi-surround" in low:
                            max_ch = max(max_ch, 6)
                        elif "2.1" in low or "surround-21" in low:
                            max_ch = max(max_ch, 3)
                    if avail:
                        cards.append(
                            AudioCardInfo(
                                name=str(c.get("name") or ""),
                                description=desc,
                                active_profile=active_prof,
                                available_profiles=avail,
                                max_channels=max_ch,
                            )
                        )
            except Exception:
                pass

    # Determine recommended ImagineOS sound profile based on active sink first, then card capability
    best_ch = active_sink_channels
    if best_ch <= 2 and cards:
        # Check if user already selected a surround profile on any card
        for c in cards:
            ap = c.active_profile.lower()
            if "71" in ap:
                best_ch = max(best_ch, 8)
            elif "51" in ap or "hdmi-surround" in ap:
                best_ch = max(best_ch, 6)
            elif "21" in ap:
                best_ch = max(best_ch, 3)

    if best_ch >= 8:
        recommended = "7.1"
    elif best_ch >= 6:
        recommended = "5.1"
    elif best_ch >= 3:
        recommended = "2.1"
    else:
        max_cap = max((c.max_channels for c in cards), default=2)
        if max_cap >= 8:
            recommended = "7.1"
        elif max_cap >= 6:
            recommended = "5.1"
        elif max_cap >= 3:
            recommended = "2.1"
        else:
            recommended = "stereo"

    return {
        "pipewire_running": pipewire_running,
        "active_sink": active_sink_name,
        "active_channels": active_sink_channels,
        "cards": cards,
        "recommended_profile": recommended,
    }


def match_card_profile(card: AudioCardInfo, target: SoundProfile) -> str:
    """Pick the best matching output card profile on `card` for `target`, or '' if none."""
    if not card.available_profiles:
        return ""
    for hint in target.card_profile_hints:
        # Prefer duplex output+input if user currently has an input active
        has_input = "+input:" in card.active_profile
        matches = [pname for pname, _ in card.available_profiles if hint in pname.lower()]
        if not matches:
            continue
        if has_input:
            for m in matches:
                if "+input:" in m:
                    return m
        return matches[0]
    return ""


def load_saved_state(state_file: Path | None = None) -> dict[str, Any]:
    sf = state_file or STATE_FILE
    if sf.is_file():
        try:
            data = json.loads(sf.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_state(data: dict[str, Any], state_file: Path | None = None) -> None:
    sf = state_file or STATE_FILE
    try:
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass


def get_current_applied_profile(home_dir: Path | None = None, state_file: Path | None = None) -> str:
    """Return currently active ImagineOS profile id, or '' if stock/unconfigured."""
    st = load_saved_state(state_file)
    pid = str(st.get("profile_id") or "")
    c_path, p_path = _pipewire_config_paths(home_dir)
    if pid in PROFILE_BY_ID and (c_path.is_file() or p_path.is_file()):
        return pid
    if c_path.is_file():
        txt = c_path.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"\[([a-z0-9.-]+)\]", txt)
        if m and m.group(1) in PROFILE_BY_ID:
            return m.group(1)
    return ""


def _backup_conflicting_upmix_files(home_dir: Path | None = None, backup_dir: Path | None = None) -> list[str]:
    """Back up any older `20-upmix-*.conf` / `20-imagineos-sound.conf` files so only one rule applies."""
    base = (home_dir or Path(os.path.expanduser("~"))) / ".config" / "pipewire"
    bdir = (backup_dir or BACKUP_DIR) / time.strftime("%Y%m%d-%H%M%S")
    moved: list[str] = []
    for sub in ("client.conf.d", "pipewire-pulse.conf.d"):
        d = base / sub
        if not d.is_dir():
            continue
        for fp in sorted(d.glob("20-*.conf")):
            if fp.name == CONFIG_FILENAME or fp.name.startswith("20-upmix"):
                try:
                    dst = bdir / sub / fp.name
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(fp, dst)
                    if fp.name != CONFIG_FILENAME:
                        fp.unlink()
                        moved.append(f"{sub}/{fp.name}")
                except OSError:
                    pass
    return moved


def restart_pipewire_services() -> tuple[bool, str]:
    """Restart user PipeWire & WirePlumber services so new upmix settings apply immediately."""
    if not shutil.which("systemctl"):
        return False, "systemctl not found — log out and back in to reload PipeWire."
    rc, _, err = _run_cmd(["systemctl", "--user", "restart", "pipewire", "pipewire-pulse", "wireplumber"], timeout=15)
    if rc == 0:
        return True, "Reloaded PipeWire, PipeWire-Pulse & WirePlumber live."
    # Fallback without wireplumber if distro uses pipewire-media-session
    rc2, _, err2 = _run_cmd(["systemctl", "--user", "restart", "pipewire", "pipewire-pulse"], timeout=15)
    if rc2 == 0:
        return True, "Reloaded PipeWire & PipeWire-Pulse live."
    return False, f"Config written, but PipeWire restart returned an error ({err.strip() or err2.strip()}). Log out & back in to apply."


def apply_sound_profile(
    profile_id: str,
    *,
    overrides: dict[str, Any] | None = None,
    card_name: str = "",
    card_profile: str = "",
    restart_audio: bool = True,
    home_dir: Path | None = None,
    state_file: Path | None = None,
    backup_dir: Path | None = None,
) -> tuple[bool, str]:
    """Write PipeWire client + pipewire-pulse drop-ins, switch optional card profile, and reload PipeWire."""
    if profile_id not in PROFILE_BY_ID:
        return False, f"Unknown sound profile: '{profile_id}'."
    prof = PROFILE_BY_ID[profile_id]
    moved = _backup_conflicting_upmix_files(home_dir=home_dir, backup_dir=backup_dir)

    c_path, p_path = _pipewire_config_paths(home_dir)
    try:
        c_path.parent.mkdir(parents=True, exist_ok=True)
        p_path.parent.mkdir(parents=True, exist_ok=True)
        c_path.write_text(render_pipewire_conf(prof, "client", overrides=overrides), encoding="utf-8")
        p_path.write_text(render_pipewire_conf(prof, "pipewire-pulse", overrides=overrides), encoding="utf-8")
    except OSError as exc:
        return False, f"Failed writing PipeWire config files: {exc}"

    save_state(
        {
            "profile_id": prof.id,
            "title": prof.title,
            "applied_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "overrides": overrides or {},
            "card_name": card_name,
            "card_profile": card_profile,
        },
        state_file=state_file,
    )

    notes: list[str] = [f"Applied '{prof.title}' to {c_path.name} (PipeWire + PipeWire-Pulse)."]
    if moved:
        notes.append(f"Backed up previous upmix file(s): {', '.join(moved)}.")

    if restart_audio:
        ok_r, msg_r = restart_pipewire_services()
        notes.append(msg_r)
        if ok_r:
            time.sleep(0.7)

    if card_name and card_profile and shutil.which("pactl"):
        rc_p, _, err_p = _run_cmd(["pactl", "set-card-profile", card_name, card_profile], timeout=6)
        if rc_p == 0:
            notes.append(f"Switched audio card profile to '{card_profile}'.")
        else:
            notes.append(f"Note: could not switch hardware card profile ({err_p.strip() or 'unsupported'}).")

    return True, " ".join(notes)


def reset_sound_profile(
    *,
    restart_audio: bool = True,
    home_dir: Path | None = None,
    state_file: Path | None = None,
) -> tuple[bool, str]:
    """Remove ImagineOS PipeWire upmix overrides and restore stock system defaults."""
    c_path, p_path = _pipewire_config_paths(home_dir)
    removed = 0
    for fp in (c_path, p_path):
        if fp.is_file():
            try:
                fp.unlink()
                removed += 1
            except OSError as exc:
                return False, f"Failed removing {fp}: {exc}"
    sf = state_file or STATE_FILE
    if sf.is_file():
        try:
            sf.unlink()
        except OSError:
            pass
    msg = f"Removed {removed} ImagineOS PipeWire override file(s) and restored system defaults."
    if restart_audio:
        _, rmsg = restart_pipewire_services()
        msg += f" {rmsg}"
    return True, msg


def launch_speaker_test(channels: int = 2) -> tuple[bool, str, subprocess.Popen | None]:
    """Start a non-blocking speaker channel test using `speaker-test` (ALSA/PipeWire default)."""
    ch = max(2, min(8, int(channels)))
    if ch == 3:
        # 2.1 speaker-test works cleanly with 4 or 6 ch or 2ch; speaker-test supports -c 2/4/6/8
        ch = 6
    if shutil.which("speaker-test"):
        try:
            proc = subprocess.Popen(
                ["speaker-test", "-D", "default", "-c", str(ch), "-t", "wav", "-l", "1"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True, f"Running {ch}-channel voice speaker test (Front L/R, Center, Sub, Rear/Side)...", proc
        except Exception as exc:
            return False, f"Could not start speaker-test: {exc}", None
    return False, "'speaker-test' (alsa-utils) is not installed. Use KDE System Settings -> Sound -> Test to verify channels.", None


# ==============================================================================
# PyQt6 GUI — ImagineOS Purple Dark Theme
# ==============================================================================
IMAGINEOS_SOUND_QSS = """
QMainWindow, QWidget {
    background-color: #13111c;
    color: #f3e8ff;
    font-family: "Noto Sans", "Inter", sans-serif;
    font-size: 10pt;
}
QLabel, QRadioButton, QCheckBox {
    background-color: transparent;
}
QScrollArea, QScrollArea > QWidget > QWidget {
    background-color: transparent;
}
QFrame#bannerCard {
    background-color: #1e1633;
    border: 1px solid #5b21b6;
    border-radius: 12px;
}
QLabel#expBadge {
    background-color: #78350f;
    color: #fef3c7;
    border: 1px solid #f59e0b;
    border-radius: 9px;
    padding: 2px 10px;
    font-weight: 700;
    font-size: 8.5pt;
}
QFrame#profileCard {
    background-color: #1b1729;
    border: 1px solid #3b2d63;
    border-radius: 10px;
}
QFrame#profileCard[selected="true"] {
    background-color: #271c47;
    border: 2px solid #a855f7;
}
QFrame#panelCard {
    background-color: #181426;
    border: 1px solid #322654;
    border-radius: 10px;
}
QPushButton {
    background-color: #2a2145;
    color: #f3e8ff;
    border: 1px solid #5b3fa6;
    border-radius: 7px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #3a2d61;
    border-color: #a855f7;
}
QPushButton[primary="true"] {
    background-color: #7c3aed;
    color: #ffffff;
    border: 1px solid #a855f7;
}
QPushButton[primary="true"]:hover {
    background-color: #8b5cf6;
}
QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #1f1a33;
    color: #f3e8ff;
    border: 1px solid #4c3a7a;
    border-radius: 6px;
    padding: 4px 8px;
}
QTextEdit {
    background-color: #0e0c16;
    color: #d8b4fe;
    border: 1px solid #322654;
    border-radius: 8px;
    font-family: monospace;
    font-size: 8.8pt;
}
QCheckBox {
    spacing: 7px;
}
"""


def run_gui() -> int:
    try:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import (
            QApplication,
            QButtonGroup,
            QCheckBox,
            QComboBox,
            QDoubleSpinBox,
            QFrame,
            QGridLayout,
            QHBoxLayout,
            QLabel,
            QMainWindow,
            QMessageBox,
            QPushButton,
            QRadioButton,
            QScrollArea,
            QSpinBox,
            QTextEdit,
            QVBoxLayout,
            QWidget,
        )
    except Exception as exc:
        print(f"[!] PyQt6 is required for GUI mode: {exc}\n    Use CLI mode instead: imagineos-sound-config --help", file=sys.stderr)
        return 1

    class SoundConfigWindow(QMainWindow):
        def __init__(self):
            super().__init__()
            self.setWindowTitle(APP_TITLE)
            self.resize(900, 740)
            self.setMinimumSize(720, 560)
            self._test_proc: subprocess.Popen | None = None
            self._hw = detect_audio_hardware()
            self._active_id = get_current_applied_profile()
            self._selected_id = self._active_id or self._hw["recommended_profile"]
            self._profile_cards: dict[str, QFrame] = {}
            self._radios: dict[str, QRadioButton] = {}
            self._build_ui()
            self._select_profile(self._selected_id)

        def _build_ui(self):
            root = QWidget()
            self.setCentralWidget(root)
            outer = QVBoxLayout(root)
            outer.setContentsMargins(16, 14, 16, 14)
            outer.setSpacing(12)

            # Header Banner with Experimental badge
            banner = QFrame()
            banner.setObjectName("bannerCard")
            blay = QVBoxLayout(banner)
            blay.setContentsMargins(14, 12, 14, 12)
            blay.setSpacing(6)

            top_row = QHBoxLayout()
            ttl = QLabel("ImagineOS Sound Configurator")
            ttl.setStyleSheet("font-size: 15pt; font-weight: 800; color: #f5f3ff;")
            top_row.addWidget(ttl)
            badge = QLabel("EXPERIMENTAL")
            badge.setObjectName("expBadge")
            top_row.addWidget(badge)
            top_row.addStretch()
            btn_redetect = QPushButton("Re-Detect Audio")
            btn_redetect.clicked.connect(self._refresh_hardware)
            top_row.addWidget(btn_redetect)
            blay.addLayout(top_row)

            sub = QLabel(
                "One-click PipeWire surround upmixing (Stereo, 2.1, 5.1, 7.1 & 7.2 Dual-Sub) for native PipeWire apps, "
                "EasyEffects, browsers, Discord, Steam & VLC. True 5.1/7.1 sources automatically bypass upmixing and play discrete. "
                "This tool is marked Experimental while hardware validation continues — you can reset to stock Stereo in 1 click anytime."
            )
            sub.setWordWrap(True)
            sub.setStyleSheet("color: #c4b5fd; font-size: 9.2pt;")
            blay.addWidget(sub)

            self.lbl_hw = QLabel()
            self.lbl_hw.setWordWrap(True)
            self.lbl_hw.setStyleSheet("color: #86efac; font-size: 9pt; font-weight: 600;")
            blay.addWidget(self.lbl_hw)
            outer.addWidget(banner)

            # Scrollable body
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            body_w = QWidget()
            body = QVBoxLayout(body_w)
            body.setContentsMargins(0, 0, 6, 0)
            body.setSpacing(10)

            # Profile Grid (2 columns)
            grid = QGridLayout()
            grid.setSpacing(10)
            self.radio_group = QButtonGroup(self)
            rec_id = self._hw["recommended_profile"]

            for idx, prof in enumerate(SOUND_PROFILES):
                card = QFrame()
                card.setObjectName("profileCard")
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.mousePressEvent = (lambda _ev, pid=prof.id: self._select_profile(pid))
                clay = QVBoxLayout(card)
                clay.setContentsMargins(12, 10, 12, 10)
                clay.setSpacing(4)

                hrow = QHBoxLayout()
                rb = QRadioButton(prof.title)
                rb.setStyleSheet("font-weight: 700; font-size: 10pt; color: #f5f3ff;")
                rb.toggled.connect(lambda checked, pid=prof.id: self._select_profile(pid) if checked else None)
                self.radio_group.addButton(rb)
                self._radios[prof.id] = rb
                hrow.addWidget(rb, 1)
                clay.addLayout(hrow)

                tag_txt = prof.badge
                if prof.id == rec_id:
                    tag_txt += "  •  Recommended for Detected Hardware"
                if prof.id == self._active_id:
                    tag_txt += "  •  ACTIVE"
                blbl = QLabel(tag_txt)
                blbl.setStyleSheet("color: #c084fc; font-size: 8.5pt; font-weight: 700;")
                blbl.setWordWrap(True)
                clay.addWidget(blbl)

                slbl = QLabel(prof.summary)
                slbl.setWordWrap(True)
                slbl.setStyleSheet("color: #e9d5ff; font-size: 9.1pt;")
                clay.addWidget(slbl)

                dlbl = QLabel(prof.details)
                dlbl.setWordWrap(True)
                dlbl.setStyleSheet("color: #a78bfa; font-size: 8.4pt;")
                clay.addWidget(dlbl)

                self._profile_cards[prof.id] = card
                grid.addWidget(card, idx // 2, idx % 2)

            body.addLayout(grid)

            # Hardware Output Card + Optional Advanced Tuning Panel
            hw_panel = QFrame()
            hw_panel.setObjectName("panelCard")
            hplay = QGridLayout(hw_panel)
            hplay.setContentsMargins(12, 10, 12, 10)
            hplay.setSpacing(8)

            hplay.addWidget(QLabel("<b>Audio Device &amp; Hardware Output Profile</b>"), 0, 0, 1, 4)

            hplay.addWidget(QLabel("Audio Device:"), 1, 0)
            self.cmb_card = QComboBox()
            self.cmb_card.currentIndexChanged.connect(self._on_card_changed)
            hplay.addWidget(self.cmb_card, 1, 1)

            hplay.addWidget(QLabel("Hardware Output:"), 1, 2)
            self.cmb_card_prof = QComboBox()
            hplay.addWidget(self.cmb_card_prof, 1, 3)

            self.chk_switch_card = QCheckBox("Also switch hardware output profile (analog/HDMI 2.0 / 2.1 / 5.1 / 7.1) when applying")
            self.chk_switch_card.setChecked(True)
            hplay.addWidget(self.chk_switch_card, 2, 0, 1, 4)

            body.addWidget(hw_panel)

            # Fine-tuning overrides
            adv_panel = QFrame()
            adv_panel.setObjectName("panelCard")
            aplay = QGridLayout(adv_panel)
            aplay.setContentsMargins(12, 10, 12, 10)
            aplay.setSpacing(8)

            aplay.addWidget(QLabel("<b>Optional Fine-Tuning (Auto-Filled by Selected Profile)</b>"), 0, 0, 1, 4)

            aplay.addWidget(QLabel("Upmix Method:"), 1, 0)
            self.cmb_method = QComboBox()
            self.cmb_method.addItems(["none", "psd", "simple"])
            self.cmb_method.currentTextChanged.connect(self._update_preview)
            aplay.addWidget(self.cmb_method, 1, 1)

            aplay.addWidget(QLabel("LFE Crossover (Hz):"), 1, 2)
            self.spn_lfe = QSpinBox()
            self.spn_lfe.setRange(40, 250)
            self.spn_lfe.setValue(120)
            self.spn_lfe.valueChanged.connect(self._update_preview)
            aplay.addWidget(self.spn_lfe, 1, 3)

            aplay.addWidget(QLabel("Center Vocal Cutoff (Hz):"), 2, 0)
            self.spn_fc = QSpinBox()
            self.spn_fc.setRange(2000, 20000)
            self.spn_fc.setSingleStep(500)
            self.spn_fc.setValue(12000)
            self.spn_fc.valueChanged.connect(self._update_preview)
            aplay.addWidget(self.spn_fc, 2, 1)

            aplay.addWidget(QLabel("Rear Transition Delay (ms):"), 2, 2)
            self.spn_delay = QDoubleSpinBox()
            self.spn_delay.setRange(0.0, 30.0)
            self.spn_delay.setSingleStep(1.0)
            self.spn_delay.setDecimals(1)
            self.spn_delay.valueChanged.connect(self._update_preview)
            aplay.addWidget(self.spn_delay, 2, 3)

            aplay.addWidget(QLabel("Hilbert Spatial Taps:"), 3, 0)
            self.cmb_hilbert = QComboBox()
            self.cmb_hilbert.addItems(["0", "63", "127", "255"])
            self.cmb_hilbert.currentTextChanged.connect(self._update_preview)
            aplay.addWidget(self.cmb_hilbert, 3, 1)

            self.chk_lfe = QCheckBox("Enable Subwoofer LFE Mixing (channelmix.mix-lfe)")
            self.chk_lfe.stateChanged.connect(self._update_preview)
            aplay.addWidget(self.chk_lfe, 3, 2, 1, 2)

            body.addWidget(adv_panel)

            # Live PipeWire Config Preview
            self.txt_preview = QTextEdit()
            self.txt_preview.setReadOnly(True)
            self.txt_preview.setFixedHeight(135)
            body.addWidget(self.txt_preview)

            scroll.setWidget(body_w)
            outer.addWidget(scroll, 1)

            # Action Footer
            foot = QHBoxLayout()
            foot.setSpacing(8)

            self.btn_test = QPushButton("Test Speakers")
            self.btn_test.clicked.connect(self._on_test_speakers)
            foot.addWidget(self.btn_test)

            self.btn_reset = QPushButton("Reset to System Default")
            self.btn_reset.clicked.connect(self._on_reset)
            foot.addWidget(self.btn_reset)

            foot.addStretch()

            self.btn_apply = QPushButton("Apply && Reload PipeWire")
            self.btn_apply.setProperty("primary", "true")
            self.btn_apply.clicked.connect(self._on_apply)
            foot.addWidget(self.btn_apply)

            outer.addLayout(foot)

            self.lbl_status = QLabel("Ready — choose a profile and click Apply & Reload PipeWire.")
            self.lbl_status.setStyleSheet("color: #c4b5fd; font-size: 9pt;")
            outer.addWidget(self.lbl_status)

            self._populate_hardware_widgets()

        def _refresh_hardware(self):
            self._hw = detect_audio_hardware()
            self._populate_hardware_widgets()
            self._sync_card_profile_for_selected()
            self.lbl_status.setText("Audio hardware re-detected.")

        def _populate_hardware_widgets(self):
            cards: list[AudioCardInfo] = self._hw["cards"]
            rec = PROFILE_BY_ID.get(self._hw["recommended_profile"])
            cur = PROFILE_BY_ID.get(self._active_id)
            self.lbl_hw.setText(
                f"PipeWire: {'Active' if self._hw['pipewire_running'] else 'Not detected'}  |  "
                f"Detected Output Channels: {self._hw['active_channels']}ch  |  "
                f"Recommended: {rec.short_label if rec else 'Stereo'}  |  "
                f"Active ImagineOS Profile: {cur.short_label if cur else 'Stock Default'}"
            )
            self.cmb_card.blockSignals(True)
            self.cmb_card.clear()
            for c in cards:
                self.cmb_card.addItem(f"{c.description} ({c.max_channels}ch max)", c.name)
            if not cards:
                self.cmb_card.addItem("(No PipeWire/PulseAudio cards detected)", "")
            self.cmb_card.blockSignals(False)
            self._on_card_changed()

        def _current_card(self) -> AudioCardInfo | None:
            cname = self.cmb_card.currentData()
            for c in self._hw["cards"]:
                if c.name == cname:
                    return c
            return None

        def _on_card_changed(self):
            self.cmb_card_prof.clear()
            card = self._current_card()
            if not card:
                self.cmb_card_prof.addItem("(Keep current hardware profile)", "")
                return
            for pname, pdesc in card.available_profiles:
                self.cmb_card_prof.addItem(f"{pdesc} [{pname}]", pname)
            self._sync_card_profile_for_selected()

        def _sync_card_profile_for_selected(self):
            card = self._current_card()
            prof = PROFILE_BY_ID.get(self._selected_id)
            if not card or not prof:
                return
            best = match_card_profile(card, prof)
            if best:
                for i in range(self.cmb_card_prof.count()):
                    if self.cmb_card_prof.itemData(i) == best:
                        self.cmb_card_prof.setCurrentIndex(i)
                        break

        def _select_profile(self, pid: str):
            if pid not in PROFILE_BY_ID:
                return
            self._selected_id = pid
            prof = PROFILE_BY_ID[pid]
            rb = self._radios.get(pid)
            if rb and not rb.isChecked():
                rb.blockSignals(True)
                rb.setChecked(True)
                rb.blockSignals(False)
            for k, card in self._profile_cards.items():
                card.setProperty("selected", "true" if k == pid else "false")
                card.style().unpolish(card)
                card.style().polish(card)

            # Populate fine-tuning controls from profile defaults
            for w in (self.cmb_method, self.spn_lfe, self.spn_fc, self.spn_delay, self.cmb_hilbert, self.chk_lfe):
                w.blockSignals(True)
            self.cmb_method.setCurrentText(prof.upmix_method)
            self.spn_lfe.setValue(prof.lfe_cutoff or 120)
            self.spn_fc.setValue(prof.fc_cutoff or 12000)
            self.spn_delay.setValue(prof.rear_delay)
            self.cmb_hilbert.setCurrentText(str(prof.hilbert_taps))
            self.chk_lfe.setChecked(prof.mix_lfe)
            enabled = prof.upmix
            for w in (self.spn_lfe, self.spn_fc, self.spn_delay, self.cmb_hilbert, self.chk_lfe):
                w.setEnabled(enabled)
            for w in (self.cmb_method, self.spn_lfe, self.spn_fc, self.spn_delay, self.cmb_hilbert, self.chk_lfe):
                w.blockSignals(False)

            self._sync_card_profile_for_selected()
            self._update_preview()

        def _current_overrides(self) -> dict[str, Any]:
            method = self.cmb_method.currentText()
            upmix = method != "none"
            for w in (self.spn_lfe, self.spn_fc, self.spn_delay, self.cmb_hilbert, self.chk_lfe):
                w.setEnabled(upmix)
            return {
                "upmix": upmix,
                "upmix_method": method,
                "mix_lfe": self.chk_lfe.isChecked() and upmix,
                "lfe_cutoff": self.spn_lfe.value(),
                "fc_cutoff": self.spn_fc.value(),
                "rear_delay": self.spn_delay.value(),
                "hilbert_taps": int(self.cmb_hilbert.currentText()),
            }

        def _update_preview(self):
            prof = PROFILE_BY_ID[self._selected_id]
            txt = render_pipewire_conf(prof, "client", overrides=self._current_overrides())
            self.txt_preview.setPlainText(txt)

        def _on_apply(self):
            card_name = str(self.cmb_card.currentData() or "") if self.chk_switch_card.isChecked() else ""
            card_prof = str(self.cmb_card_prof.currentData() or "") if self.chk_switch_card.isChecked() else ""
            ok, msg = apply_sound_profile(
                self._selected_id,
                overrides=self._current_overrides(),
                card_name=card_name,
                card_profile=card_prof,
                restart_audio=True,
            )
            self._active_id = get_current_applied_profile()
            self._hw = detect_audio_hardware()
            self._populate_hardware_widgets()
            self.lbl_status.setText(msg)
            if ok:
                QMessageBox.information(self, APP_TITLE, msg)
            else:
                QMessageBox.warning(self, APP_TITLE, msg)

        def _on_reset(self):
            ok, msg = reset_sound_profile(restart_audio=True)
            self._active_id = ""
            self._hw = detect_audio_hardware()
            self._populate_hardware_widgets()
            self.lbl_status.setText(msg)
            QMessageBox.information(self, APP_TITLE, msg)

        def _on_test_speakers(self):
            if self._test_proc and self._test_proc.poll() is None:
                try:
                    self._test_proc.terminate()
                except Exception:
                    pass
                self._test_proc = None
                self.btn_test.setText("Test Speakers")
                self.lbl_status.setText("Speaker test stopped.")
                return
            prof = PROFILE_BY_ID[self._selected_id]
            ok, msg, proc = launch_speaker_test(prof.channels)
            self._test_proc = proc
            self.lbl_status.setText(msg)
            if ok and proc:
                self.btn_test.setText("Stop Test")
            else:
                QMessageBox.information(self, APP_TITLE, msg)

        def closeEvent(self, event):
            if self._test_proc and self._test_proc.poll() is None:
                try:
                    self._test_proc.terminate()
                except Exception:
                    pass
            super().closeEvent(event)

    app = QApplication(sys.argv)
    app.setStyleSheet(IMAGINEOS_SOUND_QSS)
    win = SoundConfigWindow()
    win.show()
    return app.exec()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="imagineos-sound-config",
        description=f"{APP_TITLE} — PipeWire Stereo / 2.1 / 5.1 / 7.1 surround upmix profiles",
    )
    parser.add_argument("--gui", action="store_true", help="Launch the Qt6 GUI (default when no CLI action is given)")
    parser.add_argument("--list", action="store_true", help="List available sound profiles")
    parser.add_argument("--detect", action="store_true", help="Detect connected PipeWire/PulseAudio hardware and recommended profile")
    parser.add_argument("--status", action="store_true", help="Show currently applied ImagineOS sound profile")
    parser.add_argument("--apply", metavar="PROFILE", help="Apply a profile (stereo, 2.1, 5.1, 5.1-direct, 7.1, 7.1-dual-sub)")
    parser.add_argument("--no-restart", action="store_true", help="Write config files without restarting PipeWire")
    parser.add_argument("--reset", action="store_true", help="Remove ImagineOS PipeWire overrides and restore defaults")
    parser.add_argument("--export-presets", metavar="DIR", help="Export static PipeWire profile templates into DIR")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    args = parser.parse_args(argv)

    if args.export_presets:
        files = export_system_presets(Path(args.export_presets))
        print(f"[+] Exported {len(files)} PipeWire preset file(s) to {args.export_presets}")
        return 0

    if args.list:
        print(f"{APP_TITLE} — Available Profiles:")
        for p in SOUND_PROFILES:
            print(f"  {p.id:13s}  {p.title}")
            print(f"                 {p.summary}")
        return 0

    if args.detect or args.status:
        hw = detect_audio_hardware()
        active = get_current_applied_profile()
        print(f"{APP_TITLE}")
        print(f"  PipeWire running   : {'yes' if hw['pipewire_running'] else 'no'}")
        print(f"  Active sink        : {hw['active_sink'] or 'n/a'} ({hw['active_channels']}ch)")
        print(f"  Recommended profile: {hw['recommended_profile']}")
        print(f"  Applied profile    : {active or 'stock system default'}")
        for c in hw["cards"]:
            print(f"  Card               : {c.description} [active={c.active_profile}, max={c.max_channels}ch]")
        return 0

    if args.reset:
        ok, msg = reset_sound_profile(restart_audio=not args.no_restart)
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1

    if args.apply:
        pid = args.apply.strip().lower()
        if pid not in PROFILE_BY_ID:
            print(f"[!] Unknown profile '{pid}'. Valid profiles: {', '.join(PROFILE_BY_ID)}", file=sys.stderr)
            return 2
        hw = detect_audio_hardware()
        card_name, card_prof = "", ""
        if hw["cards"]:
            card_name = hw["cards"][0].name
            card_prof = match_card_profile(hw["cards"][0], PROFILE_BY_ID[pid])
        ok, msg = apply_sound_profile(
            pid,
            card_name=card_name,
            card_profile=card_prof,
            restart_audio=not args.no_restart,
        )
        print(f"[{'+' if ok else '!'}] {msg}")
        return 0 if ok else 1

    return run_gui()


if __name__ == "__main__":
    raise SystemExit(main())
