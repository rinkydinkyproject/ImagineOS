#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${PROJECT_DIR}/distro.conf"

CACHE_DIR="${PROJECT_DIR}/cache"
RPM_CACHE="${CACHE_DIR}/rpms"
mkdir -p "$RPM_CACHE"

REFRESH=0
EXTRAS_MAX_AGE_SECS="${EXTRAS_MAX_AGE_SECS:-43200}"
REFRESH_STAMP="${CACHE_DIR}/.last_refresh"
if [[ "${1:-}" == "--refresh" ]]; then
    REFRESH=1
elif [[ "${1:-}" != "--no-refresh" ]]; then
    NOW_EPOCH="$(date +%s)"
    LAST_EPOCH="$(cat "$REFRESH_STAMP" 2>/dev/null || echo 0)"
    if [[ $(( NOW_EPOCH - LAST_EPOCH )) -ge "$EXTRAS_MAX_AGE_SECS" ]]; then
        echo "[*] Extras cache is older than $(( EXTRAS_MAX_AGE_SECS / 3600 ))h — refreshing latest upstream extras..."
        REFRESH=1
    fi
fi

resolve_github_asset() {
    local repo="$1"
    local pattern="$2"
    local fallback="$3"
    local url=""

    url="$(curl -fsSL --max-time 15 "https://api.github.com/repos/${repo}/releases/latest" 2>/dev/null \
        | python3 -c "
import sys, json, re
try:
    d = json.load(sys.stdin)
    pat = re.compile(sys.argv[1], re.I)
    for a in d.get('assets', []):
        if pat.search(a.get('name', '')):
            print(a['browser_download_url'])
            break
except Exception:
    pass
" "$pattern" || true)"

    if [[ -n "$url" ]]; then
        echo "$url"
    else
        echo "$fallback"
    fi
}

EURO_RPM="${RPM_CACHE}/euro-office.rpm"
HELIUM_TAR="${CACHE_DIR}/helium-linux.tar.xz"

if [[ "$REFRESH" -eq 1 || ! -s "$EURO_RPM" ]]; then
    EURO_URL="$(resolve_github_asset "$EURO_OFFICE_GITHUB_REPO" 'x86_64\.rpm$' "$EURO_OFFICE_FALLBACK_URL")"
    echo "[*] Downloading Euro-Office RPM: ${EURO_URL}"
    curl -fL --retry 3 -o "${EURO_RPM}.tmp" "$EURO_URL"
    mv "${EURO_RPM}.tmp" "$EURO_RPM"
else
    echo "[*] Using cached Euro-Office RPM: ${EURO_RPM} (pass --refresh to update)"
fi

if [[ "$REFRESH" -eq 1 || ! -s "$HELIUM_TAR" ]]; then
    HELIUM_URL="$(resolve_github_asset "$HELIUM_GITHUB_REPO" 'x86_64_linux\.tar\.xz$' "$HELIUM_FALLBACK_URL")"
    echo "[*] Downloading Helium Browser tarball: ${HELIUM_URL}"
    curl -fL --retry 3 -o "${HELIUM_TAR}.tmp" "$HELIUM_URL"
    mv "${HELIUM_TAR}.tmp" "$HELIUM_TAR"
else
    echo "[*] Using cached Helium Browser tarball: ${HELIUM_TAR} (pass --refresh to update)"
fi

echo "[+] Extras ready:"
ls -lh "$EURO_RPM" "$HELIUM_TAR"

# Pre-fetch DaVinci Resolve Flatpak meta-installer bundle (pobthebuilder/resolve-flatpak -> night199uk/resolve-flatpak)
DAVINCI_FLATPAK="${CACHE_DIR}/davinci-resolve.flatpak"
if [[ "$REFRESH" -eq 1 || ! -s "$DAVINCI_FLATPAK" ]]; then
    DAVINCI_URL="$(resolve_github_asset "pobthebuilder/resolve-flatpak" '^davinci-resolve\.flatpak$' "https://github.com/night199uk/resolve-flatpak/releases/download/v0.0.14/davinci-resolve.flatpak")"
    echo "[*] Downloading DaVinci Resolve Flatpak bundle: ${DAVINCI_URL}"
    curl -fL --retry 3 -o "${DAVINCI_FLATPAK}.tmp" "$DAVINCI_URL"
    mv "${DAVINCI_FLATPAK}.tmp" "$DAVINCI_FLATPAK"
else
    echo "[*] Using cached DaVinci Resolve Flatpak bundle: ${DAVINCI_FLATPAK}"
