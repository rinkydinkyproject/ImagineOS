#!/usr/bin/env bash
# ==============================================================================
# ImagineOS Upstream GitHub RPM Freshness Sync (x86_64 + aarch64)
#
# Automatically checks GitHub Releases for fast-moving apps whose upstream RPMs
# outpace openSUSE Slowroll / third-party repos, repacks any Fedora-named deps
# cleanly for openSUSE (e.g., Goverlay's qt6pas -> libQt6Pas6), GPG-signs them
# with the ImagineOS Release Signing Key, and publishes them to imagineos-repo
# (priority 75) so every Rolling, Immutable, and ARM64 system updates cleanly
# via System Updater / imos update / zypper dup.
#
# Tracked upstream RPMs (< 95 MB GitHub Pages safe):
#   - goverlay     (benjamimgois/goverlay)   -> x86_64 + aarch64 (openSUSE libQt6Pas6 repack)
#   - protonup-rs  (auyer/protonup-rs)       -> x86_64 + aarch64
#   - rttx         (IllyaYalovyy/rttx)       -> x86_64 (aarch64 built natively via Actions)
#   - rustdesk     (rustdesk/rustdesk)       -> x86_64 + aarch64 (official -suse.rpm)
#
# Usage:
#   ./tools/sync-upstream-rpms.sh [--publish]
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
REPO_DIR="${REPO_DIR:-$HOME/imagineos-repo}"
GPG_HOME="${GPG_HOME:-$HOME/.gnupg-imagineos-release}"
GPG_SIGNER="${GPG_SIGNER:-releases@imagineos.net}"
PUBLISH=0
for a in "$@"; do [[ "$a" == "--publish" ]] && PUBLISH=1; done

WORK="$(mktemp -d /tmp/imagineos-upstream-sync.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

UPDATED=0

gh_latest_asset() {
    local repo="$1" regex="$2"
    curl -fsSL -H "User-Agent: ImagineOS-Sync/1.0" "https://api.github.com/repos/${repo}/releases/latest" \
        | python3 -c "
import json, re, sys
d = json.load(sys.stdin)
tag = (d.get('tag_name') or '').lstrip('v')
rx = re.compile(sys.argv[1])
url = next((a['browser_download_url'] for a in d.get('assets', []) if rx.search(a['name'])), '')
name = next((a['name'] for a in d.get('assets', []) if rx.search(a['name'])), '')
print(f'{tag}|{name}|{url}')
" "$regex"
}

current_repo_ver() {
    local pkg="$1" arch="$2"
    local existing
    existing="$(ls -1 "${REPO_DIR}/rpms/${pkg}-"*".${arch}.rpm" 2>/dev/null | head -n1 || true)"
    if [[ -n "$existing" && -f "$existing" ]]; then
        rpm -qp --qf '%{VERSION}' "$existing" 2>/dev/null || true
    fi
}

sign_and_stage() {
    local rpm_file="$1" pkg="$2" arch="$3"
    local ver
    ver="$(rpm -qp --qf '%{VERSION}' "$rpm_file" 2>/dev/null)"
    echo "[*] Signing ${pkg} ${ver} (${arch})..."
    GNUPGHOME="$GPG_HOME" rpmsign --addsign \
        --define "_gpg_name ${GPG_SIGNER}" \
        --define "__gpg /usr/bin/gpg" \
        --define "_gpg_sign_cmd %{__gpg} --batch --no-verbose --no-armor --no-secmem-warning -u \"%{_gpg_name}\" -sbo %{__signature_filename} --digest-algo sha256 %{__plaintext_filename}" \
        "$rpm_file"
    rm -f "${REPO_DIR}/rpms/${pkg}-"*".${arch}.rpm"
    cp -f "$rpm_file" "${REPO_DIR}/rpms/${pkg}-${ver}-1.${arch}.rpm"
    UPDATED=1
}

repack_goverlay_opensuse() {
    local src_rpm="$1" ver="$2" arch="$3" out_rpm="$4"
    local stage="${WORK}/goverlay-${arch}"
    local top="${WORK}/rpmbuild-goverlay-${arch}"
    mkdir -p "$stage" "${top}"/{BUILD,RPMS,SOURCES,SPECS,SRPMS}
    (cd "$stage" && rpm2cpio "$src_rpm" | cpio -idmu --quiet)
    (cd "$stage" && find . -type f -o -type l | sed -E 's|^\.(.*/man/man[0-9]/.*)$|\1*|; t; s|^\.|"|; s|$|"|') > "${top}/goverlay.files"
    cat <<SPEC > "${top}/SPECS/goverlay.spec"
Name:           goverlay
Version:        ${ver}
Release:        1
Summary:        Graphical UI to manage MangoHud, vkBasalt, and ReplaySorcery overlays
License:        GPL-3.0-or-later
URL:            https://github.com/benjamimgois/goverlay
AutoReqProv:    no
Requires:       libQt6Pas6
Requires:       libSDL2-2_0-0
Requires:       mangohud
Requires:       vulkan-tools
Recommends:     vkbasalt

%description
Goverlay is an open source project that creates a graphical UI to manage Linux
Vulkan/OpenGL overlays (MangoHud, vkBasalt, OptiScaler, Lossless Scaling) repackaged
cleanly for openSUSE / ImagineOS.

%install
cp -a ${stage}/. %{buildroot}/

%files -f ${top}/goverlay.files
SPEC
    rpmbuild --quiet --target "$arch" --define "_topdir ${top}" \
        --define "_debugsource_packages %{nil}" --define "debug_package %{nil}" \
        -bb "${top}/SPECS/goverlay.spec"
    cp -f "${top}/RPMS/${arch}/goverlay-${ver}-1.${arch}.rpm" "$out_rpm"
}

