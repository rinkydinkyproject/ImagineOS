# ImagineOS Changelog

All notable changes to ImagineOS are documented in this file.

## [2026.12.05] — Feature-Complete Desktop, Extensions, GUI Updater & Release Automation
### Added
- **Strawberry Audio Player & VLC Media Player**: Pre-installed native **Strawberry** music player and **VLC** with Packman `vlc-codecs` for full audio/video playback out of the box.
- **Cockpit Helium PWA + Purple Dark Theme**: Launches **Cockpit Web Console** as a standalone Helium Progressive Web App (`--app=https://localhost:9090 --force-dark-mode`), pinned in Application Menu & Kickoff Favorites, themed with ImagineOS purple accents (`#7c3aed` replacing openSUSE green) and dark mode.
- **Themed Terminals (Konsole & `rttx`)**: Added matching ImagineOS purple-accented dark color schemes and shell prompt for both **Konsole** (`ImagineOS.colorscheme`) and **`rttx`** (`imagineos.json` scheme + `preferences.json`).
- **Fixed AM-GUI Conflict**: Installed rootless **AppMan** cleanly as `/usr/local/bin/appman` only (removing the duplicate `/usr/local/bin/am` symlink that triggered AM-GUI's dual-PM conflict error) and pre-seeded `Applications/appman/modules` + `~/.local/bin` in `PATH`.
- **Cockpit Web Console**: Pre-installed full openSUSE Slowroll Cockpit suite (`cockpit`, `cockpit-snapshots` for Snapper Btrfs, `cockpit-files`, `cockpit-storaged`, `cockpit-networkmanager`, `cockpit-bootloader`, `cockpit-repos`, `cockpit-packages`, `cockpit-selinux`) with on-demand `cockpit.socket` activation (`https://localhost:9090`) and Application Menu launcher.
- **Pre-installed Browser Extensions (Zero User Interaction)**:
  - LibreWolf: offline `.xpi` + policy pre-installation of **uBlock Origin**, **Bitwarden**, and **SponsorBlock**.
  - Helium Browser: native built-in Manifest V2 **uBlock Origin** plus pre-installed **Bitwarden** and **SponsorBlock** via Chromium policy & offline `.crx`.
- **BentoPDF (`v2.8.12`)**: Full offline compiled PDF toolkit served locally via a chromeless desktop window launcher, added to the Application Menu and Kickoff Favorites.
- **AppImage Support + ArtCraft Launcher (`v0.20.7`)**: Native `fuse3`/`libfuse2` runtime, **AppImagePool** pinned to the taskbar/panel, **Gear Lever** AppImage Manager, **AM / AppMan + AM-GUI** in the application menu, and bundled **ArtCraft Launcher** AppImage.
- **Website & Internet Archive Primary CDN**: Added ImagineOS website (`website/`, built on HTML5 UP Hyperspace with CCA 3.0 attribution) with automatic **Netlify** (`netlify.toml`) and **GitHub Pages** (`.github/workflows/pages.yml`) deployment, plus **Internet Archive (`archive.org`)** primary full-ISO uploads with **GitHub Releases** as mirror.
- **Proton VPN (`v4.15.0`), Tailscale (+ Trayscale GUI) & RustDesk (`v1.5.3`)**: Official native Proton VPN GTK4 client + OpenVPN/WireGuard, native Tailscale daemon/CLI + Trayscale GUI tray app, and native openSUSE RustDesk remote desktop client.
- **Cross-Platform ImagineOS ISO Downloader (`tools/`)**: Added zero-dependency GUI/CLI Python downloader (`imagineos-downloader.py`), 1-line Linux/macOS downloader (`download-imagineos.sh`), and 1-line Windows PowerShell downloader (`download-imagineos.ps1`) that automatically download, GPG-verify, reassemble, and SHA-256-check release ISOs.
- **Pure Qt6 GUI System Updater**: Replaced terminal updater with a native PyQt6 GUI System Updater backed by Polkit (updates RPMs + Flatpaks with zero terminal windows).
- **`rttx` Tiling Terminal (`v1.1.6`)**: Added native GTK4/Libadwaita/VTE4 tiling terminal alongside Konsole.
- **43 3rd Party RPM Repositories**: Core Slowroll, Full Packman, and Tiers 1–3 (Hardware, OpenRazer, Graphics, ProAudio, Virtualization, Filesystems, Signal, NVIDIA, VSCodium, VS Code, Tailscale, Mullvad, 1Password, GitHub CLI, Sublime Text, Brave, Vivaldi, Devel Tools, Science, Education, Sauerland Hardware, community Slowroll repos, Chrome, Edge, Opera, NordVPN, TeamViewer, AnyDesk, ZeroTier, ROCm, CUDA) with conflict-free priorities (`70`–`115`).
- **10 Verified Flatpak Remotes + DaVinci Resolve Flatpak**: Added live-verified remotes from `boredsquirrel/Flatpak-remotes` (strictly excluding outdated-signature repos) plus the free DaVinci Resolve Flatpak meta-installer bundle.
- **Automated GitHub Releases**: Added `publish-release.sh`, GPG-signed `SHA256SUMS.txt.asc`, scheduled `systemd` timer, and self-hosted GitHub Actions workflow producing `DVD-USB` and `Live` builds.

### Fixed
- **Euro-Office**: Added missing `libgthread-2_0-0` (plus full `DesktopEditors`/`libcef` X11/CUPS/ALSA runtime libraries) so Euro-Office launches immediately out of the box.
- **ArtCraft Launcher**: Added VM-aware launcher wrapper (`/usr/local/bin/imagineos-artcraft`) using `WGPU_BACKEND=gl` + `LIBGL_ALWAYS_SOFTWARE=1` inside VMs (eliminates black screen on VirtualBox VMSVGA Wayland) while keeping full hardware GPU acceleration on bare metal, and prevented duplicate user `.desktop` entries.
- **Lutris (`0.5.23`)**: Raised `games-tools` priority to `75` (above `slowroll-update` `80`) so the latest supported **Lutris `0.5.23`** is bundled offline and kept current on updates instead of outdated `0.5.22`.
- **Performance & Hardware-Aware Tuning**: Added `zstd` ZRAM swap (`zram-generator`), desktop/gaming sysctls (`vm.swappiness=10`, `vm.max_map_count=2147483642`, `kernel.split_lock_mitigate=0`, BBR+FQ, high inotify limits), NVMe/SSD/HDD I/O scheduler udev rules, `irqbalance`, `fstrim.timer`, and automatic hardware-conditional kernel parameters (AMD Ryzen desktop stability & `amd_pstate=active`, AMD GPU overdrive, NVIDIA Wayland KMS/fbdev, low-latency USB audio & NVMe).
- Required user creation during DVD installation via AutoYaST `<ask-list>` (removed default user from DVD installs; kept only on Live CD) and disabled `<debug>` trace popups in validation scripts.
- Fixed `"Desktop does not exist"` wallpaper error via `xdg-user-dirs` and pre-created `/etc/skel/{Desktop,Documents,Downloads,Music,Pictures,Videos}`.
- Stripped expired 2022 PGP key block from GitHub CLI repo key (`gh-cli.key`).
- Fixed ProtonUp-Qt reliability with native `protonup-rs`, smart launcher, desktop portals, and retrying first-boot Flatpak setup.
- Unified dark-purple GRUB2-EFI/BIOS theme, animated 3-frame Plymouth & KDE Plasma 6 splash, Fit-Content floating panel, custom ImagineOS Start icon, and cosmic nebula wallpaper; eliminated YaST offline network popup and VMSVGA black screen.
