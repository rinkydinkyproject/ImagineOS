#!/usr/bin/env bash
# ==============================================================================
# ImagineOS Native openSUSE RPM Builder & Auto-Sync for KuvaHaus
#
# Builds KuvaHaus from apps/kuvahaus (or an updated local/git source tree),
# runs its CMake CTest suite, packages a clean openSUSE RPM with exact ELF +
# QML runtime dependencies (Qt6 Quick, WebEngine, LibRaw, Lensfun, Exiv2,
# LittleCMS2, FFTW3f, TIFF/PNG/JPEG/WebP/JXL/HEIF/AVIF, SQLite3), GPG-signs it
# with the ImagineOS Release Signing Key, and publishes it to imagineos-repo.
#
# Usage:
#   ./tools/build-kuvahaus-rpm.sh [--if-changed] [--force] [--publish]
#                                 [--sync-from /path/to/KuvaHaus]
#                                 [--no-tests]
#
# Environment overrides:
#   KUVAHAUS_SRC       Source directory (default: <repo>/apps/kuvahaus)
#   KUVAHAUS_GIT_URL   Optional git repo URL to pull updates from before build
#   KUVAHAUS_GIT_REF   Optional branch/tag for KUVAHAUS_GIT_URL (default: main)
#   REPO_DIR           ImagineOS RPM repo dir (default: ~/imagineos-repo)
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
KUVAHAUS_SRC="${KUVAHAUS_SRC:-${PROJECT_DIR}/apps/kuvahaus}"
REPO_DIR="${REPO_DIR:-$HOME/imagineos-repo}"
GPG_HOME="${GPG_HOME:-$HOME/.gnupg-imagineos-release}"
GPG_SIGNER="${GPG_SIGNER:-releases@imagineos.net}"
ARCH="$(uname -m)"

IF_CHANGED=0
FORCE=0
PUBLISH=0
RUN_TESTS=1
SYNC_FROM=""

while [[ $# -gt 0 ]]; do
    case "$1" in
        --if-changed) IF_CHANGED=1; shift ;;
        --force)      FORCE=1; shift ;;
        --publish)    PUBLISH=1; shift ;;
        --no-tests)   RUN_TESTS=0; shift ;;
        --sync-from)  SYNC_FROM="${2:-}"; shift 2 ;;
        -h|--help)    sed -n '2,23p' "$0"; exit 0 ;;
        *)            echo "[!] Unknown option: $1" >&2; exit 1 ;;
    esac
done

# Optional: sync fresh source from a local working tree (e.g. /home/paradexes/Projects/KuvaHaus)
if [[ -n "$SYNC_FROM" ]]; then
    if [[ ! -f "${SYNC_FROM}/CMakeLists.txt" ]]; then
        echo "[!] --sync-from '${SYNC_FROM}' does not contain CMakeLists.txt" >&2
        exit 1
    fi
    echo "[*] Syncing KuvaHaus source from ${SYNC_FROM} -> ${KUVAHAUS_SRC}..."
    mkdir -p "$KUVAHAUS_SRC"
    rsync -a --delete \
        --exclude='build/' \
        --exclude='dist/' \
        --exclude='.git/' \
        --exclude='*.o' \
        --exclude='*.a' \
        "${SYNC_FROM}/" "${KUVAHAUS_SRC}/"
fi

# Optional: pull latest upstream commits if KUVAHAUS_GIT_URL is configured
if [[ -n "${KUVAHAUS_GIT_URL:-}" ]]; then
    TMP_CLONE="$(mktemp -d /tmp/kuvahaus-git.XXXXXX)"
    trap 'rm -rf "${TMP_CLONE:-}" "${WORK:-}"' EXIT
    echo "[*] Fetching latest KuvaHaus source from ${KUVAHAUS_GIT_URL} (${KUVAHAUS_GIT_REF:-main})..."
    git clone --depth 1 --branch "${KUVAHAUS_GIT_REF:-main}" "$KUVAHAUS_GIT_URL" "$TMP_CLONE"
    mkdir -p "$KUVAHAUS_SRC"
    rsync -a --delete --exclude='.git/' --exclude='build/' --exclude='dist/' "${TMP_CLONE}/" "${KUVAHAUS_SRC}/"
fi

