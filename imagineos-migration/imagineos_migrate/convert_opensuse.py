"""Phase 1: Safe In-Place openSUSE -> ImagineOS Converter Engine.

Supports:
  - openSUSE Leap (15.x / 16.0)
  - openSUSE Tumbleweed
  - openSUSE Slowroll
  - openSUSE MicroOS / Kalpa / Aeon (Immutable transactional-update)
  - openSUSE-based derivatives (GeckoLinux, Regata OS, etc.)

Safety rails:
  - Auto-matches target edition (Rolling on writable root, Immutable on transactional-update).
  - Mandatory preflight checks (disk space, root/pkexec, Btrfs Snapper snapshot availability,
    Leap -> Slowroll ABI jump, Tumbleweed -> Slowroll --allow-downgrade, NVIDIA/Broadcom KMPs,
    conflicting /etc/zypp/repos.d aliases, branding-openSUSE -> branding-upstream swap).
  - Full backup of /etc/zypp/repos.d, /etc/os-release, /etc/default/grub, /etc/fstab.
  - Automatic Snapper pre/post snapshots on Btrfs for 1-reboot GRUB rollback.
  - Full ImagineOS KDE Plasma 6 mode OR Core-Only mode (keep current DE/theme).
  - Never silently overwrites existing user ~/.config or forces AppArmor -> SELinux without
    explicit opt-in + /.autorelabel.
"""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

IMAGINEOS_REPO_URL = "https://rinkydinkyproject.github.io/imagineos-repo/"
IMAGINEOS_GPG_URL = "https://rinkydinkyproject.github.io/imagineos-repo/imagineos-release.asc"
SLOWROLL_BASE_REPOS = {
    "imagineos-slowroll-oss": (
        "openSUSE Slowroll OSS",
        "https://download.opensuse.org/slowroll/repo/oss/",
        99,
    ),
    "imagineos-slowroll-non-oss": (
        "openSUSE Slowroll Non-OSS",
        "https://download.opensuse.org/slowroll/repo/non-oss/",
        99,
    ),
    "imagineos-slowroll-update": (
        "openSUSE Slowroll Updates",
        "https://download.opensuse.org/update/slowroll/repo/oss/",
        80,
    ),
    "imagineos-slowroll-h264": (
        "Open H.264 Codec (openSUSE)",
        "https://codecs.opensuse.org/openh264/openSUSE_Tumbleweed/",
        99,
    ),
}

IMAGINEOS_CORE_RPMS = [
    "imagineos-repos",
    "imagineos-tools",
    "imagineos-updater",
    "imagineos-chameleon",
    "imagineos-boot-optimizer",
    "imagineos-branding-themes",
]

IMAGINEOS_UPSTREAM_BRANDING_RPMS = [
    "grub2-branding-upstream",
    "plymouth-branding-upstream",
    "branding-upstream",
    "gio-branding-upstream",
    "NetworkManager-branding-upstream",
    "PackageKit-branding-upstream",
]


@dataclass
class PreflightCheck:
    id: str
    status: str  # PASS | WARN | BLOCK
    title: str
    detail: str


@dataclass
class OpenSUSEEnvironment:
    is_opensuse_family: bool = False
    is_already_imagineos: bool = False
    distro_id: str = ""
    pretty_name: str = ""
    version_id: str = ""
    flavor: str = "unknown"  # leap | tumbleweed | slowroll | microos | kalpa | aeon | derivative | non_opensuse
    arch: str = "x86_64"
    is_immutable: bool = False
    target_edition: str = "rolling"  # rolling | immutable
    root_fs: str = ""
    free_gb: float = 0.0
    has_snapper: bool = False
    has_zypper: bool = False
    lsm: str = "unknown"  # selinux | apparmor | none
    desktop_env: str = "unknown"
    plasma_major: int = 0
    has_nvidia_kmp: bool = False
    has_broadcom_wl: bool = False
    existing_repos: list[dict[str, str]] = field(default_factory=list)
    conflicting_repos: list[str] = field(default_factory=list)