fi

# Pre-fetch BentoPDF compiled static production bundle (alam00000/bentopdf)
BENTOPDF_ZIP="${CACHE_DIR}/bentopdf-dist.zip"
if [[ "$REFRESH" -eq 1 || ! -s "$BENTOPDF_ZIP" ]]; then
    BENTOPDF_URL="$(resolve_github_asset "alam00000/bentopdf" '^dist-[0-9].*\.zip$' "https://github.com/alam00000/bentopdf/releases/download/v2.8.12/dist-2.8.12.zip")"
    echo "[*] Downloading BentoPDF compiled bundle: ${BENTOPDF_URL}"
    curl -fL --retry 3 -o "${BENTOPDF_ZIP}.tmp" "$BENTOPDF_URL"
    mv "${BENTOPDF_ZIP}.tmp" "$BENTOPDF_ZIP"
else
    echo "[*] Using cached BentoPDF bundle: ${BENTOPDF_ZIP}"
fi

# Pre-fetch ArtCraft Launcher AppImage (storytold/craft-launcher)
ARTCRAFT_APPIMG="${CACHE_DIR}/artcraft-launcher.AppImage"
if [[ "$REFRESH" -eq 1 || ! -s "$ARTCRAFT_APPIMG" ]]; then
    ARTCRAFT_URL="$(resolve_github_asset "storytold/craft-launcher" 'linux-x86_64\.AppImage$' "https://github.com/storytold/craft-launcher/releases/download/v0.20.7/artcraft-launcher-0.20.7-linux-x86_64.AppImage")"
    echo "[*] Downloading ArtCraft Launcher AppImage: ${ARTCRAFT_URL}"
    curl -fL --retry 3 -o "${ARTCRAFT_APPIMG}.tmp" "$ARTCRAFT_URL"
    chmod +x "${ARTCRAFT_APPIMG}.tmp"
    mv "${ARTCRAFT_APPIMG}.tmp" "$ARTCRAFT_APPIMG"
else
    echo "[*] Using cached ArtCraft Launcher AppImage: ${ARTCRAFT_APPIMG}"
fi

# Pre-fetch AM-GUI AppImage (Shikakiben/AM-GUI) & AM/AppMan CLI (ivan-hc/AM)
AMGUI_APPIMG="${CACHE_DIR}/am-gui.AppImage"
if [[ "$REFRESH" -eq 1 || ! -s "$AMGUI_APPIMG" ]]; then
    AMGUI_URL="$(resolve_github_asset "Shikakiben/AM-GUI" 'x86_64\.AppImage$' "https://github.com/Shikakiben/AM-GUI/releases/download/1.0.2%402026-10-10_1791651228/AM-GUI-1.0.2-anylinux-x86_64.AppImage")"
    echo "[*] Downloading AM-GUI AppImage: ${AMGUI_URL}"
    curl -fL --retry 3 -o "${AMGUI_APPIMG}.tmp" "$AMGUI_URL"
    chmod +x "${AMGUI_APPIMG}.tmp"
    mv "${AMGUI_APPIMG}.tmp" "$AMGUI_APPIMG"
else
    echo "[*] Using cached AM-GUI AppImage: ${AMGUI_APPIMG}"
fi

AM_CLI_TAR="${CACHE_DIR}/am-cli.tar.gz"
if [[ "$REFRESH" -eq 1 || ! -s "$AM_CLI_TAR" ]]; then
    echo "[*] Downloading AM / AppMan CLI bundle (ivan-hc/AM)..."
    curl -fL --retry 3 -o "${AM_CLI_TAR}.tmp" "https://github.com/ivan-hc/AM/archive/refs/heads/main.tar.gz"
    mv "${AM_CLI_TAR}.tmp" "$AM_CLI_TAR"
else
    echo "[*] Using cached AM / AppMan CLI bundle: ${AM_CLI_TAR}"
fi

# Pre-fetch rttx tiling terminal emulator RPM (IllyaYalovyy/rttx)
RTTX_RPM="${RPM_CACHE}/rttx.rpm"
if [[ "$REFRESH" -eq 1 || ! -s "$RTTX_RPM" ]]; then
    RTTX_URL="$(resolve_github_asset "IllyaYalovyy/rttx" 'x86_64\.rpm$' "https://github.com/IllyaYalovyy/rttx/releases/download/v1.1.6/rttx-1.1.6-1.fc43.x86_64.rpm")"
    echo "[*] Downloading rttx RPM: ${RTTX_URL}"
    curl -fL --retry 3 -o "${RTTX_RPM}.tmp" "$RTTX_URL"
    mv "${RTTX_RPM}.tmp" "$RTTX_RPM"
