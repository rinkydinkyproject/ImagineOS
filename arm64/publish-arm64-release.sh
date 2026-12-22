#!/usr/bin/env bash
# ==============================================================================
# ImagineOS ARM64 (aarch64) Artifact Importer, Signer & Publisher
# Downloads built ARM64 UEFI Live ISO & Depthcharge Chromebook images from
# GitHub Actions (build-arm64-images.yml) onto the build box, GPG-signs
# checksums, uploads to Internet Archive + GitHub Releases, and updates
# website/arm64-latest.json for https://imagineos.net/#arm64-downloads.
#
# Usage:
#   ./arm64/publish-arm64-release.sh <run_id> <rolling|immutable> [release_ver]
# Example:
#   ./arm64/publish-arm64-release.sh 50644755167 rolling 0.9-2026.12.20-arm64
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
RUN_ID="${1:?Usage: $0 <run_id> <rolling|immutable> [release_ver]}"
EDITION="${2:?Usage: $0 <run_id> <rolling|immutable> [release_ver]}"
RELEASE_VER="${3:-0.9-$(date +%Y.%m.%d)-arm64}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
GITHUB_REPO="${GITHUB_REPO:-rinkydinkyproject/ImagineOS}"
GPG_HOME="${GPG_HOME:-$HOME/.gnupg-imagineos-release}"
GPG_SIGNER="${GPG_SIGNER:-releases@imagineos.net}"
IA_BIN="${IA_BIN:-$(command -v ia 2>/dev/null || echo "$HOME/.local/bin/ia")}"
if [[ -f "$HOME/.config/imagineos/sourceforge.env" ]]; then
    # shellcheck disable=SC1091
    source "$HOME/.config/imagineos/sourceforge.env"
fi
SF_USER="${SF_USER:-paradexes}"
SF_PROJECT="${SF_PROJECT:-imagineos}"
SF_SSH_KEY="${SF_SSH_KEY:-$HOME/.ssh/id_ed25519_sourceforge}"
SF_DEST_BASE="${SF_USER}@frs.sourceforge.net:/home/frs/project/${SF_PROJECT}/releases-arm64"

OUT_DIR="${PROJECT_DIR}/out-arm64/${EDITION}"
STAGE_DIR="$(mktemp -d "${PROJECT_DIR}/release-stage-arm64.XXXXXX")"
trap 'rm -rf "$STAGE_DIR"' EXIT
mkdir -p "$OUT_DIR"

echo "=== ImagineOS ARM64 Publisher (run=${RUN_ID}, edition=${EDITION}, ver=${RELEASE_VER}) ==="

# 1. Download all 4 artifacts from GitHub Actions onto build box (directly visible over sshfs!)
DL_TMP="${OUT_DIR}/.dl-${RUN_ID}"
mkdir -p "$DL_TMP"
if [[ ! -f "${DL_TMP}/.downloaded" ]]; then
    echo "[*] Downloading ARM64 artifacts from GitHub Actions run ${RUN_ID} into ${OUT_DIR}..."
    gh run download "$RUN_ID" --repo "$GITHUB_REPO" --dir "$DL_TMP"
    touch "${DL_TMP}/.downloaded"
else
    echo "[=] Artifacts from run ${RUN_ID} already downloaded in ${DL_TMP}"
fi

PREFIX="$([[ "$EDITION" == "immutable" ]] && echo "ImagineOS-Immutable-ARM64-${RELEASE_VER}" || echo "ImagineOS-ARM64-${RELEASE_VER}")"

declare -A TARGET_FILES=()
find_and_stage() {
    local key="$1" glob="$2" dest_name="$3"
    local src
    src="$(find "$DL_TMP" -type f -name "$glob" | head -n1 || true)"
    if [[ -z "$src" || ! -f "$src" ]]; then
        echo "[!] Warning: missing artifact matching ${glob}" >&2
        return 0
    fi
    local final="${OUT_DIR}/${dest_name}"
    if [[ ! -f "$final" ]]; then
        mv "$src" "$final"
    fi
    TARGET_FILES["$key"]="$final"
    echo "[+] Staged ${key}: ${final} ($(du -h "$final" | cut -f1))"
}

