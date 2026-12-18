#!/usr/bin/env bash
# ==============================================================================
# ImagineOS ARM64 RPM Importer & Signer
# Downloads native aarch64 RPMs from GitHub Actions (build-arm64-rpms.yml),
# GPG-signs them locally with the offline ImagineOS Release Signing Key,
# merges them into ~/imagineos-repo/rpms/, regenerates multi-arch repodata,
# and publishes to https://rinkydinkyproject.github.io/imagineos-repo/
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
REPO_DIR="${REPO_DIR:-$HOME/imagineos-repo}"
GPG_HOME="${GPG_HOME:-$HOME/.gnupg-imagineos-release}"
GPG_SIGNER="${GPG_SIGNER:-releases@imagineos.net}"
GITHUB_REPO="${GITHUB_REPO:-rinkydinkyproject/ImagineOS}"
RUN_ID="${1:-}"
PUBLISH=0
for a in "$@"; do [[ "$a" == "--publish" ]] && PUBLISH=1; done
[[ "$RUN_ID" == "--publish" ]] && RUN_ID=""

if [[ -z "$RUN_ID" ]]; then
    RUN_ID="$(gh run list --repo "$GITHUB_REPO" --workflow build-arm64-rpms.yml --status completed --limit 5 --json databaseId,conclusion -q '[.[] | select(.conclusion=="success" or .conclusion=="neutral")][0].databaseId')"
fi
if [[ -z "$RUN_ID" || "$RUN_ID" == "null" ]]; then
    echo "[!] No completed build-arm64-rpms.yml run found. Pass a run ID or run: gh workflow run build-arm64-rpms.yml" >&2
    exit 1
fi

WORK="$(mktemp -d /tmp/imagineos-arm64-import.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

echo "[*] Downloading aarch64 RPM artifacts from GitHub Actions run ${RUN_ID}..."
gh run download "$RUN_ID" --repo "$GITHUB_REPO" --dir "$WORK"

mapfile -t RPMS < <(find "$WORK" -name '*.aarch64.rpm' | sort)
if [[ ${#RPMS[@]} -eq 0 ]]; then
    echo "[!] No .aarch64.rpm files found in run ${RUN_ID}!" >&2
    exit 1
fi

echo "[*] Found ${#RPMS[@]} aarch64 RPM(s):"
printf '    %s\n' "${RPMS[@]##*/}"

mkdir -p "${REPO_DIR}/rpms"
for r in "${RPMS[@]}"; do
    pkg_name="$(rpm -qp --qf '%{NAME}' "$r" 2>/dev/null)"
    echo "[*] Signing ${pkg_name} ($(basename "$r"))..."
    GNUPGHOME="$GPG_HOME" rpmsign --addsign \
        --define "_gpg_name ${GPG_SIGNER}" \
        --define "__gpg /usr/bin/gpg" \
        --define "_gpg_sign_cmd %{__gpg} --batch --no-verbose --no-armor --no-secmem-warning -u \"%{_gpg_name}\" -sbo %{__signature_filename} --digest-algo sha256 %{__plaintext_filename}" \
        "$r"
    # Replace only prior aarch64 builds of the same package (leave x86_64/noarch untouched!)
    rm -f "${REPO_DIR}/rpms/${pkg_name}-"*.aarch64.rpm
    cp -f "$r" "${REPO_DIR}/rpms/"
done

echo "[*] Regenerating multi-arch GPG-signed repodata in ${REPO_DIR}..."
createrepo_c --update "${REPO_DIR}"
rm -f "${REPO_DIR}/repodata/repomd.xml.asc"
GNUPGHOME="$GPG_HOME" gpg --batch --yes --detach-sign --armor -u "$GPG_SIGNER" "${REPO_DIR}/repodata/repomd.xml"

if [[ "$PUBLISH" -eq 1 ]]; then
    echo "[*] Publishing updated multi-arch imagineos-repo to GitHub Pages..."
    cd "$REPO_DIR"
    git add -A
    if ! git diff --cached --quiet; then
        git commit -m "Publish ImagineOS ARM64 (aarch64) RPMs from run ${RUN_ID}"
        git push origin main
        echo "[+] Published live -> https://rinkydinkyproject.github.io/imagineos-repo/"
    else
        echo "[*] No repository changes to commit."
    fi
else
    echo "[+] Signed & staged locally in ${REPO_DIR}. Re-run with --publish to push live."
fi
