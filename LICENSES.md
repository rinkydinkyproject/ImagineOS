# ImagineOS Licensing & Upstream Source Code

ImagineOS build scripts, configuration overlays, themes, the Qt6 System Updater, the Adaptive Boot Optimizer, and custom desktop helpers are licensed under the **GNU General Public License v3.0 or later (GPL-3.0-or-later)**.

## Trademark Notice
ImagineOS is an independent Linux distribution project based on **openSUSE Slowroll** and is **not affiliated with, sponsored by, or endorsed by SUSE LLC or the openSUSE Project**. All third-party product names, logos, and trademarks are the property of their respective owners.

## Patent-Clean ISO Policy
To avoid redistributing software-patent-encumbered multimedia binaries inside ISO installation media, Packman codecs (`vlc-codecs`, patented FFmpeg/H.264/HEVC decoders) are **excluded** from ImagineOS ISOs. On first desktop boot (or anytime via **Install Media Codecs** in the Application Menu), users may optionally install extra multimedia codecs directly from Packman Essentials and Cisco OpenH264.

## Upstream Component Licenses & Source Code
In accordance with GPL, LGPL, AGPL, MPL, MIT, Apache-2.0, and CCA-3.0 license requirements, corresponding source code for bundled components is available from their upstream repositories (and all ImagineOS patches/wrappers are published in this repository):

| Component | License | Upstream Source |
|---|---|---|
| **openSUSE Slowroll & Base Packages** | GPL / LGPL / MIT / Apache-2.0 / MPL | https://build.opensuse.org/ · https://download.opensuse.org/slowroll/ |
| **KDE Plasma 6 & KDE Gear** | GPL-2.0+ / LGPL-2.1+ | https://invent.kde.org/ |
| **Cockpit Web Console** | LGPL-2.1-or-later | https://github.com/cockpit-project/cockpit |
| **Calamares Installer** | GPL-3.0-or-later | https://github.com/calamares/calamares |
| **Myrlyn** | GPL-2.0-only | https://github.com/shundhammer/myrlyn |
| **LibreWolf** | MPL-2.0 | https://codeberg.org/librewolf/source |
| **Helium Browser** | GPL-3.0 + BSD-3-Clause | https://github.com/imputnet/helium-linux |
| **Euro-Office Desktop Editors** | AGPL-3.0 | https://github.com/Euro-Office/DesktopEditors |
| **BentoPDF** | AGPL-3.0 | https://github.com/alam00000/bentopdf |
| **ArtCraft Launcher** | MIT / Apache-2.0 | https://github.com/storytold/artcraft-launcher |
| **RTTX Terminal** | GPL-3.0-or-later / Apache-2.0 / MIT | https://github.com/IllyaYalovyy/rttx |
| **RustDesk** | GPL-3.0 | https://github.com/rustdesk/rustdesk |
| **AM / AppMan & AM-GUI** | GPL-3.0 | https://github.com/ivan-hc/AM · https://github.com/Shikakiben/AM-GUI |
| **Lutris / GOverlay / MangoHud / GameMode** | GPL-3.0+ / MIT / BSD-3 | https://github.com/lutris/lutris · https://github.com/benjamimgois/goverlay · https://github.com/flightlessmango/MangoHud · https://github.com/FeralInteractive/gamemode |
| **Proton VPN & Tailscale** | GPL-3.0+ / BSD-3 / Apache-2.0 | https://github.com/ProtonVPN · https://github.com/tailscale/tailscale |
| **DaVinci Resolve Flatpak Installer** | Open-Source Wrapper (user downloads Blackmagic binary directly) | https://github.com/pobthebuilder/resolve-flatpak |
| **Steam Bootstrapper (`steam` RPM)** | SUSE-Freeware (bootstrapper script; Valve client downloaded by user on first launch) | https://store.steampowered.com/subscriber_agreement/ |
| **Website Template (HTML5 UP Hyperspace)** | CCA 3.0 by AJ (`aj@lkn.io` / `@ajlkn`) | https://html5up.net/hyperspace |