else
    echo "[*] Using cached rttx RPM: ${RTTX_RPM}"
fi

# Pre-fetch RustDesk native openSUSE RPM (rustdesk/rustdesk)
RUSTDESK_RPM="${RPM_CACHE}/rustdesk-suse.rpm"
if [[ "$REFRESH" -eq 1 || ! -s "$RUSTDESK_RPM" ]]; then
    RUSTDESK_URL="$(resolve_github_asset "rustdesk/rustdesk" 'x86_64-suse\.rpm$' "https://github.com/rustdesk/rustdesk/releases/download/1.5.3/rustdesk-1.5.3-0.x86_64-suse.rpm")"
    echo "[*] Downloading RustDesk openSUSE RPM: ${RUSTDESK_URL}"
    curl -fL --retry 3 -o "${RUSTDESK_RPM}.tmp" "$RUSTDESK_URL"
    mv "${RUSTDESK_RPM}.tmp" "$RUSTDESK_RPM"
else
    echo "[*] Using cached RustDesk openSUSE RPM: ${RUSTDESK_RPM}"
fi

# Pre-fetch browser extensions for offline & zero-interaction pre-installation (uBlock Origin, Bitwarden, SponsorBlock)
EXT_LW_DIR="${CACHE_DIR}/extensions/librewolf"
EXT_CR_DIR="${CACHE_DIR}/extensions/chromium"
mkdir -p "$EXT_LW_DIR" "$EXT_CR_DIR"

declare -A LW_EXTS=(
    ["uBlock0@raymondhill.net.xpi"]="https://addons.mozilla.org/firefox/downloads/latest/ublock-origin/latest.xpi"
    ["{446900e4-71c2-419f-a6a7-df9c091e268b}.xpi"]="https://addons.mozilla.org/firefox/downloads/latest/bitwarden-password-manager/latest.xpi"
    ["sponsorBlocker@ajay.app.xpi"]="https://addons.mozilla.org/firefox/downloads/latest/sponsorblock/latest.xpi"
    ["{76aabc99-c1a8-4c1e-832b-d4f2941d5a7a}.xpi"]="https://addons.mozilla.org/firefox/downloads/latest/catppuccin-mocha-mauve-git/latest.xpi"
)
for xpi in "${!LW_EXTS[@]}"; do
    out="${EXT_LW_DIR}/${xpi}"
    if [[ "$REFRESH" -eq 1 || ! -s "$out" ]]; then
        echo "[*] Fetching LibreWolf extension: ${xpi}"
        curl -fsSL --retry 3 -o "${out}.tmp" "${LW_EXTS[$xpi]}" && mv "${out}.tmp" "$out" || rm -f "${out}.tmp"
    fi
done

declare -A CR_EXTS=(
    ["nngceckbapebfimnlniiiahkandclblb"]="Bitwarden"
    ["mnjggcdmjocbbbhaepdhchncahnbgone"]="SponsorBlock"
)
for ext_id in "${!CR_EXTS[@]}"; do
    out="${EXT_CR_DIR}/${ext_id}.crx"
    if [[ "$REFRESH" -eq 1 || ! -s "$out" ]]; then
        echo "[*] Fetching Helium/Chromium extension: ${CR_EXTS[$ext_id]} (${ext_id})"
        cws_url="https://clients2.google.com/service/update2/crx?response=redirect&prodversion=135.0.0.0&acceptformat=crx2,crx3&x=id%3D${ext_id}%26uc"
        curl -fsSL --retry 3 -o "${out}.tmp" "$cws_url" && mv "${out}.tmp" "$out" || rm -f "${out}.tmp"
    fi
done

# Pre-fetch official ProtonUp-Qt 128x128 icon & extract BentoPDF + ArtCraft icons
PUPGUI_ICON="${PROJECT_DIR}/assets/protonup-qt.png"
mkdir -p "${PROJECT_DIR}/assets"
if [[ "$REFRESH" -eq 1 || ! -s "$PUPGUI_ICON" ]]; then
    echo "[*] Fetching ProtonUp-Qt icon..."
    curl -fsSL --retry 3 -o "${PUPGUI_ICON}.tmp" "https://dl.flathub.org/media/net/davidotek/pupgui2/cb80abc806d40793dec0412c81f83c68/icons/128x128/net.davidotek.pupgui2.png" \
        && mv "${PUPGUI_ICON}.tmp" "$PUPGUI_ICON" || rm -f "${PUPGUI_ICON}.tmp"