@dataclass
class ConversionPlan:
    env: OpenSUSEEnvironment
    mode: str = "full"  # full | core
    apply_theme_to_user: bool = False
    enable_selinux: bool = False
    target_edition: str = "rolling"
    checks: list[PreflightCheck] = field(default_factory=list)
    steps: list[str] = field(default_factory=list)
    can_proceed: bool = True
    backup_dir: str = ""


def parse_os_release_text(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for ln in (text or "").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#") or "=" not in ln:
            continue
        k, v = ln.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def classify_opensuse_flavor(osr: dict[str, str], is_immutable: bool = False) -> tuple[bool, bool, str]:
    """Classify an /etc/os-release dict -> (is_opensuse_family, is_already_imagineos, flavor)."""
    did = osr.get("ID", "").lower()
    id_like = osr.get("ID_LIKE", "").lower()
    pretty = osr.get("PRETTY_NAME", "").lower()
    name = osr.get("NAME", "").lower()
    combined = f"{did} {id_like} {pretty} {name}"

    is_imos = "imagineos" in combined
    is_suse = any(t in combined for t in ("opensuse", "suse", "geckolinux", "regata", "kalpa", "aeon", "microos", "imagineos"))
    if not is_suse:
        return False, False, "non_opensuse"
    if is_imos:
        return True, True, "imagineos"
    if "kalpa" in combined:
        return True, False, "kalpa"
    if "aeon" in combined:
        return True, False, "aeon"
    if "microos" in combined or is_immutable:
        return True, False, "microos"
    if "slowroll" in combined:
        return True, False, "slowroll"
    if "leap" in combined:
        return True, False, "leap"
    if "tumbleweed" in combined:
        return True, False, "tumbleweed"
    return True, False, "derivative"


def parse_zypp_repo_files(repos_dir: Path) -> list[dict[str, str]]:
    """Parse /etc/zypp/repos.d/*.repo files safely without running zypper."""
    repos: list[dict[str, str]] = []
    if not repos_dir.is_dir():
        return repos
    for rf in sorted(repos_dir.glob("*.repo")):
        try:
            text = rf.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        cur: dict[str, str] | None = None
        for raw in text.splitlines():
            ln = raw.strip()
            if not ln or ln.startswith("#"):
                continue
            m = re.match(r"^\[([^\]]+)\]$", ln)
            if m:
                if cur:
                    repos.append(cur)
                cur = {"alias": m.group(1).strip(), "file": str(rf), "name": "", "baseurl": "", "enabled": "1"}
            elif cur is not None and "=" in ln:
                k, v = ln.split("=", 1)
                kl = k.strip().lower()
                if kl in ("name", "baseurl", "enabled", "priority"):
                    cur[kl] = v.strip()
        if cur:
            repos.append(cur)
    return repos


def find_conflicting_opensuse_repos(repos: list[dict[str, str]]) -> list[str]:
    """Identify existing Leap/Tumbleweed base or duplicate repos that must be archived/disabled before Slowroll dup."""
    conflicts: list[str] = []
    for r in repos:
        if r.get("enabled", "1") in ("0", "false", "no"):
            continue
        url = (r.get("baseurl") or "").lower()
        alias = r.get("alias", "")
        if alias.startswith("imagineos-"):
            continue
        if any(
            pat in url
            for pat in (
                "/distribution/leap/",
                "/update/leap/",
                "/tumbleweed/repo/oss",
                "/tumbleweed/repo/non-oss",
                "/update/tumbleweed",
                "/slowroll/repo/oss",
                "/slowroll/repo/non-oss",
                "/update/slowroll",
                "rinkydinkyproject.github.io/imagineos-repo",
            )
        ):
            conflicts.append(alias)
    return conflicts


def detect_opensuse_environment(
    os_release_override: dict[str, str] | None = None,
    repos_dir_override: Path | None = None,
    is_immutable_override: bool | None = None,
    root_fs_override: str | None = None,
    free_gb_override: float | None = None,
) -> OpenSUSEEnvironment:
    """Inspect the running Linux machine for openSUSE -> ImagineOS conversion readiness."""
    env = OpenSUSEEnvironment()
    osr = os_release_override
    if osr is None:
        p = Path("/etc/os-release")
        osr = parse_os_release_text(p.read_text(encoding="utf-8", errors="ignore")) if p.is_file() else {}

    env.distro_id = osr.get("ID", "")
    env.pretty_name = osr.get("PRETTY_NAME") or osr.get("NAME") or "Unknown Linux"
    env.version_id = osr.get("VERSION_ID", "")
    m = platform.machine().lower()
    env.arch = "aarch64" if m in ("aarch64", "arm64") else ("x86_64" if m in ("x86_64", "amd64") else m)
    env.has_zypper = bool(shutil.which("zypper"))
    env.has_snapper = bool(shutil.which("snapper"))

    if is_immutable_override is not None:
        env.is_immutable = is_immutable_override
    else:
        if Path("/etc/imagineos-immutable").is_file():
            env.is_immutable = True
        elif shutil.which("transactional-update"):
            try:
                r = subprocess.run(["findmnt", "-n", "-o", "OPTIONS", "/"], capture_output=True, text=True, timeout=4)
                env.is_immutable = "ro" in [x.strip() for x in r.stdout.strip().split(",")]
            except Exception:
                env.is_immutable = False

    env.is_opensuse_family, env.is_already_imagineos, env.flavor = classify_opensuse_flavor(osr, env.is_immutable)
    env.target_edition = "immutable" if env.is_immutable else "rolling"

    if root_fs_override is not None:
        env.root_fs = root_fs_override
    else:
        try:
            r = subprocess.run(["findmnt", "-n", "-o", "FSTYPE", "/"], capture_output=True, text=True, timeout=4)
            env.root_fs = r.stdout.strip().lower()
        except Exception:
            env.root_fs = ""

    if free_gb_override is not None:
        env.free_gb = free_gb_override
    else:
        try:
            st = os.statvfs("/")
            env.free_gb = round((st.f_bavail * st.f_frsize) / (1024**3), 1)
        except Exception:
            env.free_gb = 0.0

    # Active LSM (SELinux vs AppArmor)
    if Path("/sys/fs/selinux/enforce").is_file():
        env.lsm = "selinux"
    elif Path("/sys/kernel/security/apparmor").is_dir():
        env.lsm = "apparmor"
    else:
        env.lsm = "none"

    # Desktop environment & Plasma major version
    xdg_de = (os.environ.get("XDG_CURRENT_DESKTOP") or os.environ.get("DESKTOP_SESSION") or "").strip()
    env.desktop_env = xdg_de or "Unknown"
    if shutil.which("plasmashell"):
        try:
            rp = subprocess.run(["plasmashell", "--version"], capture_output=True, text=True, timeout=4)
            mp = re.search(r"(\d+)\.", rp.stdout)
            if mp:
                env.plasma_major = int(mp.group(1))
        except Exception:
            pass

    # Check out-of-tree NVIDIA / Broadcom KMPs
    if shutil.which("rpm") and os_release_override is None:
        try:
            rq = subprocess.run(["rpm", "-qa", "--qf", "%{NAME}\n"], capture_output=True, text=True, timeout=8)
            names = {ln.strip().lower() for ln in rq.stdout.splitlines()}
            env.has_nvidia_kmp = any("nvidia" in n and ("kmp" in n or "driver" in n or "gl" in n) for n in names)
            env.has_broadcom_wl = any("broadcom-wl" in n for n in names)
        except Exception:
            pass

    rdir = repos_dir_override if repos_dir_override is not None else Path("/etc/zypp/repos.d")
    env.existing_repos = parse_zypp_repo_files(rdir)
    env.conflicting_repos = find_conflicting_opensuse_repos(env.existing_repos)
    return env


def build_conversion_plan(
    env: OpenSUSEEnvironment,
    mode: str = "full",
    apply_theme_to_user: bool = False,
    enable_selinux: bool = False,
) -> ConversionPlan:
    """Run all preflight safety checks and assemble an explicit, reviewable conversion plan."""
    ts = time.strftime("%Y%m%d-%H%M%S")
    plan = ConversionPlan(
        env=env,
        mode=mode,
        apply_theme_to_user=apply_theme_to_user,
        enable_selinux=enable_selinux,
        target_edition=env.target_edition,
        backup_dir=f"/var/backups/imagineos-convert-{ts}",
    )
    checks: list[PreflightCheck] = []

    # 1. Distro family check
    if not env.is_opensuse_family:
        checks.append(
            PreflightCheck(
                "distro",
                "BLOCK",
                f"Not an openSUSE-based distribution ({env.pretty_name})",
                "In-place conversion only works on openSUSE (Leap, Tumbleweed, Slowroll, MicroOS/Kalpa/Aeon, Gecko, Regata). "
                "For Arch, Ubuntu, Fedora, or other Linux distros, use the 'Export / Import KDE & App Data' tabs instead!",
            )
        )
    elif env.is_already_imagineos:
        checks.append(
            PreflightCheck(
                "distro",
                "WARN",
                f"Already running ImagineOS ({env.pretty_name})",
                "You can still re-run conversion to repair ImagineOS repos, branding, or missing ImagineOS RPMs.",
            )
        )
    else:
        checks.append(
            PreflightCheck(
                "distro",
                "PASS",
                f"Supported openSUSE base detected: {env.pretty_name} ({env.flavor})",
                f"Target edition automatically matched: ImagineOS {'Immutable (transactional-update)' if env.is_immutable else 'Rolling (Slowroll)'}.",
            )
        )

    # 2. Architecture check
    if env.arch in ("x86_64", "aarch64"):
        checks.append(PreflightCheck("arch", "PASS", f"Supported architecture ({env.arch})", "Official ImagineOS signed RPMs support x86_64 and aarch64."))
    else:
        checks.append(PreflightCheck("arch", "BLOCK", f"Unsupported architecture ({env.arch})", "ImagineOS supports x86_64 and aarch64 only."))

    # 3. Free disk space check (Leap -> Slowroll needs >= 10 GB, Slowroll/TW needs >= 6 GB)
    min_gb = 10.0 if env.flavor == "leap" else 6.0
    if env.free_gb < min_gb:
        checks.append(
            PreflightCheck(
                "disk",
                "BLOCK",
                f"Low free space on / ({env.free_gb:.1f} GB available; need ≥ {min_gb:.0f} GB)",
                "Free up disk space or clean old Snapper snapshots (`snapper list`) before running zypper dup.",
            )
        )
    else:
        checks.append(PreflightCheck("disk", "PASS", f"Sufficient root disk space ({env.free_gb:.1f} GB free)", f"Exceeds minimum {min_gb:.0f} GB needed for package conversion."))

    # 4. Rollback / Snapper check
    if env.root_fs == "btrfs" and env.has_snapper:
        checks.append(
            PreflightCheck(
                "rollback",
                "PASS",
                "Btrfs + Snapper rollback available",
                "A pre-conversion Snapper snapshot will be created automatically so you can boot right back into your old openSUSE from GRUB.",
            )
        )
    else:
        checks.append(
            PreflightCheck(
                "rollback",
                "WARN",
                f"Automatic Btrfs/Snapper rollback unavailable (root fs: {env.root_fs or 'unknown'})",
                "Config files & repos will be backed up to /var/backups/imagineos-convert-*, but full package rollback requires a manual backup.",
            )
        )

    # 5. Flavor-specific ABI / downgrade warnings
    if env.flavor == "leap":
        checks.append(
            PreflightCheck(
                "leap_jump",
                "WARN",
                "Major base upgrade: openSUSE Leap → ImagineOS Slowroll (Plasma 6 + Python 3.13)",
                "Old Leap repos will be archived & disabled, then Slowroll repos added for a full `zypper dup --allow-vendor-change --allow-downgrade`. "
                "Existing Plasma 5 user widgets may need cleanup after reboot.",
            )
        )
    elif env.flavor == "tumbleweed":
        checks.append(
            PreflightCheck(
                "tw_downgrade",
                "WARN",
                "Tumbleweed → Slowroll transition uses --allow-downgrade",
                "Packages newer on Tumbleweed than Slowroll's current monthly base will be cleanly synced to Slowroll to prevent Qt6/Mesa ABI mismatches.",
            )
        )

    # 6. LSM (AppArmor vs SELinux)
    if env.lsm == "apparmor" and not enable_selinux:
        checks.append(
            PreflightCheck(
                "lsm",
                "PASS",
                "Keeping existing AppArmor security module (safe default)",
                "Avoids first-boot SELinux relabeling lockout when migrating from Leap/older Tumbleweed. You can opt into SELinux later.",
            )
        )
    elif env.lsm == "apparmor" and enable_selinux:
        checks.append(
            PreflightCheck(
                "lsm",
                "WARN",
                "Switching AppArmor → SELinux (will schedule /.autorelabel on next boot)",
                "First reboot after conversion will run a full filesystem SELinux relabel (takes 2–5 minutes).",
            )
        )

    # 7. Repo collisions & branding swap
    if env.conflicting_repos:
        checks.append(
            PreflightCheck(
                "repos",
                "WARN",
                f"{len(env.conflicting_repos)} existing openSUSE base repo(s) will be archived & replaced",
                f"Backed up to {plan.backup_dir}/repos.d/ before switching to Slowroll + ImagineOS: {', '.join(env.conflicting_repos[:6])}",
            )
        )
    if env.has_nvidia_kmp or env.has_broadcom_wl:
        drvs = [d for d, f in (("NVIDIA KMP", env.has_nvidia_kmp), ("Broadcom WL", env.has_broadcom_wl)) if f]
        checks.append(
            PreflightCheck(
                "drivers",
                "WARN",
                f"Out-of-tree kernel driver detected: {', '.join(drvs)}",
                "Verify matching Slowroll/Tumbleweed driver packages after conversion and before rebooting (NVIDIA Leap repos will be updated if present).",
            )
        )

    plan.checks = checks
    plan.can_proceed = not any(c.status == "BLOCK" for c in checks)

    # Assemble transparent step list
    steps = [
        f"1. Back up /etc/zypp/repos.d, /etc/os-release, /etc/default/grub & /etc/fstab to {plan.backup_dir}",
    ]
    if env.root_fs == "btrfs" and env.has_snapper:
        steps.append("2. Create Btrfs Snapper pre-conversion rollback snapshot")
    else:
        steps.append("2. Skip Snapper snapshot (non-Btrfs root; backups stored on disk)")
    steps.extend(
        [
            "3. Archive & disable conflicting Leap/Tumbleweed base repos and configure official Slowroll + signed ImagineOS repository",
            "4. Import ImagineOS GPG release key & refresh repository metadata",
            (
                "5. Run atomic transactional-update dup (ImagineOS Immutable)"
                if env.is_immutable
                else "5. Run full distribution sync: zypper dup --allow-vendor-change --allow-downgrade"
            ),
            "6. Swap openSUSE branding -> upstream branding + install ImagineOS core RPMs (imagineos-repos, imagineos-tools, imagineos-updater, imagineos-chameleon, imagineos-boot-optimizer, imagineos-branding-themes)",
        ]
    )
    if mode == "full":
        steps.append("7. Install KDE Plasma 6 desktop pattern & ImagineOS default tools (keeping existing desktop sessions intact)")
    else:
        steps.append("7. Core-Only mode: keep your current desktop environment untouched")
    if apply_theme_to_user:
        steps.append("8. Back up current user ~/.config and apply Custom KDE Plasma Desktop theme")
    else:
        steps.append("8. Preserve existing user ~/.config desktop settings & theme untouched")
    if enable_selinux and env.lsm == "apparmor":
        steps.append("9. Schedule SELinux filesystem relabel (/.autorelabel) for next boot")
    if env.root_fs == "btrfs" and env.has_snapper:
        steps.append("10. Create Snapper post-conversion snapshot & write rollback metadata")
    plan.steps = steps
    return plan


def generate_conversion_script(plan: ConversionPlan, target_user: str = "") -> str:
    """Generate a self-contained, auditable root bash script executing the approved ConversionPlan."""
    is_imm = 1 if plan.env.is_immutable else 0
    is_full = 1 if plan.mode == "full" else 0
    apply_theme = 1 if plan.apply_theme_to_user else 0
    en_selinux = 1 if (plan.enable_selinux and plan.env.lsm == "apparmor") else 0
    use_snapper = 1 if (plan.env.root_fs == "btrfs" and plan.env.has_snapper) else 0
    conflicting_bash = " ".join(f'"{c}"' for c in plan.env.conflicting_repos)

    return f'''#!/usr/bin/env bash
# ==============================================================================
# ImagineOS In-Place openSUSE Conversion Script (Auto-Generated)
# Source: {plan.env.pretty_name} ({plan.env.flavor}) -> ImagineOS {plan.target_edition.title()}
# Mode: {plan.mode} | Backup: {plan.backup_dir}
# ==============================================================================
set -euo pipefail

BACKUP_DIR="{plan.backup_dir}"
IS_IMMUTABLE={is_imm}
IS_FULL={is_full}
APPLY_THEME={apply_theme}
ENABLE_SELINUX={en_selinux}
USE_SNAPPER={use_snapper}
TARGET_USER="{target_user}"
CONFLICTING_REPOS=({conflicting_bash})

if [[ "$(id -u)" -ne 0 ]]; then
    echo "[!] Must run as root (use sudo or pkexec)." >&2
    exit 1
fi

echo "PROGRESS:5:Creating configuration backup in ${{BACKUP_DIR}}..."
mkdir -p "${{BACKUP_DIR}}/repos.d"
cp -a /etc/zypp/repos.d/. "${{BACKUP_DIR}}/repos.d/" 2>/dev/null || true
for f in /etc/os-release /etc/default/grub /etc/fstab /etc/zypp/zypp.conf; do
    [[ -f "$f" ]] && cp -a "$f" "${{BACKUP_DIR}}/" || true
done

PRE_SNAP=""
if [[ "$USE_SNAPPER" -eq 1 && "$IS_IMMUTABLE" -eq 0 ]]; then
    echo "PROGRESS:12:Creating Snapper pre-conversion rollback snapshot..."
    PRE_SNAP="$(snapper create --type pre --cleanup-algorithm number --print-number --description "Pre-ImagineOS Conversion ({plan.env.flavor})" 2>/dev/null || true)"
    [[ -n "$PRE_SNAP" ]] && echo "[+] Created Snapper pre-snapshot #${{PRE_SNAP}}"
fi

echo "PROGRESS:20:Updating repositories to Slowroll + ImagineOS..."
for alias in "${{CONFLICTING_REPOS[@]}}"; do
    [[ -n "$alias" ]] || continue
    zypper --non-interactive mr -d "$alias" >/dev/null 2>&1 || true
done

# Update any Leap NVIDIA repo URL to Tumbleweed/Slowroll if present
for rf in /etc/zypp/repos.d/*.repo; do
    [[ -f "$rf" ]] || continue
    if grep -qi "download.nvidia.com/opensuse/leap" "$rf"; then
        sed -i 's|download.nvidia.com/opensuse/leap/[^/]*|download.nvidia.com/opensuse/tumbleweed|gi' "$rf"
        echo "[*] Updated NVIDIA repo URL in $(basename "$rf") for Slowroll/Tumbleweed compatibility."
    fi
done

# Import ImagineOS Release GPG Key
TMP_KEY="$(mktemp)"
if curl -fsSL "{IMAGINEOS_GPG_URL}" -o "$TMP_KEY"; then
    rpm --import "$TMP_KEY" || true
fi
rm -f "$TMP_KEY"

# Ensure Slowroll base repos & official ImagineOS repo exist
add_or_refresh_repo() {{
    local alias="$1" name="$2" url="$3" prio="$4"
    zypper --non-interactive rr "$alias" >/dev/null 2>&1 || true
    zypper --non-interactive ar -f -p "$prio" "$url" "$alias" >/dev/null 2>&1
    zypper --non-interactive mr -n "$name" "$alias" >/dev/null 2>&1 || true
}}

add_or_refresh_repo "imagineos-repo" "ImagineOS Official Repository" "{IMAGINEOS_REPO_URL}" 70
add_or_refresh_repo "imagineos-slowroll-oss" "openSUSE Slowroll OSS" "https://download.opensuse.org/slowroll/repo/oss/" 99
add_or_refresh_repo "imagineos-slowroll-non-oss" "openSUSE Slowroll Non-OSS" "https://download.opensuse.org/slowroll/repo/non-oss/" 99
add_or_refresh_repo "imagineos-slowroll-update" "openSUSE Slowroll Updates" "https://download.opensuse.org/update/slowroll/repo/oss/" 80
add_or_refresh_repo "imagineos-slowroll-h264" "Open H.264 Codec (openSUSE)" "https://codecs.opensuse.org/openh264/openSUSE_Tumbleweed/" 99

echo "PROGRESS:32:Refreshing repository metadata..."
zypper --non-interactive --gpg-auto-import-keys refresh

if [[ "$IS_IMMUTABLE" -eq 1 ]]; then
    echo "PROGRESS:45:Converting transactional system to ImagineOS Immutable (atomic snapshot)..."
    transactional-update --non-interactive dup
    transactional-update --non-interactive --continue pkg install --force-resolution --auto-agree-with-licenses \
        {" ".join(IMAGINEOS_UPSTREAM_BRANDING_RPMS)} {" ".join(IMAGINEOS_CORE_RPMS)}
    if [[ "$IS_FULL" -eq 1 ]]; then
        transactional-update --non-interactive --continue pkg install --auto-agree-with-licenses \
            -t pattern kde_plasma || true
    fi
else
    echo "PROGRESS:45:Syncing system packages to openSUSE Slowroll base (--allow-vendor-change --allow-downgrade)..."
    zypper --non-interactive --gpg-auto-import-keys dup --allow-vendor-change --allow-downgrade --auto-agree-with-licenses

    echo "PROGRESS:72:Installing ImagineOS upstream branding & core packages..."
    zypper --non-interactive --gpg-auto-import-keys in --force-resolution --auto-agree-with-licenses \
        {" ".join(IMAGINEOS_UPSTREAM_BRANDING_RPMS)} {" ".join(IMAGINEOS_CORE_RPMS)}

    if [[ "$IS_FULL" -eq 1 ]]; then
        echo "PROGRESS:84:Ensuring KDE Plasma 6 & ImagineOS desktop essentials..."
        zypper --non-interactive --gpg-auto-import-keys in --auto-agree-with-licenses \
            plasma6-session sddm-qt6 flatpak fuse3 opi fastfetch || true
    fi
fi

if [[ "$APPLY_THEME" -eq 1 && -n "$TARGET_USER" && -d "/home/${{TARGET_USER}}" && -d /etc/skel/.config ]]; then
    echo "PROGRESS:90:Backing up user ~/.config and applying Custom KDE Plasma Desktop theme..."
    USER_HOME="/home/${{TARGET_USER}}"
    cp -a "${{USER_HOME}}/.config" "${{BACKUP_DIR}}/user-${{TARGET_USER}}-config.bak" 2>/dev/null || true
    cp -a /etc/skel/.config/. "${{USER_HOME}}/.config/" 2>/dev/null || true
    chown -R "${{TARGET_USER}}:" "${{USER_HOME}}/.config" || true
    command -v restorecon >/dev/null 2>&1 && restorecon -RF "${{USER_HOME}}/.config" >/dev/null 2>&1 || true
fi

if [[ "$ENABLE_SELINUX" -eq 1 ]]; then
    echo "PROGRESS:94:Scheduling SELinux relabel for next boot..."
    touch /.autorelabel
fi

POST_SNAP=""
if [[ -n "$PRE_SNAP" ]]; then
    POST_SNAP="$(snapper create --type post --pre-number "$PRE_SNAP" --cleanup-algorithm number --print-number --description "Post-ImagineOS Conversion" 2>/dev/null || true)"
    [[ -n "$POST_SNAP" ]] && echo "[+] Created Snapper post-snapshot #${{POST_SNAP}}"
fi

cat <<META_EOF > "${{BACKUP_DIR}}/conversion-meta.json"
{{
  "timestamp": "$(date -Is)",
  "source_pretty": "{plan.env.pretty_name}",
  "source_flavor": "{plan.env.flavor}",
  "target_edition": "{plan.target_edition}",
  "mode": "{plan.mode}",
  "pre_snapshot": "${{PRE_SNAP}}",
  "post_snapshot": "${{POST_SNAP}}"
}}
META_EOF

echo "PROGRESS:100:ImagineOS conversion complete! Reboot to enter ImagineOS."
'''


def execute_opensuse_conversion(
    plan: ConversionPlan,
    target_user: str = "",
    dry_run: bool = False,
    log_cb: Callable[[str], None] | None = None,
    pct_cb: Callable[[int], None] | None = None,
) -> tuple[bool, str]:
    """Run (or dry-run) the openSUSE -> ImagineOS conversion safely via sudo/pkexec."""
    if not plan.can_proceed:
        blockers = "; ".join(c.title for c in plan.checks if c.status == "BLOCK")
        return False, f"Preflight blocked conversion: {blockers}"

    script_txt = generate_conversion_script(plan, target_user=target_user or os.environ.get("USER", ""))
    if dry_run:
        if log_cb:
            log_cb("[DRY-RUN] Preflight passed! Conversion script preview:")
            for st in plan.steps:
                log_cb(f"  • {st}")
        return True, "Dry-run completed — system was not modified."

    import tempfile
    tmp_dir = Path(tempfile.mkdtemp(prefix="imagineos-convert-priv-"))
    os.chmod(tmp_dir, 0o700)
    tmp_script = tmp_dir / "convert.sh"
    try:
        fd = os.open(str(tmp_script), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o700)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(script_txt)
        cmd = ["bash", str(tmp_script)] if os.geteuid() == 0 else (
            ["pkexec", "bash", str(tmp_script)] if shutil.which("pkexec") else ["sudo", "bash", str(tmp_script)]
        )
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
        assert proc.stdout is not None
        for raw in proc.stdout:
            ln = raw.rstrip("\r\n")
            if ln.startswith("PROGRESS:"):
                parts = ln.split(":", 2)
                if len(parts) >= 2 and parts[1].isdigit() and pct_cb:
                    pct_cb(int(parts[1]))
                if len(parts) == 3 and log_cb:
                    log_cb(parts[2])
            elif ln.strip() and log_cb:
                log_cb(ln)
        rc = proc.wait()
        if rc == 0:
            return True, f"Conversion to ImagineOS ({plan.target_edition}) succeeded! Reboot to finish."
        return False, f"Conversion exited with code {rc}. Check logs (backup at {plan.backup_dir})."
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
