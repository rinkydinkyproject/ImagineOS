#!/usr/bin/env bash
# ==============================================================================
# Build Portable ImagineOS Conversion & Migration Suite Tarball (Any Linux Distro)
# Output: imagineos-migration/dist/imagineos-migration-<ver>.tar.gz
# ==============================================================================
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIST_DIR="${APP_DIR}/dist"
VER="1.0.0-BETA-20261226"
NAME="imagineos-migration-${VER}"
OUT="${DIST_DIR}/${NAME}.tar.gz"

WORK="$(mktemp -d /tmp/imagineos-mig-dist.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
mkdir -p "$DIST_DIR" "${WORK}/${NAME}"

cp -a "${APP_DIR}/imagineos_migrate" "${WORK}/${NAME}/"
cp -a "${APP_DIR}/bin" "${WORK}/${NAME}/"
cp -a "${APP_DIR}/assets" "${WORK}/${NAME}/"
rm -rf "${WORK}/${NAME}/imagineos_migrate/__pycache__"
chmod +x "${WORK}/${NAME}/bin/imagineos-convert" "${WORK}/${NAME}/bin/imagineos-migrate"

cat <<'RUN_EOF' > "${WORK}/${NAME}/run.sh"
#!/usr/bin/env bash
# Launch ImagineOS Conversion & Migration Assistant on any Linux distro (GUI if PyQt6 installed, else CLI)
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${1:-}" == "convert" ]]; then
    shift
    exec python3 "${DIR}/bin/imagineos-convert" "$@"
elif [[ "${1:-}" == "migrate" ]]; then
    shift
    exec python3 "${DIR}/bin/imagineos-migrate" "$@"
fi
if python3 -c "import PyQt6" >/dev/null 2>&1 && [[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]]; then
    exec python3 "${DIR}/bin/imagineos-migrate" gui
else
    echo "=== ImagineOS Conversion & Migration Suite (CLI Mode) ==="
    echo "  Convert openSUSE -> ImagineOS : ./run.sh convert --plan   (dry-run)  |  ./run.sh convert"
    echo "  Export KDE + App Data         : ./run.sh migrate export -o ~/my-migration.tar.gz"
    echo "  Import into ImagineOS         : ./run.sh migrate import ~/my-migration.tar.gz"
    echo "  (Install python3-pyqt6 to launch the graphical wizard with ./run.sh)"
fi
RUN_EOF
chmod +x "${WORK}/${NAME}/run.sh"

rm -f "${DIST_DIR}"/imagineos-migration-*.tar.gz
tar -C "$WORK" --owner=0 --group=0 -czf "$OUT" "$NAME"
echo "[+] Built portable ImagineOS Migration tarball:"
ls -lh "$OUT"
