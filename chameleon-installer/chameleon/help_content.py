"""Built-in Help & Multi-Distro Packaging Reference shared by Chameleon GUI & Chameleon-TUI."""
from __future__ import annotations

from .models import get_distro_info

HELP_SECTIONS: list[tuple[str, str]] = [
    (
        "1. Unified Storefront & Switching Package Formats",
        "Chameleon presents apps in one unified macOS App Store-inspired interface across your "
        "distro's native repositories, Flatpak, AppImages, and community sources.\n"
        "• Cards with a +1 / +2 / +3 badge are available in multiple formats.\n"
        "• Click any app card to open its Detail page and use the 'Switch Package Format' bar "
        "to choose between Native Repo, Flatpak, AppImage, or Community before installing.\n"
        "• Use the left Search bar to search all enabled sources simultaneously, or paste a "
        "GitHub owner/repo or direct .AppImage HTTPS URL.",
    ),
    (
        "2. YaST-Style Dependency Checker & Conflict Resolver",
        "Before installing native packages, Chameleon runs a non-destructive preflight solver "
        "check across your package manager.\n"
        "• If a dependency is missing or conflicts with an installed package, Chameleon stops "
        "safely and presents numbered resolution strategies:\n"
        "   1) Enable a missing verified supplemental repository (e.g. Packman, [multilib], "
        "RPM Fusion, universe/multiverse, GURU) and retry automatically.\n"
        "   2) Install the missing dependency from your distro's community manager.\n"
        "   3) Switch cleanly to a self-contained Flatpak or AppImage edition (zero host conflicts!).\n"
        "   4) Apply a safe solver flag (--allow-vendor-change, apt --fix-broken, dnf --allowerasing).\n"
        "   5) Cancel safely leaving your system untouched.",
    ),
    (
        "3. Live CVE Security Scores & Urgency Advisories",
        "Chameleon queries OSV.dev (Google/OpenSSF) and distro manual-intervention feeds to "
        "compute exact CVSS v3.1 scores (0.0–10.0) and actionable urgency guidance:\n"
        "• CRITICAL (9.0–10.0): Immediate update strongly recommended.\n"
        "• HIGH (7.0–8.9): Update at your earliest convenience.\n"
        "• MEDIUM (4.0–6.9): Include in your regular update cycle.\n"
        "• LOW (0.1–3.9): Patch when convenient.\n"
        "• CLEAN: No known open CVEs matched this version.",
    ),
    (
        "4. Automatic AppImage Discovery & Zero-Rate-Limit Updater",
        "Chameleon automatically tracks both newly installed and pre-existing AppImages:\n"
        "• Scans ~/Applications, ~/AppImages, ~/.local/bin, ~/Downloads, and .desktop shortcuts.\n"
        "• 6-tier auto-matching: GearLever migration → embedded .upd_info → Electron app-update.yml "
        "→ AppStream XML → AppImageHub (~1,400+ apps) → AM / Portable-Linux-Apps (~2,000+ apps).\n"
        "• Uses GitHub's Web CDN endpoints with local caching so bulk updates never hit API rate limits.\n"
        "• Manual override is always available in App Details → 'Set Update URL (Advanced)'.",
    ),
    (
        "5. Supported Distros & Packaging Systems",
        "• ImagineOS / openSUSE: Native zypper (Rolling) or transactional-update (Immutable atomic "
        "Btrfs snapshots) + OPI (OBS Community repos) + Packman/games:tools.\n"
        "• Arch / CachyOS / Manjaro / EndeavourOS: Native pacman (+ [multilib]) + AUR via yay/paru.\n"
        "• Debian / Ubuntu / Mint / Pop!_OS: Native APT (+ universe/multiverse/non-free) + Pacstall.\n"
        "• Fedora / Nobara / Bazzite / RHEL: Native DNF / rpm-ostree (+ RPM Fusion) + COPR.\n"
        "• Gentoo: Native Portage (emerge --getbinpkg=y) + GURU community overlay.\n"
        "• Slackware: Native slackpkg / removepkg + SlackBuilds.org (sboinstall / sbopkg).\n"
        "• NixOS: Native Nixpkgs (`nix profile` + Flakes + `nixos-rebuild`) alongside Flatpak & AppImages.\n"
        "• Universal (All Distros): Flatpak (labeled FPAK), AppImages (labeled AIMG), plus optional "
        "1-click Cross-Distro Nix Setup (labeled NIX on non-NixOS systems).",
    ),
    (
        "6. Themes, CLI & Chameleon-TUI Shortcuts",
        "• Themes: ImagineOS defaults to Signature Purple; other distros offer 'Match Running "
        "System Theme' on first run. Switch anytime in Sources & Settings.\n"
        "• GUI Launch flags: chameleon-installer [--updates | --installed | --sources | --search <q>]\n"
        "• Terminal UI: Run 'chameleon-tui' in any terminal or SSH session!\n"
        "  TUI Keys: [1] Discover  [2] Search  [3] Updates  [4] My Apps  [5] Deps/Sources  "
        "[6] Help  [Enter] Details  [i] Install  [f] Switch Format  [u] Update  [q] Quit",
    ),
]


def get_active_distro_help_tip() -> str:
    d = get_distro_info()
    fam = d["family"]
    tips = {
        "opensuse": (
            f"Detected: {d['pretty_name']} ({'Immutable Atomic Btrfs' if d['immutable'] else 'Rolling Zypper'}). "
            "Native packages install via zypper/transactional-update; community OBS packages use OPI (with safety disclaimer). "
            "Missing codec/gaming dependencies can enable Packman Essentials or games:tools automatically."
        ),
        "arch": (
            f"Detected: {d['pretty_name']} (pacman + {d['aur_helper']}). "
            "Official/CachyOS packages install via pacman; AUR community builds run non-root via yay/paru with GUI askpass. "
            "Missing 32-bit gaming libs (lib32-*) can automatically enable [multilib]."
        ),
        "debian": (
            f"Detected: {d['pretty_name']} (APT + Pacstall). "
            "Official packages install via apt-get; Pacstall provides AUR-like community scripts for Debian/Ubuntu."
        ),
        "fedora": (
            f"Detected: {d['pretty_name']} ({'rpm-ostree' if d['immutable'] else 'DNF'} + COPR). "
            "Missing codec/driver deps can automatically enable RPM Fusion Free & Nonfree."
        ),
        "gentoo": (
            f"Detected: {d['pretty_name']} (Portage + GURU). "
            "Uses binary packages (--getbinpkg=y) when configured and can auto-enable the GURU overlay via eselect."
        ),
        "slackware": (
            f"Detected: {d['pretty_name']} (slackpkg + SlackBuilds SBo). "
            "Checks SBo REQUIRES trees automatically and builds missing dependencies via sboinstall/sbopkg."
        ),
        "nixos": (
            f"Detected: {d['pretty_name']} (NixOS · Nixpkgs + Flakes). "
            "Installs reproducible user apps via `nix profile install nixpkgs#<pkg>`, upgrades profiles "
            "or triggers `nixos-rebuild`, and keeps Flatpak (FPAK) & AppImage (AIMG) shortcuts clearly labeled."
        ),
    }
    return tips.get(fam, tips["opensuse"])
