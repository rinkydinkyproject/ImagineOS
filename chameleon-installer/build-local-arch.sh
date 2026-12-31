#!/usr/bin/env bash
# ==============================================================================
# Build Local-Only Arch / CachyOS Package (.pkg.tar.zst) for Chameleon Installer
# Output: chameleon-installer/dist/chameleon-installer-<ver>-1-any.pkg.tar.zst
# (LOCAL ONLY — NO Publishing!)
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIST_DIR="${APP_DIR}/dist"
PKG_VER="0.9.14.20261231"

if ! command -v makepkg >/dev/null 2>&1; then
    echo "[!] makepkg not found — run this script on an Arch/CachyOS machine." >&2
    exit 1
fi

WORK="$(mktemp -d /tmp/chameleon-archpkg.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DIST_DIR"

cp -a "${APP_DIR}/chameleon" "${WORK}/chameleon"
cp -a "${APP_DIR}/bin" "${WORK}/bin"
cp -a "${APP_DIR}/assets" "${WORK}/assets"
cp -f "${APP_DIR}/pwa-catalog.json" "${APP_DIR}/repo-catalog.json" "${WORK}/"

cat <<PKGBUILD_EOF > "${WORK}/PKGBUILD"
pkgname=chameleon-installer
pkgver=${PKG_VER}
pkgrel=1
pkgdesc="Chameleon Installer — Unified Qt6 GUI installer & updater for Pacman, AUR (yay), Flatpak & AppImages"
arch=('any')
url="https://imagineos.net/"
license=('GPL-3.0-or-later')
depends=('python' 'python-pyqt6' 'polkit' 'pacman')
optdepends=(
    'yay: AUR community package installation & updates'
    'paru: Alternative AUR helper'
    'pacman-contrib: Safe non-root update checking via checkupdates'
    'flatpak: Flatpak application search, install & updates'
)

package() {
    install -d "\${pkgdir}/usr/lib/chameleon-installer/chameleon"
    install -d "\${pkgdir}/usr/lib/chameleon-installer/assets"
    install -m 0644 "${WORK}/chameleon/"*.py "\${pkgdir}/usr/lib/chameleon-installer/chameleon/"
    install -m 0644 "${WORK}/assets/chameleon-installer.svg" "\${pkgdir}/usr/lib/chameleon-installer/assets/"
    install -m 0644 "${WORK}/pwa-catalog.json" "\${pkgdir}/usr/lib/chameleon-installer/pwa-catalog.json"
    install -m 0644 "${WORK}/repo-catalog.json" "\${pkgdir}/usr/lib/chameleon-installer/repo-catalog.json"

    install -Dm 0755 "${WORK}/bin/chameleon-installer" "\${pkgdir}/usr/bin/chameleon-installer"
    install -Dm 0755 "${WORK}/bin/chameleon-tui" "\${pkgdir}/usr/bin/chameleon-tui"
    install -Dm 0755 "${WORK}/bin/chameleon-tray" "\${pkgdir}/usr/bin/chameleon-tray"
    install -Dm 0755 "${WORK}/bin/imos-chameleon" "\${pkgdir}/usr/bin/imos-chameleon"
    ln -sf /usr/bin/imos-chameleon "\${pkgdir}/usr/bin/imos"
    install -Dm 0755 "${WORK}/bin/chameleon-askpass" "\${pkgdir}/usr/bin/chameleon-askpass"
    install -Dm 0755 "${WORK}/bin/chameleon-pkg-helper" "\${pkgdir}/usr/lib/chameleon-installer/chameleon-pkg-helper"

    install -Dm 0644 "${WORK}/assets/chameleon-installer.desktop" "\${pkgdir}/usr/share/applications/chameleon-installer.desktop"
    install -Dm 0644 "${WORK}/assets/chameleon-updater.desktop" "\${pkgdir}/usr/share/applications/chameleon-updater.desktop"
    install -Dm 0644 "${WORK}/assets/chameleon-tray.desktop" "\${pkgdir}/usr/share/applications/chameleon-tray.desktop"
    install -Dm 0644 "${WORK}/assets/chameleon-installer.svg" "\${pkgdir}/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"
    install -Dm 0644 "${WORK}/assets/chameleon-installer.svg" "\${pkgdir}/usr/share/pixmaps/chameleon-installer.svg"
    install -Dm 0644 "${WORK}/assets/org.imagineos.chameleon.policy" "\${pkgdir}/usr/share/polkit-1/actions/org.imagineos.chameleon.policy"
    install -Dm 0644 "${WORK}/assets/49-imagineos-chameleon.rules" "\${pkgdir}/usr/share/polkit-1/rules.d/49-imagineos-chameleon.rules"
}
PKGBUILD_EOF

(
    cd "$WORK"
    makepkg -f --noconfirm --nodeps
)
rm -f "${DIST_DIR}"/chameleon-installer-*.pkg.tar.*
cp -f "${WORK}"/chameleon-installer-*.pkg.tar.* "${DIST_DIR}/"
echo "[+] Local-only Arch/CachyOS package built (NOT published):"
ls -lh "${DIST_DIR}"/chameleon-installer-*.pkg.tar.*