fi

BENTO_ICON="${PROJECT_DIR}/assets/bentopdf.png"
if [[ -s "$BENTOPDF_ZIP" && ( "$REFRESH" -eq 1 || ! -s "$BENTO_ICON" ) ]]; then
    unzip -p "$BENTOPDF_ZIP" "images/favicon-512x512.png" > "${BENTO_ICON}.tmp" 2>/dev/null \
        && mv "${BENTO_ICON}.tmp" "$BENTO_ICON" || rm -f "${BENTO_ICON}.tmp"
fi

ARTCRAFT_ICON="${PROJECT_DIR}/assets/artcraft-launcher.png"
if [[ -s "$ARTCRAFT_APPIMG" && ( "$REFRESH" -eq 1 || ! -s "$ARTCRAFT_ICON" ) ]]; then
    AC_TMP="$(mktemp -d)"
    (cd "$AC_TMP" && "$ARTCRAFT_APPIMG" --appimage-extract "*.png" >/dev/null 2>&1 || true)
    FOUND_AC_ICON="$(find "$AC_TMP/squashfs-root" -maxdepth 3 -name "*.png" 2>/dev/null | head -n 1 || true)"
    if [[ -n "$FOUND_AC_ICON" && -s "$FOUND_AC_ICON" ]]; then
        cp -f "$FOUND_AC_ICON" "$ARTCRAFT_ICON"
    fi
    rm -rf "$AC_TMP"
fi

AIP_ICON="${PROJECT_DIR}/assets/appimagepool.png"
if [[ "$REFRESH" -eq 1 || ! -s "$AIP_ICON" ]]; then
    echo "[*] Fetching AppImagePool icon..."
    curl -fsSL --retry 3 -o "${AIP_ICON}.tmp" "https://dl.flathub.org/media/io/github/prateekmedia.appimagepool/d4f5b376747061df72140daffd9d1b8c/icons/128x128/io.github.prateekmedia.appimagepool.png" \
        && mv "${AIP_ICON}.tmp" "$AIP_ICON" || rm -f "${AIP_ICON}.tmp"
fi

AMGUI_ICON="${PROJECT_DIR}/assets/am-gui.png"
if [[ -s "$AMGUI_APPIMG" && ( "$REFRESH" -eq 1 || ! -s "$AMGUI_ICON" ) ]]; then
    AMG_TMP="$(mktemp -d)"
    (cd "$AMG_TMP" && "$AMGUI_APPIMG" --appimage-extract "*.png" >/dev/null 2>&1 || true)
    FOUND_AMG_ICON="$(find "$AMG_TMP/squashfs-root" -maxdepth 4 -name "*.png" 2>/dev/null | head -n 1 || true)"
    if [[ -n "$FOUND_AMG_ICON" && -s "$FOUND_AMG_ICON" ]]; then
        cp -f "$FOUND_AMG_ICON" "$AMGUI_ICON"
    else
        curl -fsSL --retry 3 -o "${AMGUI_ICON}.tmp" "https://raw.githubusercontent.com/ivan-hc/AM/main/logo.png" \
            && mv "${AMGUI_ICON}.tmp" "$AMGUI_ICON" || rm -f "${AMGUI_ICON}.tmp"
    fi
    rm -rf "$AMG_TMP"
fi

