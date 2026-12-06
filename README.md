# ImagineOS

**Gaming & Productivity Linux** based on **openSUSE Tumbleweed-Slowroll** and **KDE Plasma 6** (Wayland), Featuring Euro-Office and the Artcraft launcher as well as various gaming utilities for gamers. Davinci-flatpak is also provided (user downloads the version via the included download/installer tool via the Davinci menu shortcut). The goal is a more Desktop-User friendly environment as well as access to the various 3rd party repos for slowroll (included by default), Librewolf & Helium are the browsers included, BentoPDF is also installed as the default PDF tool (tho Euro-Office has it's own as well). Flatpak and Appimage support are included (Bazaar for Flatpak apps) Myrlyn is installed for package management (similar to YaST for those familiar). Cockpit support coming in a release very soon. For those who like to use a tiling terminal, rttx has been included (which saves sessions and layouts across reboots). For the browsers, Ublock and Sponsorblock have been included. ProtonVPN (since it has a free tier VPN), is also pre-installed for anyone who wishes to use a VPN rather than some potentially sketchy free option. 
The primary goal of this OS is to build on the rock solid base of OpenSuse (Slowroll) while maintaining a rolling cadance, without too much of the bleeding edge. The kernel itself however does stay pretty up to date vs the rest of the slowroll system. This helps keep up with the latest hardware changes and such. 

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
