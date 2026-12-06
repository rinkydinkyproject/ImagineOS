# ImagineOS Changelog

All notable changes to ImagineOS are documented in this file.

## [2026.12.05] — Feature-Complete Desktop, Extensions, GUI Updater & Release Automation
### Added
- **Pre-installed Browser Extensions (Zero User Interaction)**:
  - LibreWolf: offline `.xpi` + policy pre-installation of **uBlock Origin**, **Bitwarden**, and **SponsorBlock**.
  - Helium Browser: native built-in Manifest V2 **uBlock Origin** plus pre-installed **Bitwarden** and **SponsorBlock** via Chromium policy & offline `.crx`.
- **BentoPDF (`v2.8.12`)**: Full offline compiled PDF toolkit served locally via a chromeless desktop window launcher, added to the Application Menu and Kickoff Favorites.
- **AppImage Support + ArtCraft Launcher (`v0.20.7`)**: Native `fuse3`/`libfuse2` runtime, **Gear Lever** AppImage Manager from Flathub, and bundled **ArtCraft Launcher** AppImage.
- **Proton VPN (`v4.15.0`)**: Official native Proton VPN GTK4 client + OpenVPN & WireGuard NetworkManager backends.
- **Pure Qt6 GUI System Updater**: Replaced terminal updater with a native dark-purple PyQt6 GUI System Updater backed by Polkit (updates RPMs + Flatpaks with zero terminal windows).
- **`rttx` Tiling Terminal (`v1.1.6`)**: Added native GTK4/Libadwaita/VTE4 tiling terminal alongside Konsole.
- **43 Pre-Trusted RPM Repositories**: Core Slowroll, Full Packman, and Tiers 1–3 (Hardware, OpenRazer, Graphics, ProAudio, Virtualization, Filesystems, Signal, NVIDIA, VSCodium, VS Code, Tailscale, Mullvad, 1Password, GitHub CLI, Sublime Text, Brave, Vivaldi, Devel Tools, Science, Education, Sauerland Hardware, community Slowroll repos, Chrome, Edge, Opera, NordVPN, TeamViewer, AnyDesk, ZeroTier, ROCm, CUDA) with conflict-free priorities (`70`–`115`) and pre-imported GPG keys.
- **10 Verified Flatpak Remotes + DaVinci Resolve Flatpak**: Added live-verified remotes from `boredsquirrel/Flatpak-remotes` (strictly excluding outdated-signature repos) plus the free DaVinci Resolve Flatpak meta-installer bundle.
- **Automated GitHub Releases**: Added `publish-release.sh`, GPG-signed `SHA256SUMS.txt.asc`, scheduled `systemd` timer, and self-hosted GitHub Actions workflow producing `DVD-USB` and `Live` builds.

### Fixed
- Required user creation during DVD installation via AutoYaST `<ask-list>` (removed default user from DVD installs; kept only on Live CD) and disabled `<debug>` trace popups in validation scripts.
- Fixed `"Desktop does not exist"` wallpaper error via `xdg-user-dirs` and pre-created `/etc/skel/{Desktop,Documents,Downloads,Music,Pictures,Videos}`.
- Stripped expired 2022 PGP key block from GitHub CLI repo key (`gh-cli.key`).
- Fixed ProtonUp-Qt reliability with native `protonup-rs`, smart launcher, desktop portals, and retrying first-boot Flatpak setup.
- Unified dark-purple GRUB2-EFI/BIOS theme, animated 3-frame Plymouth & KDE Plasma 6 splash, Fit-Content floating panel, custom ImagineOS Start icon, and cosmic nebula wallpaper; eliminated YaST offline network popup and VMSVGA black screen.