find_and_stage "uefi_live" "*.iso" "${PREFIX}-UEFI-Live-aarch64.iso"
find_and_stage "chromebook_gru" "*-Chromebook-gru.img.xz" "${PREFIX}-Chromebook-RK3399-gru.img.xz"
find_and_stage "chromebook_mediatek" "*-Chromebook-mediatek.img.xz" "${PREFIX}-Chromebook-MediaTek-kukui-oak-asurada.img.xz"
find_and_stage "chromebook_trogdor" "*-Chromebook-trogdor.img.xz" "${PREFIX}-Chromebook-Snapdragon7c-trogdor.img.xz"

if [[ ${#TARGET_FILES[@]} -eq 0 ]]; then
    echo "[!] No ARM64 image files found after download!" >&2
    exit 1
fi

# Clean empty download subdirs while keeping .downloaded marker
find "$DL_TMP" -mindepth 1 -type d -empty -delete 2>/dev/null || true

# 2. Compute SHA-256 checksums & split 1900M chunks for GitHub Releases
RELEASE_TAG="v${RELEASE_VER}"
ARCHIVE_ITEM="imagineos-arm64-${RELEASE_VER//./-}"
ARCHIVE_PAGE_URL="https://archive.org/details/${ARCHIVE_ITEM}"

SUMS_FILE="${STAGE_DIR}/SHA256SUMS-${EDITION}.txt"
: > "$SUMS_FILE"
cp -f "${PROJECT_DIR}/assets/IMAGINEOS-RELEASE-KEY.asc" "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc"

ASSETS=("$SUMS_FILE" "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc")
IA_FILES=("$SUMS_FILE" "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc")

declare -A ED_SIZE=()
declare -A ED_SHA=()
declare -A ED_FNAME=()
declare -A ED_SF=()
declare -A ED_ARCHIVE=()
declare -A ED_TORRENT=()
declare -A ED_MAGNET=()

for key in uefi_live chromebook_gru chromebook_mediatek chromebook_trogdor; do
    f="${TARGET_FILES[$key]:-}"
    [[ -n "$f" && -f "$f" ]] || continue
    bn="$(basename "$f")"
    sz="$(du -h "$f" | cut -f1)"
    echo "[*] Hashing ${bn} (${sz})..."
    h="$(sha256sum "$f" | awk '{print $1}')"
    printf '%s  %s\n' "$h" "$bn" >> "$SUMS_FILE"
    ED_SIZE["$key"]="$sz"
    ED_SHA["$key"]="$h"
    ED_FNAME["$key"]="$bn"
    ED_ARCHIVE["$key"]="https://archive.org/download/${ARCHIVE_ITEM}/${bn}"
    IA_FILES+=("$f")

    echo "[*] Splitting ${bn} into 1900M GitHub Release parts..."
    split -b 1900M -d -a 2 "$f" "${STAGE_DIR}/${bn}.part."
    for part in "${STAGE_DIR}/${bn}.part."*; do
        pbn="$(basename "$part")"
        ph="$(sha256sum "$part" | awk '{print $1}')"
        printf '%s  %s\n' "$ph" "$pbn" >> "$SUMS_FILE"
        ASSETS+=("$part")
    done
done

# GPG-sign checksums
GNUPGHOME="$GPG_HOME" gpg --batch --yes --clearsign -u "$GPG_SIGNER" -o "${SUMS_FILE}.asc" "$SUMS_FILE"
ASSETS+=("${SUMS_FILE}.asc")
IA_FILES+=("${SUMS_FILE}.asc")
cp -f "$SUMS_FILE" "${OUT_DIR}/SHA256SUMS.txt"
cp -f "${SUMS_FILE}.asc" "${OUT_DIR}/SHA256SUMS.txt.asc"

# 3A. Upload full unsplit ARM64 images to SourceForge FRS (Primary fast global mirror under /releases-arm64/)
SF_UPLOADED=0
SF_PROJECT_URL=""
if [[ -f "$SF_SSH_KEY" ]] && timeout 8 bash -c 'exec 3<>/dev/tcp/frs.sourceforge.net/22; head -n 1 <&3' 2>/dev/null | grep -q '^SSH-'; then
    echo "[*] Uploading full ARM64 ${EDITION} images to SourceForge FRS (${SF_DEST_BASE}/${RELEASE_TAG}/)..."
    SF_OPTS="-i ${SF_SSH_KEY} -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=accept-new"
    SF_SSH_CMD="ssh ${SF_OPTS}"
    sftp $SF_OPTS "${SF_USER}@frs.sourceforge.net" >/dev/null 2>&1 <<SFTP_MK || true
-mkdir /home/frs/project/${SF_PROJECT}/releases-arm64
-mkdir /home/frs/project/${SF_PROJECT}/releases-arm64/${RELEASE_TAG}
SFTP_MK
    if rsync -aLvP --partial -e "$SF_SSH_CMD" "${IA_FILES[@]}" "${SF_DEST_BASE}/${RELEASE_TAG}/"; then
        SF_UPLOADED=1
        SF_PROJECT_URL="https://sourceforge.net/projects/${SF_PROJECT}/files/releases-arm64/${RELEASE_TAG}/"
        for key in uefi_live chromebook_gru chromebook_mediatek chromebook_trogdor; do
            bn="${ED_FNAME[$key]:-}"
            [[ -n "$bn" ]] || continue
            ED_SF["$key"]="https://sourceforge.net/projects/${SF_PROJECT}/files/releases-arm64/${RELEASE_TAG}/${bn}/download"
        done
        echo "[+] SourceForge ARM64 mirror live: ${SF_PROJECT_URL}"
    else
        echo "[!] Warning: SourceForge ARM64 rsync failed — falling back to Archive.org primary." >&2
    fi
else
    echo "[*] SourceForge FRS unavailable or key missing — skipping SourceForge ARM64 mirror."
fi

# 3B. Upload full unsplit ARM64 images to Internet Archive FIRST, then verify metadata & build direct-WebSeed .torrents
echo "[*] Uploading full ARM64 ${EDITION} images to Internet Archive (${ARCHIVE_PAGE_URL})..."
ARCHIVE_UPLOADED=0
ARCHIVE_DIRECT_SERVERS=()
if "$IA_BIN" upload "$ARCHIVE_ITEM" "${IA_FILES[@]}" \
    --checksum --retries=5 \
    --metadata="mediatype:software" \
    --metadata="collection:opensource_media" \
    --metadata="title:ImagineOS ARM64 ${RELEASE_VER} (openSUSE Tumbleweed aarch64 + KDE Plasma 6)" \
    --metadata="creator:ImagineOS Project" \
    --metadata="subject:ImagineOS;ARM64;aarch64;Linux;openSUSE;Chromebook;Depthcharge;KDE Plasma" \
    --metadata="description:ImagineOS ARM64 (aarch64) Generic UEFI Live ISO and Depthcharge ARM Chromebook images (Rockchip RK3399 gru, MediaTek MT8173/MT8183/MT8192, Qualcomm Snapdragon 7c trogdor)."; then
    sleep 8
    IA_VERIFY_OUT="$(python3 - "$ARCHIVE_ITEM" "${ED_FNAME[@]}" <<'PYVERIFY'
import json, sys, urllib.request
item = sys.argv[1]
want = [x for x in sys.argv[2:] if x]
try:
    d = json.loads(urllib.request.urlopen(f"https://archive.org/metadata/{item}", timeout=30).read().decode())
except Exception as e:
    print(f"ERR={e}")
    sys.exit(1)
present = {f.get("name"): int(f.get("size", 0)) for f in d.get("files", [])}
missing = [w for w in want if present.get(w, 0) < 100_000_000]
if missing:
    print("MISSING=" + ",".join(missing))
    sys.exit(1)
d1, d2, idir = d.get("d1", ""), d.get("d2", ""), d.get("dir", "")
for srv in (d1, d2):
    if srv and idir:
        print(f"SRV=https://{srv}{idir}")
print("OK=1")
PYVERIFY
    )" || true
    if grep -q '^OK=1$' <<< "$IA_VERIFY_OUT"; then
        ARCHIVE_UPLOADED=1
        while IFS= read -r ln; do
            [[ "$ln" == SRV=* ]] && ARCHIVE_DIRECT_SERVERS+=("${ln#SRV=}")
        done <<< "$IA_VERIFY_OUT"
        echo "[+] Verified all ${#ED_FNAME[@]} ARM64 ${EDITION} images on Internet Archive (${#ARCHIVE_DIRECT_SERVERS[@]} direct HTTP 206 WebSeed nodes)!"
    else
        echo "[!] Warning: Internet Archive metadata check incomplete: ${IA_VERIFY_OUT}" >&2
    fi
fi

# Build BEP-19 .torrent files with direct non-redirecting HTTP 206 WebSeeds (zero-dependency make-torrent.py)
TORRENT_FILES=()
TORRENT_NOTES_MD=""
if [[ ( "$SF_UPLOADED" -eq 1 || "$ARCHIVE_UPLOADED" -eq 1 ) && -f "${PROJECT_DIR}/tools/make-torrent.py" ]]; then
    for key in uefi_live chromebook_gru chromebook_mediatek chromebook_trogdor; do
        f="${TARGET_FILES[$key]:-}"
        [[ -n "$f" && -f "$f" ]] || continue
        bn="$(basename "$f")"
        t_file="${STAGE_DIR}/${bn}.torrent"
        WS_ARGS=()
        if [[ "$SF_UPLOADED" -eq 1 && -n "$SF_PROJECT" ]]; then
            WS_ARGS+=(--webseed "https://master.dl.sourceforge.net/project/${SF_PROJECT}/releases-arm64/${RELEASE_TAG}/${bn}")
            WS_ARGS+=(--webseed "https://downloads.sourceforge.net/project/${SF_PROJECT}/releases-arm64/${RELEASE_TAG}/${bn}")
        fi
        if [[ "$ARCHIVE_UPLOADED" -eq 1 ]]; then
            for srv in "${ARCHIVE_DIRECT_SERVERS[@]}"; do
                WS_ARGS+=(--webseed "${srv}/${bn}")
            done
            WS_ARGS+=(--webseed "https://archive.org/download/${ARCHIVE_ITEM}/${bn}")
        fi
        echo "[*] Building direct-WebSeed .torrent for ${bn}..."
        if python3 "${PROJECT_DIR}/tools/make-torrent.py" "$f" \
            -o "$t_file" \
            --comment "Official ImagineOS ARM64 ${RELEASE_VER} (${bn}) with direct HTTP WebSeeds" \
            "${WS_ARGS[@]}" >/dev/null; then
            ASSETS+=("$t_file")
            TORRENT_FILES+=("$t_file")
            ED_TORRENT["$key"]="https://github.com/${GITHUB_REPO}/releases/download/${RELEASE_TAG}/${bn}.torrent"
            # Leave magnet blank: zero-peer magnets cannot fetch metadata from BEP-19 HTTP WebSeeds
            ED_MAGNET["$key"]=""
            TORRENT_NOTES_MD+="- **${bn}** (${ED_SIZE[$key]}): [Download \`.torrent\` (HTTP WebSeed)](${ED_TORRENT[$key]})"$'\n'
        else
            echo "[!] Warning: failed to build .torrent for ${bn}" >&2
        fi
    done
    if [[ "$ARCHIVE_UPLOADED" -eq 1 && ${#TORRENT_FILES[@]} -gt 0 ]]; then
        "$IA_BIN" upload "$ARCHIVE_ITEM" "${TORRENT_FILES[@]}" --checksum --retries=3 >/dev/null 2>&1 || true
    fi
    if [[ "$SF_UPLOADED" -eq 1 && ${#TORRENT_FILES[@]} -gt 0 ]]; then
        rsync -aLvP -e "$SF_SSH_CMD" "${TORRENT_FILES[@]}" "${SF_DEST_BASE}/${RELEASE_TAG}/" >/dev/null 2>&1 || true
    fi
fi
if [[ "$ARCHIVE_UPLOADED" -ne 1 ]]; then
    for key in uefi_live chromebook_gru chromebook_mediatek chromebook_trogdor; do
        ED_ARCHIVE["$key"]=""
    done
fi

# 4. Create/Update GitHub Release and upload split parts + torrents with retries
NOTES_FILE="${STAGE_DIR}/RELEASE_NOTES.md"
cat <<NOTES_EOF > "$NOTES_FILE"
# ImagineOS ARM64 (${RELEASE_VER})

Native **64-bit ARM (\`aarch64\`)** builds of **ImagineOS** on **openSUSE Tumbleweed ARM64** featuring our Custom KDE Plasma Desktop theme, ArtCraft Launcher + all 19 native ARM64 apps, Euro-Office, Helium, LibreWolf, Aerion Mail, BentoPDF, RustDesk, AM-GUI, Bazaar, native Flutter AppImagePool, \`rttx\`, \`ananicy-cpp\`, \`schbench\`, open-source GPU drivers (\`panfrost\`/\`freedreno\`/\`nouveau\`+\`NVK\`), and optional **Box64 / FEX-Emu** (\`imagineos-x86-emu\`).

## Full Direct Downloads (Internet Archive)
- **Archive.org Item Page (all full unsplit ISOs & Chromebook \`.img.xz\` images):** ${ARCHIVE_PAGE_URL}

## BitTorrent Downloads (Direct HTTP WebSeeds)
Open the \`.torrent\` file in any BitTorrent client (qBittorrent, Transmission, KTorrent, etc.) — downloads start immediately from direct Archive.org HTTP 206 WebSeeds even with zero peers:
${TORRENT_NOTES_MD}
## Booting Depthcharge ARM Chromebook Images (\`.img.xz\`)
1. Enable ChromeOS Developer Mode and USB boot: \`sudo crossystem dev_boot_usb=1 dev_boot_signed_only=0\`
2. Flash the matching family \`.img.xz\` (\`gru\` RK3399, \`mediatek\` MT8173/8183/8192, or \`trogdor\` Snapdragon 7c) to USB/SD with BalenaEtcher, Raspberry Pi Imager, or \`dd\`.
3. Press **\`Ctrl+U\`** at the Developer Mode screen to boot ImagineOS ARM64.
4. *(Optional)* Run \`sudo imagineos-install-to-emmc\` from the booted USB/SD session to install permanently to internal eMMC.
NOTES_EOF

if ! gh release view "$RELEASE_TAG" --repo "$GITHUB_REPO" >/dev/null 2>&1; then
    gh release create "$RELEASE_TAG" \
        --repo "$GITHUB_REPO" \
        --title "ImagineOS ARM64 ${RELEASE_VER}" \
        --notes-file "$NOTES_FILE" \
        --prerelease
else
    gh release edit "$RELEASE_TAG" \
        --repo "$GITHUB_REPO" \
        --title "ImagineOS ARM64 ${RELEASE_VER}" \
        --notes-file "$NOTES_FILE"
fi

idx=0
for asset in "${ASSETS[@]}"; do
    idx=$((idx + 1))
    ab="$(basename "$asset")"
    echo "[*] Uploading GitHub ARM64 asset (${idx}/${#ASSETS[@]}): ${ab}..."
    ok=0
    for attempt in 1 2 3 4; do
        if gh release upload "$RELEASE_TAG" "$asset" --repo "$GITHUB_REPO" --clobber; then
            ok=1
            break
        fi
        echo "[!] Attempt ${attempt}/4 failed for ${ab} — retrying in 10s..." >&2
        sleep 10
    done
    [[ "$ok" -eq 1 ]] || { echo "[!] Failed to upload ${ab}" >&2; exit 1; }
done

# 5. Merge into website/arm64-latest.json and push to GitHub Pages (imagineos.net)
ARM_JSON="${PROJECT_DIR}/website/arm64-latest.json"
python3 - "$ARM_JSON" "$EDITION" "$RELEASE_VER" "$RELEASE_TAG" "$GITHUB_REPO" "$SF_PROJECT_URL" "$ARCHIVE_PAGE_URL" \
    "${ED_FNAME[uefi_live]:-}" "${ED_SIZE[uefi_live]:-}" "${ED_SHA[uefi_live]:-}" "${ED_SF[uefi_live]:-}" "${ED_ARCHIVE[uefi_live]:-}" "${ED_TORRENT[uefi_live]:-}" "${ED_MAGNET[uefi_live]:-}" \
    "${ED_FNAME[chromebook_gru]:-}" "${ED_SIZE[chromebook_gru]:-}" "${ED_SHA[chromebook_gru]:-}" "${ED_SF[chromebook_gru]:-}" "${ED_ARCHIVE[chromebook_gru]:-}" "${ED_TORRENT[chromebook_gru]:-}" "${ED_MAGNET[chromebook_gru]:-}" \
    "${ED_FNAME[chromebook_mediatek]:-}" "${ED_SIZE[chromebook_mediatek]:-}" "${ED_SHA[chromebook_mediatek]:-}" "${ED_SF[chromebook_mediatek]:-}" "${ED_ARCHIVE[chromebook_mediatek]:-}" "${ED_TORRENT[chromebook_mediatek]:-}" "${ED_MAGNET[chromebook_mediatek]:-}" \
    "${ED_FNAME[chromebook_trogdor]:-}" "${ED_SIZE[chromebook_trogdor]:-}" "${ED_SHA[chromebook_trogdor]:-}" "${ED_SF[chromebook_trogdor]:-}" "${ED_ARCHIVE[chromebook_trogdor]:-}" "${ED_TORRENT[chromebook_trogdor]:-}" "${ED_MAGNET[chromebook_trogdor]:-}" <<'PYJSON'
import datetime, json, sys
from pathlib import Path

p = Path(sys.argv[1])
edition, ver, tag, repo, sf_proj, arch_page = sys.argv[2:8]
args = sys.argv[8:]

data = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
data["version"] = ver
data["tag"] = tag
data["published_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
data["github_release_url"] = f"https://github.com/{repo}/releases/tag/{tag}"
if sf_proj:
    data["sourceforge_project_url"] = sf_proj
data["archive_item_url"] = arch_page
editions = data.setdefault("editions", {})
ed_block = {}
keys = ["uefi_live", "chromebook_gru", "chromebook_mediatek", "chromebook_trogdor"]
for idx, k in enumerate(keys):
    fn, sz, sha, sf, arch, tor, mag = args[idx*7:(idx+1)*7]
    if fn:
        ed_block[k] = {
            "filename": fn,
            "size": sz,
            "sha256": sha,
            "sourceforge_url": sf,
            "archive_url": arch,
            "torrent_url": tor,
            "magnet_url": mag,
        }
editions[edition] = ed_block
p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
print(f"Updated {p} with {edition} ({len(ed_block)} targets)")
PYJSON

cd "$PROJECT_DIR"
git fetch origin
git pull --rebase --autostash origin main
git add website/arm64-latest.json
if ! git diff --cached --quiet; then
    git commit -m "Publish ImagineOS ARM64 (${EDITION}) ${RELEASE_VER} to website"
    git push origin main
fi

echo "[+] ImagineOS ARM64 (${EDITION}) ${RELEASE_VER} published cleanly!"
