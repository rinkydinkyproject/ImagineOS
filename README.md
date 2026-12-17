# ImagineOS

**Creation, Gaming & Productivity Linux** based on **openSUSE Tumbleweed-Slowroll** and **KDE Plasma 6** (Wayland), Featuring Euro-Office and the Artcraft launcher as well as various gaming utilities for gamers. Davinci-flatpak is also provided (user downloads the version via the included download/installer tool via the Davinci menu shortcut). The goal is a more Desktop-User friendly environment as well as access to the various 3rd party repos for slowroll (included by default), Librewolf & Helium are the browsers included, BentoPDF is also installed as the default PDF tool (tho Euro-Office has it's own as well). Flatpak and Appimage support are included (Bazaar for Flatpak apps) Myrlyn is installed for package management (similar to YaST for those familiar). 

Cockpit Web Console is pre-installed (socket-activated on-demand at `https://localhost:9090` with Snapper Btrfs snapshots, storage, files, networking, bootloader, and repo modules). Cockpit can be used for system configuration via web browser (YaST is also present for those who require it). For those who like to use a tiling terminal, rttx has been included (which saves sessions and layouts across reboots). For the browsers, Ublock Origin and Sponsorblock have been included. ProtonVPN (since it has a free tier VPN), is also pre-installed for anyone who wishes to use a VPN rather than some potentially sketchy free option. 

The primary goal of this OS is to build on the rock solid base of OpenSuse (Slowroll) while maintaining a rolling cadance, without too much of the bleeding edge. The kernel itself however does stay pretty up to date vs the rest of the slowroll system. This helps keep up with the latest hardware changes and such. 

Check out the website and download links @ https://rinkydinkyproject.github.io/ImagineOS/ 

## Release Editions (DVD-USB vs. Live)
- **`DVD-USB`** (`ImagineOS-<YYYY.MM.DD-HHMM>-DVD-USB-x86_64.iso`): **Installer only (no live desktop)** — boots directly into the 100% offline Stage-1 YaST installer for fast, self-contained installation without needing an internet connection.
- **`Live`** (`ImagineOS-<YYYY.MM.DD-HHMM>-Live-x86_64.iso`): **Live Desktop + Calamares Installer** — boots into a full Live KDE Plasma 6 desktop environment so you can try ImagineOS first, then install to disk using the included **Calamares** GUI installer. *(Live CD Login: username `imagineos`, password `imagineos`.)*

## Highlights
- **Desktop & Branding**: Custom KDE Plasma Desktop theme (KDE Plasma 6), centered floating Fit-Content panel, custom ImagineOS Start icon, animated 3-frame Plymouth & KDE splash, themed GRUB2-EFI/BIOS bootloader & Btrfs snapshot menu.
- **Browsers (Pre-installed Extensions)**: **LibreWolf** (default) and **Helium Browser**, both pre-configured with **uBlock Origin**, **Bitwarden**, and **SponsorBlock**.
- **Productivity & Creative**: **Aerion** (lightweight default email client via Flatpak), **Euro-Office**, **BentoPDF** (100% offline local desktop app), **ArtCraft Launcher** (AppImage), **Strawberry** (audio player), **VLC** (video player with full Packman codecs), and **DaVinci Resolve Flatpak** meta-installer *(note: DaVinci Resolve menu icons appear as placeholders ONLY until DaVinci Resolve itself is installed via the bundled Flatpak installer)*.
- **Gaming Stack**: **Steam**, **Lutris (`0.5.23+`)**, **MangoHud** (32/64-bit), **Goverlay**, **GameMode**, **Wine-Staging**, **Winetricks**, **ProtonUp-Qt** + native **`protonup-rs`**, 32/64-bit Mesa Vulkan.
- **Performance & Hardware-Aware Tuning**: `zstd` ZRAM swap (`zram-generator`), desktop/gaming sysctls (`vm.swappiness=10`, `vm.max_map_count=2147483642`, `kernel.split_lock_mitigate=0`, BBR + FQ networking, raised inotify limits), NVMe/SSD/HDD I/O scheduler udev rules, `irqbalance`, `fstrim.timer`, and automatic hardware-conditional kernel parameters (AMD Ryzen desktop stability & `amd_pstate=active`, AMD GPU overdrive unlock, NVIDIA Wayland KMS/fbdev, low-latency USB audio & NVMe—without affecting Intel/laptop sleep or VMs).
- **Retroactive Hardware Support**: Built-in support for older but still usable/serviceable desktops and laptops—including portable legacy storage/USB/Apple HID initramfs drivers, automatic low-RAM (`< 6 GiB`) tuning, bundled `alsa-firmware`, and opt-in Broadcom (`wl`) Wi-Fi driver installation during setup or first boot.
- **Apps, Packages & Security**: **Myrlyn** (RPM GUI), **Cockpit Web Console** (Progressive Web App for simple system management — Btrfs snapshots, storage, files, repos, and services, also accessible at `https://localhost:9090`), **Bazaar** (Flatpak Store), **Native Qt6 System Updater** (RPMs & Flatpaks), **AppImagePool** (taskbar AppImage store), **Gear Lever** + **AM / AppMan + AM-GUI** (menu) + native FUSE2/FUSE3 AppImage support, **Proton VPN**, **Tailscale** (+ **Trayscale** GUI), **RustDesk** (open-source remote desktop), **RTTX Terminal** + **Konsole**, **43 3rd party RPM repositories** (Slowroll + Packman Full + Tiers 1–3), and **10 verified Flatpak remotes**.

## Download ImagineOS
> **Which ISO should I download?**
> - Choose **`DVD-USB`** if you want a **direct offline installer only** (boots straight to the YaST installer with no live desktop).
> - Choose **`Live`** if you want to **boot into a Live KDE Plasma 6 desktop** to test ImagineOS first and install via **Calamares** *(Live CD Login: `imagineos` / `imagineos`)*.

- **Primary Download (Single Full ISO + Torrent)**: Hosted on **Internet Archive (`archive.org`)** — direct 1-click full ISO downloads linked on every release and on the [ImagineOS Website](https://rinkydinkyproject.github.io/ImagineOS/).
- **Mirror Download (GitHub Releases — Automatic Join & Verify)**: No need to download individual parts manually—use the ImagineOS ISO Downloader to automatically fetch the latest GitHub Release, verify the GPG signature & SHA-256 checksum, reassemble the single `.iso`, and clean up temporary chunks:

### Linux / macOS (1-Line Terminal)
```bash
curl -fsSL https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/tools/download-imagineos.sh | bash
```

### Windows 10 / 11 (1-Line PowerShell)
```powershell
irm https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/tools/download-imagineos.ps1 | iex
```

### Cross-Platform GUI Downloader (Linux / macOS / Windows)
Download and run [`tools/imagineos-downloader.py`](tools/imagineos-downloader.py) (uses Python 3 standard library only—no `pip install` needed; opens a GUI window automatically or runs with `--cli`):
```bash
python3 imagineos-downloader.py
```

## Manual Verification & Reassembly (Advanced)
Because GitHub Releases caps individual assets at 2 GiB, ISOs are split into ~1.9 GB `.part.XX` chunks alongside a GPG-signed `SHA256SUMS.txt`.

### Linux / macOS
```bash
# 1. Verify GPG signature (one-time key import)
gpg --import IMAGINEOS-RELEASE-KEY.asc
gpg --verify SHA256SUMS.txt.asc SHA256SUMS.txt

# 2. Reassemble the ISO and verify its SHA-256 checksum
cat ImagineOS-*-DVD-USB-x86_64.iso.part.* > ImagineOS-DVD-USB-x86_64.iso
sha256sum -c --ignore-missing SHA256SUMS.txt
```

### Windows (Command Prompt)
```cmd
copy /b ImagineOS-*-DVD-USB-x86_64.iso.part.* ImagineOS-DVD-USB-x86_64.iso
certutil -hashfile ImagineOS-DVD-USB-x86_64.iso SHA256
```

## Building Locally
```bash
# Build 100% offline DVD-USB installer ISO
./build-dvd-remaster.sh

# Build KIWI Live + Calamares ISO
./build-kiwi-live.sh

# Build, verify, sign, and publish a GitHub Release
./publish-release.sh --target both
```

## Notes
- **DaVinci Resolve Icons**: ImagineOS pre-bundles the DaVinci Resolve Flatpak meta-installer (`com.blackmagic.Resolve`). Menu icons for DaVinci Resolve appear as placeholders **only** until you launch the installer and complete the DaVinci Resolve installation.

## Credits & Upstream Projects
ImagineOS builds on the incredible work of these open-source projects and communities:

| Project | Category | Website / Repository |
|---|---|---|
| **openSUSE Tumbleweed-Slowroll** | Base Distribution | https://en.opensuse.org/Portal:Slowroll |
| **KDE Plasma 6** | Desktop Environment | https://kde.org/plasma-desktop/ |
| **Packman** | Multimedia & Codecs | https://packman.links2linux.de/ |
| **LibreWolf** | Privacy Web Browser | https://librewolf.net/ · https://codeberg.org/librewolf |
| **Helium Browser** | Privacy Chromium Browser | https://helium.computer/ · https://github.com/imputnet/helium-linux |
| **uBlock Origin** | Content Blocker | https://github.com/gorhill/uBlock |
| **Bitwarden** | Password Manager | https://bitwarden.com/ · https://github.com/bitwarden/clients |
| **SponsorBlock** | YouTube Sponsor Skipper | https://sponsor.ajay.app/ · https://github.com/ajayyy/SponsorBlock |
| **Euro-Office** | Office Suite | https://github.com/Euro-Office/DesktopEditors |
| **Strawberry** | Audio Player & Music Library | https://www.strawberrymusicplayer.org/ · https://github.com/strawberrymusicplayer/strawberry |
| **VLC Media Player** | Cross-Format Video & Media Player | https://www.videolan.org/vlc/ |
| **BentoPDF** | Offline PDF Toolkit | https://github.com/alam00000/bentopdf |
| **ArtCraft Launcher** | Creative Suite Launcher | https://getartcraft.com/ · https://github.com/storytold/craft-launcher |
| **DaVinci Resolve Flatpak** | Video Editor Meta-Installer | https://github.com/night199uk/resolve-flatpak |
| **Myrlyn** | openSUSE Qt6 Package Manager | https://github.com/shundhammer/myrlyn |
| **Cockpit** | Web System Console (Snapshots, Storage, Files, Repos) | https://cockpit-project.org/ · https://github.com/cockpit-project/cockpit |
| **Bazaar** | Flatpak App Store | https://github.com/kolunmi/bazaar |
| **AppImagePool** | AppImage App Store | https://github.com/prateekmedia/appimagepool |
| **Gear Lever** | AppImage Manager | https://github.com/mijorus/gearlever |
| **AM / AppMan & AM-GUI** | AppImage Database & GUI | https://github.com/ivan-hc/AM · https://github.com/Shikakiben/AM-GUI |
| **HTML5 UP (Hyperspace)** | Website Template by AJ (aj@lkn.io \| @ajlkn, CCA 3.0) | https://html5up.net/hyperspace |
| **Proton VPN** | VPN Client | https://protonvpn.com/ · https://github.com/ProtonVPN/proton-vpn-gtk-app |
| **Tailscale & Trayscale** | Mesh VPN & System Tray GUI | https://tailscale.com/ · https://github.com/tailscale/tailscale · https://github.com/DeedleFake/trayscale |
| **RustDesk** | Open-Source Remote Desktop | https://rustdesk.com/ · https://github.com/rustdesk/rustdesk |
| **rttx** | Rust/GTK4 Tiling Terminal | https://github.com/IllyaYalovyy/rttx |
| **Lutris** | Open Gaming Platform | https://lutris.net/ · https://github.com/lutris/lutris |
| **ProtonUp-Qt** | Compatibility Tool Manager | https://github.com/DavidoTek/ProtonUp-Qt |
| **protonup-rs** | Rust Compatibility Tool CLI | https://github.com/auyer/protonup-rs |
| **MangoHud & Goverlay** | Gaming HUD & Config GUI | https://github.com/flightlessmango/MangoHud · https://github.com/benjamimgois/goverlay |
| **Feral GameMode** | Gaming Performance Daemon | https://github.com/FeralInteractive/gamemode |
| **Wine & Winetricks** | Windows Compatibility Layer | https://www.winehq.org/ · https://github.com/Winetricks/winetricks |
| **Calamares** | Live System Installer | https://calamares.io/ · https://github.com/calamares/calamares |
| **KIWI NG & mksusecd** | ISO Build Tooling | https://github.com/OSInside/kiwi · https://github.com/openSUSE/mksusecd |
| **Flathub & Flatpak-remotes** | Flatpak Ecosystem | https://flathub.org/ · https://github.com/boredsquirrel/Flatpak-remotes |

## Support / Donations
Donations are welcome and help cover the time and effort put into ImagineOS—buys a beer or a cup of coffee (depending on which I'm feeling and the time of day). **This project will remain free for all regardless.**

| Platform | Handle / Link | Scan QR |
|---|---|---|
| **Cash App** | [`$rinkydinkyproject`](https://cash.app/$rinkydinkyproject) | <img src="website/images/qr-cashapp.png" alt="Cash App $rinkydinkyproject QR Code" width="120" /> |
| **PayPal** | [`@tonyserrata`](https://paypal.me/tonyserrata) | <img src="website/images/qr-paypal.png" alt="PayPal @tonyserrata QR Code" width="120" /> |
| **Venmo** | [`@AntonioSerrata`](https://venmo.com/u/AntonioSerrata) | <img src="website/images/qr-venmo.png" alt="Venmo @AntonioSerrata QR Code" width="120" /> |
| **Liberapay** *(International)* | [<img alt="Donate using Liberapay" src="https://liberapay.com/assets/widgets/donate.svg">](https://liberapay.com/rinkydinkyproject/donate) | <img src="website/images/qr-liberapay.png" alt="Liberapay rinkydinkyproject QR Code" width="120" /> |

## Licensing & Trademark Notice
- ImagineOS scripts, themes, System Updater, Boot Optimizer, and configuration overlays are open source (**GPL-3.0-or-later**). See [`LICENSES.md`](LICENSES.md) for full third-party component licenses and upstream source code links.
- Patent-encumbered multimedia codecs (`vlc-codecs` / Packman FFmpeg) are **not** bundled inside ImagineOS installation ISOs; installed systems include a one-click first-boot **Install Media Codecs** prompt to fetch them on demand.
- **Trademark Notice**: ImagineOS is an independent project based on openSUSE Slowroll and is not affiliated with or endorsed by SUSE LLC or the openSUSE Project.