if [[ ! -f "${KUVAHAUS_SRC}/CMakeLists.txt" ]]; then
    echo "[!] KuvaHaus source not found at ${KUVAHAUS_SRC}" >&2
    exit 1
fi

# Deterministic content hash over KuvaHaus source tree to detect updates automatically
compute_src_hash() {
    (
        cd "$KUVAHAUS_SRC"
        find . -type f \
            ! -path './build/*' \
            ! -path './dist/*' \
            ! -path './.git/*' \
            | LC_ALL=C sort \
            | xargs -r sha256sum \
            | sha256sum \
            | awk '{print $1}'
    )
}

SRC_HASH="$(compute_src_hash)"
STAMP_FILE="${REPO_DIR}/.kuvahaus-source-${ARCH}.sha256"
EXISTING_RPM="$(ls -1 "${REPO_DIR}/rpms/kuvahaus-"*".${ARCH}.rpm" 2>/dev/null | head -n1 || true)"

if [[ "$IF_CHANGED" -eq 1 && "$FORCE" -eq 0 && -n "$EXISTING_RPM" && -f "$STAMP_FILE" ]]; then
    PREV_HASH="$(cat "$STAMP_FILE" 2>/dev/null || true)"
    if [[ "$PREV_HASH" == "$SRC_HASH" ]]; then
        echo "[=] KuvaHaus (${ARCH}) source unchanged (${SRC_HASH:0:12}); existing RPM $(basename "$EXISTING_RPM") is current."
        exit 0
    fi
    echo "[*] KuvaHaus source changed (${PREV_HASH:0:12} -> ${SRC_HASH:0:12}) — rebuilding RPM..."
fi