# Pre-fetch GPG signing keys for ALL configured zypper repos (pre-trusted offline via rpm --import)
GPG_CACHE="${CACHE_DIR}/gpg-keys"
mkdir -p "$GPG_CACHE"
declare -A REPO_GPG_KEYS=(
    # Core Slowroll + Base 3rd-party
    ["slowroll-oss.key"]="https://download.opensuse.org/slowroll/repo/oss/repodata/repomd.xml.key"
    ["slowroll-update.key"]="https://download.opensuse.org/update/slowroll/repo/oss/repodata/repomd.xml.key"
    ["packman.key"]="https://ftp.gwdg.de/pub/linux/misc/packman/suse/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["games-tools.key"]="https://download.opensuse.org/repositories/games:/tools/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["games.key"]="https://download.opensuse.org/repositories/games/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["emulators.key"]="https://download.opensuse.org/repositories/Emulators/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["multimedia-apps.key"]="https://download.opensuse.org/repositories/multimedia:/apps/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["openh264.key"]="https://codecs.opensuse.org/openh264/openSUSE_Tumbleweed/repodata/repomd.xml.key"
    ["librewolf.key"]="https://rpm.librewolf.net/pubkey.gpg"

    # Tier 1: Native Slowroll OBS + Hardware & Standalone Vendor
    ["hardware.key"]="https://download.opensuse.org/repositories/hardware/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["hardware-razer.key"]="https://download.opensuse.org/repositories/hardware:/razer/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["graphics.key"]="https://download.opensuse.org/repositories/graphics/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["multimedia-proaudio.key"]="https://download.opensuse.org/repositories/multimedia:/proaudio/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["virtualization.key"]="https://download.opensuse.org/repositories/Virtualization/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["filesystems.key"]="https://download.opensuse.org/repositories/filesystems/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["signal.key"]="https://download.opensuse.org/repositories/network:/im:/signal/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["nvidia.key"]="https://download.nvidia.com/opensuse/tumbleweed/repodata/repomd.xml.key"
    ["vscodium.key"]="https://gitlab.com/paulcarroty/vscodium-deb-rpm-repo/-/raw/master/pub.gpg"
    ["microsoft.key"]="https://packages.microsoft.com/keys/microsoft.asc"
    ["tailscale.key"]="https://pkgs.tailscale.com/stable/opensuse/tumbleweed/repo.gpg"
    ["mullvad.key"]="https://repository.mullvad.net/rpm/mullvad-keyring.asc"
    ["1password.key"]="https://downloads.1password.com/linux/keys/1password.asc"
    ["gh-cli.key"]="https://cli.github.com/packages/githubcli-archive-keyring.asc"
    ["sublime-text.key"]="https://download.sublimetext.com/sublimehq-rpm-pub.gpg"
    ["brave.key"]="https://brave-browser-rpm-release.s3.brave.com/brave-core.asc"
    ["vivaldi.key"]="https://repo.vivaldi.com/archive/linux_signing_key.pub"

    # Tier 2: Native Slowroll Community & Niche OBS
    ["devel-tools.key"]="https://download.opensuse.org/repositories/devel:/tools/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["science.key"]="https://download.opensuse.org/repositories/science/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["education.key"]="https://download.opensuse.org/repositories/Education/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["sauerland-hardware.key"]="https://download.opensuse.org/repositories/home:/Sauerland:/hardware/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["home-ecsos.key"]="https://download.opensuse.org/repositories/home:/ecsos/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["home-dead-mozay.key"]="https://download.opensuse.org/repositories/home:/Dead_Mozay/openSUSE_Slowroll/repodata/repomd.xml.key"
    ["home-kamikazow.key"]="https://download.opensuse.org/repositories/home:/KAMiKAZOW/openSUSE_Slowroll/repodata/repomd.xml.key"

    # Tier 3: Proprietary / Compute Vendor
    ["google-chrome.key"]="https://dl.google.com/linux/linux_signing_key.pub"
    ["opera.key"]="https://rpm.opera.com/rpmrepo.key"
    ["nordvpn.key"]="https://repo.nordvpn.com/gpg/nordvpn_public.asc"
    ["teamviewer.key"]="https://linux.teamviewer.com/pubkey/currentkey.asc"
    ["anydesk.key"]="https://keys.anydesk.com/repos/RPM-GPG-KEY"
    ["zerotier.key"]="https://raw.githubusercontent.com/zerotier/ZeroTierOne/main/doc/contact%40zerotier.com.gpg"
    ["amd-rocm.key"]="https://repo.radeon.com/rocm/rocm.gpg.key"
    ["nvidia-cuda.key"]="https://developer.download.nvidia.com/compute/cuda/repos/opensuse15/x86_64/D42D0685.pub"
)
for kname in "${!REPO_GPG_KEYS[@]}"; do
    kout="${GPG_CACHE}/${kname}"
    if [[ "$REFRESH" -eq 1 || ! -s "$kout" ]]; then
        echo "[*] Fetching repo GPG key: ${kname}"
        curl -fsSL --retry 3 -o "${kout}.tmp" "${REPO_GPG_KEYS[$kname]}" && mv "${kout}.tmp" "$kout" || rm -f "${kout}.tmp"
    fi
done

