#!/usr/bin/env bash
# ==============================================================================
# Build Gentoo (.ebuild) + Universal Source Tarball (.tar.gz) with install.sh
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DIST_DIR="${APP_DIR}/dist"
GENTOO_VER="0.9.11_beta20261228"
TAR_NAME="chameleon-installer-${GENTOO_VER}"
OUT_TAR="${DIST_DIR}/${TAR_NAME}.tar.gz"
OUT_EBUILD="${DIST_DIR}/chameleon-installer-${GENTOO_VER}.ebuild"

WORK="$(mktemp -d /tmp/chameleon-gentoo.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DIST_DIR" "${WORK}/${TAR_NAME}"

SRC="${WORK}/${TAR_NAME}"
cp -a "${APP_DIR}/chameleon" "${SRC}/chameleon"
cp -a "${APP_DIR}/bin" "${SRC}/bin"
cp -a "${APP_DIR}/assets" "${SRC}/assets"
cp -f "${APP_DIR}/pwa-catalog.json" "${APP_DIR}/repo-catalog.json" "${SRC}/"
rm -rf "${SRC}/chameleon/__pycache__"

cat <<'INSTALL_EOF' > "${SRC}/install.sh"
#!/usr/bin/env bash
# Universal Linux Installer for Chameleon Installer (0.9.11-BETA-20261228)
set -euo pipefail
PREFIX="${DESTDIR:-}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

install -d "${PREFIX}/usr/lib/chameleon-installer/chameleon" "${PREFIX}/usr/lib/chameleon-installer/assets"
install -m 0644 "${SCRIPT_DIR}/chameleon/"*.py "${PREFIX}/usr/lib/chameleon-installer/chameleon/"
install -m 0644 "${SCRIPT_DIR}/assets/chameleon-installer.svg" "${PREFIX}/usr/lib/chameleon-installer/assets/"
install -m 0644 "${SCRIPT_DIR}/pwa-catalog.json" "${PREFIX}/usr/lib/chameleon-installer/pwa-catalog.json"
install -m 0644 "${SCRIPT_DIR}/repo-catalog.json" "${PREFIX}/usr/lib/chameleon-installer/repo-catalog.json"
install -Dm 0755 "${SCRIPT_DIR}/bin/chameleon-installer" "${PREFIX}/usr/bin/chameleon-installer"
install -Dm 0755 "${SCRIPT_DIR}/bin/chameleon-tui" "${PREFIX}/usr/bin/chameleon-tui"
install -Dm 0755 "${SCRIPT_DIR}/bin/chameleon-tray" "${PREFIX}/usr/bin/chameleon-tray"
install -Dm 0755 "${SCRIPT_DIR}/bin/imos-chameleon" "${PREFIX}/usr/bin/imos-chameleon"
ln -sf /usr/bin/imos-chameleon "${PREFIX}/usr/bin/imos"
install -Dm 0755 "${SCRIPT_DIR}/bin/chameleon-askpass" "${PREFIX}/usr/bin/chameleon-askpass"
install -Dm 0755 "${SCRIPT_DIR}/bin/chameleon-pkg-helper" "${PREFIX}/usr/lib/chameleon-installer/chameleon-pkg-helper"
install -Dm 0644 "${SCRIPT_DIR}/assets/chameleon-installer.desktop" "${PREFIX}/usr/share/applications/chameleon-installer.desktop"
install -Dm 0644 "${SCRIPT_DIR}/assets/chameleon-updater.desktop" "${PREFIX}/usr/share/applications/chameleon-updater.desktop"
install -Dm 0644 "${SCRIPT_DIR}/assets/chameleon-tray.desktop" "${PREFIX}/usr/share/applications/chameleon-tray.desktop"
install -Dm 0644 "${SCRIPT_DIR}/assets/chameleon-installer.svg" "${PREFIX}/usr/share/icons/hicolor/scalable/apps/chameleon-installer.svg"
install -Dm 0644 "${SCRIPT_DIR}/assets/chameleon-installer.svg" "${PREFIX}/usr/share/pixmaps/chameleon-installer.svg"
install -Dm 0644 "${SCRIPT_DIR}/assets/org.imagineos.chameleon.policy" "${PREFIX}/usr/share/polkit-1/actions/org.imagineos.chameleon.policy"
install -Dm 0644 "${SCRIPT_DIR}/assets/49-imagineos-chameleon.rules" "${PREFIX}/usr/share/polkit-1/rules.d/49-imagineos-chameleon.rules"

if [[ -z "$PREFIX" ]]; then
    update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
    gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
    echo "[+] Chameleon Installer installed! Launch with: chameleon-installer"
fi
INSTALL_EOF
chmod 0755 "${SRC}/install.sh"

rm -f "${DIST_DIR}"/chameleon-installer-*.tar.gz "${DIST_DIR}"/chameleon-installer-*.ebuild
tar -C "$WORK" --owner=0 --group=0 -czf "$OUT_TAR" "$TAR_NAME"

cat <<EBUILD_EOF > "$OUT_EBUILD"
# Copyright 2026 ImagineOS Project
# Distributed under the terms of the GNU General Public License v3

EAPI=8

PYTHON_COMPAT=( python3_{10..14} )
inherit desktop python-single-r1 xdg

DESCRIPTION="Chameleon Installer — Unified App Store & Updater (Portage, GURU, Flatpak & AppImages)"
HOMEPAGE="https://imagineos.net/ https://github.com/rinkydinkyproject/ImagineOS"
SRC_URI="https://github.com/rinkydinkyproject/ImagineOS/releases/download/chameleon-v0.9.11-BETA-20261228/${TAR_NAME}.tar.gz"

LICENSE="GPL-3+"
SLOT="0"
KEYWORDS="~amd64 ~arm64"
IUSE="+flatpak"
REQUIRED_USE="\${PYTHON_REQUIRED_USE}"

RDEPEND="
	\${PYTHON_DEPS}
	\$(python_gen_cond_dep 'dev-python/pyqt6[gui,widgets,\${PYTHON_USEDEP}]')
	sys-auth/polkit
	flatpak? ( sys-apps/flatpak )
"

src_install() {
	DESTDIR="\${D}" bash ./install.sh || die "install.sh failed"
}
EBUILD_EOF

echo "[+] Built Gentoo ebuild & Universal tarball:"
ls -lh "$OUT_TAR" "$OUT_EBUILD"
