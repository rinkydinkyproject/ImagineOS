#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "${PROJECT_DIR}/distro.conf"
source "${PROJECT_DIR}/lib-timer.sh"

TARGET_DIR="${PROJECT_DIR}/$([[ "${IMAGINEOS_IMMUTABLE:-0}" == "1" ]] && echo out-kiwi-immutable || echo out-kiwi-live)"
BUILD_WORK_DIR="${TARGET_DIR}/work"

# 1. Fetch cached extras & GPG keys first, then regenerate branding overlay and KIWI config
run_timed "Fetch/verify cached extras & GPG keys" "${PROJECT_DIR}/fetch-extras.sh"
run_timed "Generate branding overlay" "${PROJECT_DIR}/generate-branding.sh"
run_timed "Generate KIWI-NG config" "${PROJECT_DIR}/generate-kiwi.sh"

# Stage all cached offline extras into overlay so config.sh installs cleanly
STAGED_EXTRAS="${PROJECT_DIR}/kiwi-desc/root/tmp/imagineos-extras"
mkdir -p "$STAGED_EXTRAS"
cp -f "${PROJECT_DIR}/cache/rpms/euro-office.rpm" "${STAGED_EXTRAS}/euro-office.rpm"
cp -f "${PROJECT_DIR}/cache/helium-linux.tar.xz" "${STAGED_EXTRAS}/helium-linux.tar.xz"
for extra in davinci-resolve.flatpak bentopdf-dist.zip artcraft-launcher.AppImage am-gui.AppImage am-cli.tar.gz; do
    if [[ -s "${PROJECT_DIR}/cache/${extra}" ]]; then
        cp -f "${PROJECT_DIR}/cache/${extra}" "${STAGED_EXTRAS}/${extra}"
    fi
done
if [[ -s "${PROJECT_DIR}/cache/rpms/rttx.rpm" ]]; then
    cp -f "${PROJECT_DIR}/cache/rpms/rttx.rpm" "${STAGED_EXTRAS}/rttx.rpm"
fi
if [[ -s "${PROJECT_DIR}/cache/rpms/rustdesk-suse.rpm" ]]; then
    cp -f "${PROJECT_DIR}/cache/rpms/rustdesk-suse.rpm" "${STAGED_EXTRAS}/rustdesk-suse.rpm"
fi
if [[ -d "${PROJECT_DIR}/cache/extensions" ]]; then
    cp -a "${PROJECT_DIR}/cache/extensions" "${STAGED_EXTRAS}/extensions"
fi

cleanup_staged() {
    _stop_timer_bg
    rm -rf "${PROJECT_DIR}/kiwi-desc/root/tmp"
}
trap cleanup_staged EXIT

echo "=================================================================="
echo "   Building ${DISTRO_NAME} ${DISTRO_VERSION} Live + Calamares ISO (KIWI-NG) "
echo "=================================================================="
echo "Distro:     ${DISTRO_NAME} (${DISTRO_VERSION})"
echo "Publisher:  ${DISTRO_VENDOR}"
echo "Output:     ${TARGET_DIR}"
echo ""

if ! command -v kiwi-ng >/dev/null 2>&1; then
    echo "[*] Installing KIWI NG and ISO build dependencies via zypper..."
    sudo zypper refresh
    sudo zypper --non-interactive install python3-kiwi kiwi-systemdeps-iso-media \
        kiwi-systemdeps-filesystems squashfs xorriso gptfdisk dosfstools mtools
fi

echo "[*] Importing cached third-party repository GPG keys..."
for k in "${PROJECT_DIR}/cache/gpg-keys/"*.key; do
    [[ -s "$k" ]] && sudo rpm --import "$k" 2>/dev/null || true
done

# Seed cached LibreWolf RPM into KIWI zypper cache if available (avoids rpm.librewolf.net single-connection throttle)
if ls "${PROJECT_DIR}/cache/rpms"/librewolf-*.rpm >/dev/null 2>&1; then
    sudo mkdir -p /var/cache/kiwi/packages/librewolf/pool
    sudo cp -u "${PROJECT_DIR}/cache/rpms"/librewolf-*.rpm /var/cache/kiwi/packages/librewolf/pool/
fi

# Clean previous build work directory so kiwi-ng starts fresh
sudo rm -rf "$BUILD_WORK_DIR"
sudo mkdir -p "$BUILD_WORK_DIR"

echo "[*] Running kiwi-ng system build..."
run_timed "Build Live ISO (kiwi-ng)" sudo kiwi-ng system build \
    --description "${PROJECT_DIR}/kiwi-desc" \
    --target-dir "$BUILD_WORK_DIR"

# Move & rename generated ISO cleanly into out-kiwi-live/
BUILT_ISO="$(ls -1t "${BUILD_WORK_DIR}"/*.iso 2>/dev/null | head -n 1 || true)"
if [[ -n "$BUILT_ISO" ]]; then
    FINAL_ISO="${TARGET_DIR}/${ISO_PREFIX:-${DISTRO_NAME}}-${DISTRO_VERSION}-Live-x86_64.iso"
    sudo mv -f "$BUILT_ISO" "$FINAL_ISO"
    sudo chown "$(id -un):$(id -gn)" "$FINAL_ISO"
    echo ""
    echo "[+] Live + Calamares ISO ready:"
    print_build_summary "${DISTRO_NAME} ${DISTRO_VERSION} Live" "$FINAL_ISO"
else
    echo "[!] Build completed but no .iso found in ${BUILD_WORK_DIR}" >&2
    exit 1
fi