# Strip any expired PGP key blocks from gh-cli.key so zypper never warns about the expired 2022 GitHub CLI key
if [[ -s "${GPG_CACHE}/gh-cli.key" ]] && command -v gpg >/dev/null 2>&1; then
    GPG_TMP="$(mktemp -d)"
    chmod 700 "$GPG_TMP"
    if gpg --homedir "$GPG_TMP" --batch --import "${GPG_CACHE}/gh-cli.key" >/dev/null 2>&1; then
        ACTIVE_FPRS="$(gpg --homedir "$GPG_TMP" --batch --with-colons --list-keys 2>/dev/null | awk -F: '$1=="pub" && $2!="e" && $2!="r" {want=1; next} want && $1=="fpr" {print $10; want=0}')"
        if [[ -n "$ACTIVE_FPRS" ]]; then
            # shellcheck disable=SC2086
            gpg --homedir "$GPG_TMP" --batch --armor --export $ACTIVE_FPRS > "${GPG_CACHE}/gh-cli.key.clean" 2>/dev/null || true
            if [[ -s "${GPG_CACHE}/gh-cli.key.clean" ]]; then
                mv "${GPG_CACHE}/gh-cli.key.clean" "${GPG_CACHE}/gh-cli.key"
            else
                rm -f "${GPG_CACHE}/gh-cli.key.clean"
            fi
        fi
    fi
    rm -rf "$GPG_TMP"
fi

# Ensure Vivaldi Package Composer KEY12 (7C7CB2D56F7D2A950BCCAB4EBCE0DE545220E3E9) is bundled alongside KEY11
if [[ -s "${GPG_CACHE}/vivaldi.key" ]] && ! gpg --show-keys "${GPG_CACHE}/vivaldi.key" 2>/dev/null | grep -qi "7C7CB2D56F7D2A950BCCAB4EBCE0DE545220E3E9"; then
    if curl -fsSL --max-time 15 "https://keyserver.ubuntu.com/pks/lookup?op=get&search=0x7c7cb2d56f7d2a950bccab4ebce0de545220e3e9" -o /tmp/vivaldi-k12.asc 2>/dev/null; then
        { echo ""; cat /tmp/vivaldi-k12.asc; } >> "${GPG_CACHE}/vivaldi.key"
        rm -f /tmp/vivaldi-k12.asc
    fi
fi

# Pre-fetch Endless OS Flatpak GPG keyring (for eos-apps & eos-sdk remotes)
EOS_KEY="${CACHE_DIR}/eos-flatpak-keyring.gpg"
if [[ "$REFRESH" -eq 1 || ! -s "$EOS_KEY" ]]; then
    echo "[*] Fetching Endless OS Flatpak GPG keyring..."
    curl -fsSL --retry 3 -o "${EOS_KEY}.tmp" "https://origin.ostree.endlessm.com/keys/eos-flatpak-keyring.gpg" \
        && mv "${EOS_KEY}.tmp" "$EOS_KEY" || rm -f "${EOS_KEY}.tmp"
fi

# Pre-fetch LibreWolf RPM via parallel range requests (rpm.librewolf.net throttles single connections)
LW_RPM_NAME="librewolf-161.0-1-linux-x86_64-rpm.rpm"
LW_CACHE="${RPM_CACHE}/${LW_RPM_NAME}"
if [[ "$REFRESH" -eq 1 || ! -s "$LW_CACHE" ]]; then
    echo "[*] Pre-fetching LibreWolf RPM via parallel HTTP range requests..."
    python3 - "https://rpm.librewolf.net/pool/${LW_RPM_NAME}" "$LW_CACHE" <<'PYEOF' || true
import sys, os, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
url, out = sys.argv[1], sys.argv[2]
with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=20) as resp:
    total = int(resp.headers['Content-Length'])
chunk = 2 * 1024 * 1024
ranges = [(i, min(i + chunk - 1, total - 1)) for i in range(0, total, chunk)]
tmp = out + ".part"
with open(tmp, "wb") as f: f.truncate(total)
def fetch(r):
    s, e = r
    for a in range(5):
        try:
            req = urllib.request.Request(url, headers={'Range': f'bytes={s}-{e}'})
            with urllib.request.urlopen(req, timeout=60) as resp: data = resp.read()
            if len(data) != (e - s + 1): raise RuntimeError("short read")
            with open(tmp, "r+b") as f: f.seek(s); f.write(data)
            return
        except Exception:
            if a == 4: raise
            time.sleep(1)
with ThreadPoolExecutor(max_workers=24) as ex:
    for fut in [ex.submit(fetch, r) for r in ranges]: fut.result()
os.replace(tmp, out)
PYEOF
fi
date +%s > "$REFRESH_STAMP"
