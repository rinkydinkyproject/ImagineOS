# ImagineOS

**Gaming & Productivity Linux** based on **openSUSE Tumbleweed-Slowroll** and **KDE Plasma 6** (Wayland), featuring an end-to-end dark-purple ImagineOS visual identity from GRUB2 and animated Plymouth boot splash through SDDM, animated KDE Plasma 6 splash, and desktop.

## Release Editions
- **`DVD-USB`** (`ImagineOS-<YYYY.MM.DD-HHMM>-DVD-USB-x86_64.iso`): 100% offline-installable Stage-1 AutoYaST installer with required user creation (no default user on installed systems).
- **`Live`** (`ImagineOS-<YYYY.MM.DD-HHMM>-Live-x86_64.iso`): Bootable Live KDE Plasma 6 desktop with the Calamares GUI installer.

## Highlights
- **Desktop & Branding**: KDE Plasma 6 Dark Mode (`#7c3aed` dark-purple accent), centered floating Fit-Content panel, custom ImagineOS Start icon, animated 3-frame Plymouth & KDE splash, themed GRUB2-EFI/BIOS bootloader & Btrfs snapshot menu.
- **Browsers (Pre-installed Extensions)**: **LibreWolf** (default) and **Helium Browser**, both pre-configured with **uBlock Origin**, **Bitwarden**, and **SponsorBlock**.
- **Productivity & Creative**: **Euro-Office**, **BentoPDF** (100% offline local desktop app), **ArtCraft Launcher** (AppImage), and **DaVinci Resolve Flatpak** meta-installer.
- **Gaming Stack**: **Steam**, **Lutris**, **MangoHud** (32/64-bit), **Goverlay**, **GameMode**, **Wine-Staging**, **Winetricks**, **ProtonUp-Qt** + native **`protonup-rs`**, 32/64-bit Mesa Vulkan.
- **Apps, Packages & Security**: **Myrlyn** (RPM GUI), **Bazaar** (Flatpak Store), **Pure Qt6 GUI System Updater** (no terminal), **Gear Lever** + native FUSE2/FUSE3 AppImage support, **Proton VPN**, **`rttx`** tiling terminal + **Konsole**, **43 pre-trusted RPM repositories** (Slowroll + Packman Full + Tiers 1–3), and **10 verified Flatpak remotes**.

## Verifying & Reassembling GitHub Release ISOs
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
