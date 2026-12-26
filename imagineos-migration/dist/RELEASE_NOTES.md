# ImagineOS Conversion & Cross-Distro Migration Suite 1.0.0-BETA (2026-12-26)

Convert an existing **openSUSE** installation in-place to ImagineOS, or migrate your **KDE Plasma settings + Native, Flatpak & AppImage application data** seamlessly from **any Linux distribution** into ImagineOS.

## What's Included (Phases 1 & 2)
- **Phase 1 — Safe In-Place openSUSE → ImagineOS Converter (`imagineos-convert`)**:
  - Supports **openSUSE Leap (15.x / 16.0)**, **Tumbleweed**, **Slowroll**, **MicroOS / Kalpa / Aeon (Immutable)**, and openSUSE derivatives (GeckoLinux, Regata OS, etc.).
  - Automatically matches Rolling vs. Immutable (`transactional-update`), takes pre/post **Btrfs Snapper rollback snapshots**, backs up `/etc/zypp/repos.d`, `/etc/os-release`, `/etc/default/grub` & `/etc/fstab`, archives conflicting base repos, swaps `*-branding-openSUSE` → `*-branding-upstream`, and installs all 6 signed ImagineOS core RPMs.
  - Supports **Full ImagineOS (KDE Plasma 6)** or **Core-Only** (keep your current DE) modes, `--dry-run` plan preview, and preserves AppArmor & user `~/.config` unless explicitly opted in.
- **Phase 2 — Cross-Distro KDE Plasma & Full Application Data Migrator (`imagineos-migrate`)**:
  - Runs on **any Linux distro** (Arch/CachyOS, Debian/Ubuntu/Kubuntu/Mint, Fedora, Gentoo, Slackware, openSUSE) to export a portable `.tar.gz` bundle OR import directly from a mounted old Linux `/home/<user>` partition.
  - Migrates **KDE Plasma settings** with automatic **Plasma 5 → 6 widget quarantine** (prevents `plasmashell` crash-loops!), X11→Wayland sanitization, `/home/<old_user>/` → `/home/<new_user>/` path rewriting, and **1-click Undo**.
  - Migrates **saved application data** across **Native apps** (`~/.config/`, `~/.local/share/`, Firefox/LibreWolf/Thunderbird/VS Code/SSH/GPG — caches excluded), **Flatpaks** (`~/.var/app/<id>/{config,data}`), and **AppImages** (`~/Applications/`, `.desktop` launchers, Chameleon registry) — plus includes a **Native → Flatpak Data Bridge** and interactive **App Reinstall Queue** so reinstalled apps launch with all your custom settings & data intact!
  - Automatically repairs SSH/GPG permissions and **SELinux contexts (`restorecon -RF`)** on ImagineOS.