BASE_VER="$(sed -n 's/^set(KUVAHAUS_VERSION_BASE[[:space:]]*"\([^"]*\)").*/\1/p' "${KUVAHAUS_SRC}/CMakeLists.txt" | head -n1)"
BASE_VER="${BASE_VER:-0.4}"
RPM_VER="${KUVAHAUS_VERSION_OVERRIDE:-${BASE_VER}.$(date +%Y%m%d.%H%M)}"

WORK="$(mktemp -d /tmp/kuvahaus-rpmbuild.XXXXXX)"
trap 'rm -rf "${TMP_CLONE:-}" "${WORK:-}"' EXIT
BUILD_DIR="${WORK}/build"
STAGE_DIR="${WORK}/stage"
RPM_TOP="${WORK}/rpmbuild"
mkdir -p "$BUILD_DIR" "$STAGE_DIR" "${RPM_TOP}"/{BUILD,RPMS,SOURCES,SPECS,SRPMS}

echo "[*] Configuring KuvaHaus ${RPM_VER} (${ARCH}) with CMake + Ninja..."
cmake -S "$KUVAHAUS_SRC" -B "$BUILD_DIR" -G Ninja \
    -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -DKUVAHAUS_VERSION_OVERRIDE="${RPM_VER}" \
    -DPH_BUILD_GUI=ON \
    -DPH_BUILD_CLI=ON \
    -DPH_BUILD_TESTS=$([[ "$RUN_TESTS" -eq 1 ]] && echo ON || echo OFF) \
    -DPH_ENABLE_OPENMP=ON \
    -DPH_ENABLE_WEBENGINE=ON

echo "[*] Compiling KuvaHaus ${RPM_VER} using $(nproc) cores..."
cmake --build "$BUILD_DIR" -j"$(nproc)"

if [[ "$RUN_TESTS" -eq 1 ]]; then
    echo "[*] Running KuvaHaus unit & integration test suite (ctest)..."
    QT_QPA_PLATFORM=offscreen ctest --test-dir "$BUILD_DIR" --output-on-failure
fi

echo "[*] Staging KuvaHaus install tree..."
DESTDIR="$STAGE_DIR" cmake --install "$BUILD_DIR"
install -Dm 0644 "${KUVAHAUS_SRC}/LICENSE" "${STAGE_DIR}/usr/share/licenses/kuvahaus/LICENSE"

# Detect if WebEngine was compiled in so we require qt6-webengine-imports cleanly
EXTRA_REQS=""
if grep -q "PH_HAVE_WEBENGINE=1" "${BUILD_DIR}/build.ninja" 2>/dev/null; then
    EXTRA_REQS="Requires:       qt6-webengine-imports"
fi

(cd "$STAGE_DIR" && find . -type f -o -type l | sed 's|^\.|"|;s|$|"|') > "${RPM_TOP}/kuvahaus.files"

cat <<SPEC > "${RPM_TOP}/SPECS/kuvahaus.spec"
Name:           kuvahaus
Version:        ${RPM_VER}
Release:        1
Summary:        Unified clean-room RAW, film, geometry, and creative FX photography suite
License:        GPL-3.0-or-later
URL:            https://kuvahaus.org
Requires:       qt6-declarative-imports
Requires:       lensfun-data
${EXTRA_REQS}

%description
KuvaHaus is a clean-room, open-source, unified photography workstation
engineered around a 32-bit floating-point linear Rec.2020 non-destructive
imaging pipeline and an adaptive Qt 6 Quick (QML) interface. Includes Library
(DAM), RawLab, Develop, Analog Film, Geometry, FX Studio, ArtsyIntel, Export
Studio, and the headless kuvahaus-cli batch tool.

%install
cp -a ${STAGE_DIR}/. %{buildroot}/

%post
update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true

%postun
update-desktop-database /usr/share/applications >/dev/null 2>&1 || true
gtk-update-icon-cache -f /usr/share/icons/hicolor >/dev/null 2>&1 || true

%files -f ${RPM_TOP}/kuvahaus.files
SPEC

echo "[*] Building RPM kuvahaus-${RPM_VER}-1.${ARCH}.rpm..."
rpmbuild --quiet \
    --define "_topdir ${RPM_TOP}" \
    --define "_debugsource_packages %{nil}" \
    --define "debug_package %{nil}" \
    -bb "${RPM_TOP}/SPECS/kuvahaus.spec"

OUT_RPM="${RPM_TOP}/RPMS/${ARCH}/kuvahaus-${RPM_VER}-1.${ARCH}.rpm"
if [[ ! -f "$OUT_RPM" ]]; then
    echo "[!] Expected RPM not produced: ${OUT_RPM}" >&2
    exit 1
fi

echo "[*] Signing kuvahaus-${RPM_VER}-1.${ARCH}.rpm with ImagineOS Release GPG Key..."
GNUPGHOME="$GPG_HOME" rpmsign --addsign \
    --define "_gpg_name ${GPG_SIGNER}" \
    --define "__gpg /usr/bin/gpg" \
    --define "_gpg_sign_cmd %{__gpg} --batch --no-verbose --no-armor --no-secmem-warning -u \"%{_gpg_name}\" -sbo %{__signature_filename} --digest-algo sha256 %{__plaintext_filename}" \
    "$OUT_RPM"

mkdir -p "${REPO_DIR}/rpms"
rm -f "${REPO_DIR}/rpms/kuvahaus-"*".${ARCH}.rpm"
cp -f "$OUT_RPM" "${REPO_DIR}/rpms/kuvahaus-${RPM_VER}-1.${ARCH}.rpm"
echo "$SRC_HASH" > "$STAMP_FILE"

echo "[*] Package details:"
ls -lh "${REPO_DIR}/rpms/kuvahaus-${RPM_VER}-1.${ARCH}.rpm"
echo "[*] RPM Requires:"
rpm -qpR "${REPO_DIR}/rpms/kuvahaus-${RPM_VER}-1.${ARCH}.rpm" | head -n 30

echo "[*] Regenerating GPG-signed repodata in ${REPO_DIR}..."
createrepo_c --update "${REPO_DIR}"
rm -f "${REPO_DIR}/repodata/repomd.xml.asc"
GNUPGHOME="$GPG_HOME" gpg --batch --yes --detach-sign --armor -u "$GPG_SIGNER" "${REPO_DIR}/repodata/repomd.xml"

if [[ "$PUBLISH" -eq 1 ]]; then
    echo "[*] Publishing updated imagineos-repo (with KuvaHaus ${RPM_VER}) to GitHub Pages..."
    cd "$REPO_DIR"
    git add -A
    if ! git diff --cached --quiet; then
        git commit -m "Publish KuvaHaus ${RPM_VER} (${ARCH}) to imagineos-repo"
        git push origin main
        echo "[+] Published live -> https://rinkydinkyproject.github.io/imagineos-repo/"
    else
        echo "[=] imagineos-repo already up to date."
    fi
else
    echo "[+] Staged locally in ${REPO_DIR}. Re-run with --publish to push live."
fi
