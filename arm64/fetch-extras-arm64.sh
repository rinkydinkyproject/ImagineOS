#!/usr/bin/env bash
# ==============================================================================
# ImagineOS ARM64 (aarch64) Native Upstream Extras Fetcher
# Downloads native aarch64 binaries for Euro-Office, Helium, ArtCraft Launcher,
# AM-GUI, RustDesk, plus arch-independent BentoPDF, AM-CLI, and browser extensions.
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
source "${SCRIPT_DIR}/distro-arm64.conf"

CACHE_DIR="${PROJECT_DIR}/cache/arm64"
SHARED_CACHE="${PROJECT_DIR}/cache"
mkdir -p "${CACHE_DIR}" "${SHARED_CACHE}"

resolve_github_asset() {
    local repo="$1" regex="$2" fallback="$3"
    local url
    url="$(curl -fsSL -H "User-Agent: ImagineOS-Builder/1.0" "https://api.github.com/repos/${repo}/releases/latest" 2>/dev/null \
        | python3 -c "import sys,json,re; d=json.load(sys.stdin); rx=re.compile(sys.argv[1]); print(next((a['browser_download_url'] for a in d.get('assets',[]) if rx.search(a['name'])), ''))" "$regex" 2>/dev/null || true)"
    echo "${url:-$fallback}"
}

download_if_missing() {
    local dest="$1" url="$2" label="$3"
    if [[ -s "$dest" ]]; then
        echo "[=] Cached: ${label} ($(du -h "$dest" | cut -f1))"
        return 0
    fi
    echo "[*] Downloading ${label}: ${url}"
    curl -fL --retry 3 --retry-delay 3 -o "${dest}.tmp" "$url"
    mv "${dest}.tmp" "$dest"
}

echo "[*] Fetching ImagineOS ARM64 (aarch64) native extras..."

EO_URL="$(resolve_github_asset "Euro-Office/DesktopEditors" '\.aarch64\.rpm$' "$EURO_OFFICE_ARM64_FALLBACK")"
download_if_missing "${CACHE_DIR}/euro-office-aarch64.rpm" "$EO_URL" "Euro-Office aarch64 RPM"

HELIUM_URL="$(resolve_github_asset "imputnet/helium-linux" 'arm64_linux\.tar\.xz$' "$HELIUM_ARM64_FALLBACK")"
download_if_missing "${CACHE_DIR}/helium-arm64.tar.xz" "$HELIUM_URL" "Helium Browser arm64 tarball"

ARTCRAFT_URL="$(resolve_github_asset "storytold/craft-launcher" 'linux-aarch64\.AppImage$' "$ARTCRAFT_ARM64_FALLBACK")"
download_if_missing "${CACHE_DIR}/artcraft-launcher-aarch64.AppImage" "$ARTCRAFT_URL" "ArtCraft Launcher aarch64 AppImage"
chmod +x "${CACHE_DIR}/artcraft-launcher-aarch64.AppImage"

AMGUI_URL="$(resolve_github_asset "Shikakiben/AM-GUI" 'aarch64\.AppImage$' "$AMGUI_ARM64_FALLBACK")"
download_if_missing "${CACHE_DIR}/am-gui-aarch64.AppImage" "$AMGUI_URL" "AM-GUI aarch64 AppImage"
chmod +x "${CACHE_DIR}/am-gui-aarch64.AppImage"

RUSTDESK_URL="$(resolve_github_asset "rustdesk/rustdesk" 'aarch64-suse\.rpm$' "$RUSTDESK_ARM64_FALLBACK")"
download_if_missing "${CACHE_DIR}/rustdesk-aarch64.rpm" "$RUSTDESK_URL" "RustDesk aarch64 SUSE RPM"

# Arch-independent extras (BentoPDF, AM-CLI)
if [[ ! -s "${SHARED_CACHE}/bentopdf-dist.zip" ]]; then
    BENTO_URL="$(resolve_github_asset "alam00000/bentopdf" '^dist-.*\.zip$' "https://github.com/alam00000/bentopdf/releases/download/v2.8.12/dist-2.8.12.zip")"
    download_if_missing "${SHARED_CACHE}/bentopdf-dist.zip" "$BENTO_URL" "BentoPDF offline bundle"
fi
if [[ ! -s "${SHARED_CACHE}/am-cli.tar.gz" ]]; then
    download_if_missing "${SHARED_CACHE}/am-cli.tar.gz" "https://github.com/ivan-hc/AM/archive/refs/heads/main.tar.gz" "AM / AppMan CLI"
fi

echo "[+] ImagineOS ARM64 extras ready in ${CACHE_DIR}"