sync_direct_rpm() {
    local pkg="$1" repo="$2" arch="$3" regex="$4"
    local info tag name url cur
    info="$(gh_latest_asset "$repo" "$regex" || true)"
    IFS='|' read -r tag name url <<< "$info"
    if [[ -z "$url" ]]; then
        echo "[!] Could not find ${pkg} (${arch}) asset in ${repo}" >&2
        return 0
    fi
    cur="$(current_repo_ver "$pkg" "$arch")"
    if [[ "$cur" == "$tag" ]]; then
        echo "[=] ${pkg} (${arch}) already at latest upstream ${tag}"
        return 0
    fi
    echo "[*] Updating ${pkg} (${arch}): ${cur:-none} -> ${tag} (${name})"
    local dl="${WORK}/${name}"
    curl -fL --retry 3 -o "$dl" "$url"
    sign_and_stage "$dl" "$pkg" "$arch"
}

echo "=== ImagineOS Upstream GitHub RPM Sync ($(date -u +%Y-%m-%dT%H:%M:%SZ)) ==="

# 1. Goverlay (x86_64 + aarch64 — repacked cleanly for openSUSE libQt6Pas6)
for arch in x86_64 aarch64; do
    info="$(gh_latest_asset "benjamimgois/goverlay" "^goverlay-.*-${arch}\.rpm$" || true)"
    IFS='|' read -r tag name url <<< "$info"
    if [[ -z "$url" ]]; then
        echo "[!] Goverlay ${arch} RPM not found in benjamimgois/goverlay" >&2
        continue
    fi
    cur="$(current_repo_ver "goverlay" "$arch")"
    if [[ "$cur" == "$tag" ]]; then
        echo "[=] goverlay (${arch}) already at latest upstream ${tag}"
        continue
    fi
    echo "[*] Updating goverlay (${arch}): ${cur:-none} -> ${tag} (openSUSE libQt6Pas6 repack)"
    dl="${WORK}/${name}"
    curl -fL --retry 3 -o "$dl" "$url"
    repacked="${WORK}/goverlay-${tag}-1.${arch}.rpm"
    repack_goverlay_opensuse "$dl" "$tag" "$arch" "$repacked"
    sign_and_stage "$repacked" "goverlay" "$arch"
done

# 2. protonup-rs (x86_64 + aarch64 — Slowroll OSS often lags behind upstream)
sync_direct_rpm "protonup-rs" "auyer/protonup-rs" "x86_64" "_amd64\.rpm$"
sync_direct_rpm "protonup-rs" "auyer/protonup-rs" "aarch64" "_arm64\.rpm$"

# 3. rttx (x86_64 direct upstream RPM; aarch64 compiled natively via Actions)
sync_direct_rpm "rttx" "IllyaYalovyy/rttx" "x86_64" "x86_64\.rpm$"

# 4. RustDesk (official openSUSE -suse.rpm for x86_64 + aarch64)
sync_direct_rpm "rustdesk" "rustdesk/rustdesk" "x86_64" "x86_64-suse\.rpm$"
sync_direct_rpm "rustdesk" "rustdesk/rustdesk" "aarch64" "aarch64-suse\.rpm$"

if [[ "$UPDATED" -eq 0 ]]; then
    echo "[+] All tracked upstream GitHub RPMs are already up to date!"
    exit 0
fi

echo "[*] Regenerating multi-arch GPG-signed repodata in ${REPO_DIR}..."
createrepo_c --update "${REPO_DIR}"
rm -f "${REPO_DIR}/repodata/repomd.xml.asc"
GNUPGHOME="$GPG_HOME" gpg --batch --yes --detach-sign --armor -u "$GPG_SIGNER" "${REPO_DIR}/repodata/repomd.xml"

if [[ "$PUBLISH" -eq 1 ]]; then
    echo "[*] Publishing updated imagineos-repo to GitHub Pages..."
    cd "$REPO_DIR"
    git add -A
    if ! git diff --cached --quiet; then
        git commit -m "Sync latest upstream GitHub RPMs ($(date +%Y-%m-%d))"
        git push origin main
        echo "[+] Published live -> https://rinkydinkyproject.github.io/imagineos-repo/"
    fi
else
    echo "[+] Staged locally in ${REPO_DIR}. Re-run with --publish to push live."
fi
