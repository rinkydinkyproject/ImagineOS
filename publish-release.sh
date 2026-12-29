#!/usr/bin/env bash
# ==============================================================================
# ImagineOS Automated Build, Verification, GPG Signing & GitHub Release Script
# ==============================================================================
# Usage:
#   ./publish-release.sh [--target all|both|immutable|dvd-usb|live|immutable-dvd-usb|immutable-live] [--from-existing]
#                        [--scheduled] [--refresh-extras] [--dry-run]
#
# Safety Guarantees:
#   - Uses exclusive flock so manual, Actions, and scheduled runs never collide.
#   - Aborts immediately (publishes NOTHING) if any ISO build or checkmedia fails.
#   - Skips publishing if no new ISO build exists since the last published release.
#   - Splits ISOs into 1,900 MiB parts (< 2 GiB GitHub Releases asset limit).
#   - Generates SHA256SUMS.txt (full ISOs + all split parts) & GPG-signs it.
# ==============================================================================
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
GITHUB_REPO="${GITHUB_REPO:-rinkydinkyproject/ImagineOS}"
GPG_HOME="${GPG_HOME:-$HOME/.gnupg-imagineos-release}"
GPG_SIGNER="${GPG_SIGNER:-releases@imagineos.net}"
STATE_DIR="${STATE_DIR:-$HOME/.imagineos-release-state}"
SPLIT_CHUNK_SIZE="${SPLIT_CHUNK_SIZE:-1900M}"
# Primary full-ISO CDN: Internet Archive (archive.org) — 100% free, unlimited storage, single unsplit ISOs + BitTorrent!
# Configure once on build host with: ~/.local/bin/ia configure
IA_BIN="${IA_BIN:-$(command -v ia 2>/dev/null || echo "$HOME/.local/bin/ia")}"
ARCHIVE_ORG_ENABLED="${ARCHIVE_ORG_ENABLED:-1}"
ARCHIVE_ITEM_PREFIX="${ARCHIVE_ITEM_PREFIX:-imagineos}"

# Primary fast global mirror: SourceForge FRS (configured via ~/.config/imagineos/sourceforge.env)
# Expected keys in ~/.config/imagineos/sourceforge.env:
#   SF_USER="your-sf-username"
#   SF_PROJECT="imagineos"
#   SF_SSH_KEY="$HOME/.ssh/id_ed25519_sourceforge"
#   SF_PRUNE_OLD=1   # Keep latest release on SourceForge (within 20-30 GB quota); Archive.org keeps all older releases
if [[ -f "$HOME/.config/imagineos/sourceforge.env" ]]; then
    # shellcheck disable=SC1091
    source "$HOME/.config/imagineos/sourceforge.env"
fi
SF_USER="${SF_USER:-}"
SF_PROJECT="${SF_PROJECT:-}"
SF_SSH_KEY="${SF_SSH_KEY:-$HOME/.ssh/id_ed25519_sourceforge}"
SF_PRUNE_OLD="${SF_PRUNE_OLD:-1}"
SOURCEFORGE_DEST="${SOURCEFORGE_DEST:-}"
if [[ -z "$SOURCEFORGE_DEST" && -n "$SF_USER" && -n "$SF_PROJECT" ]]; then
    SOURCEFORGE_DEST="${SF_USER}@frs.sourceforge.net:/home/frs/project/${SF_PROJECT}/releases"
fi
MIRROR_BASE_URL="${MIRROR_BASE_URL:-}"
MIRROR_MODE="${MIRROR_MODE:-keep3}"

TARGET="both"
FROM_EXISTING=0
SCHEDULED=0
REFRESH_EXTRAS=0
DRY_RUN=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --target)
            TARGET="${2:-both}"
            shift 2
            ;;
        --from-existing)
            FROM_EXISTING=1
            shift
            ;;
        --scheduled)
            SCHEDULED=1
            shift
            ;;
        --refresh-extras)
            REFRESH_EXTRAS=1
            shift
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            sed -n '2,18p' "$0"
            exit 0
            ;;
        *)
            echo "[!] Unknown option: $1" >&2
            exit 1
            ;;
    esac
done

case "$TARGET" in
    all|both|immutable|dvd-usb|live|immutable-dvd-usb|immutable-live) ;;
    *)
        echo "[!] Invalid --target '$TARGET' (expected: all, both, immutable, dvd-usb, live, immutable-dvd-usb, or immutable-live)" >&2
        exit 1
        ;;
esac

# Exclusive lock prevents concurrent scheduled + Actions + manual runs
exec 9>/tmp/imagineos-release.lock
if ! flock -n 9; then
    echo "[!] Another ImagineOS release/build job is already running; exiting." >&2
    exit 0
fi

mkdir -p "$STATE_DIR"

if ! command -v gh >/dev/null 2>&1; then
    echo "[!] GitHub CLI (gh) is not installed." >&2
    exit 1
fi
if [[ "$DRY_RUN" -eq 0 ]] && ! gh auth status >/dev/null 2>&1; then
    echo "[!] GitHub CLI is not authenticated. Run 'gh auth login' first." >&2
    exit 1
fi

# Unified build timestamp across both DVD-USB and Live ISOs
export BUILD_DATE="${BUILD_DATE:-$(date +%Y.%m.%d-%H%M)}"
export DISTRO_VERSION="${DISTRO_VERSION:-${DISTRO_RELEASE:-0.9}-${BUILD_DATE}}"
source "${PROJECT_DIR}/distro.conf"

# Scheduled guard: skip unnecessary rebuilds if git HEAD & Slowroll/extra cache unchanged
if [[ "$SCHEDULED" -eq 1 && "$FROM_EXISTING" -eq 0 ]]; then
    CUR_HEAD="$(git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null || echo 'nogit')"
    LAST_HEAD="$(cat "${STATE_DIR}/last_scheduled_head" 2>/dev/null || true)"
    LAST_TS="$(cat "${STATE_DIR}/last_published_epoch" 2>/dev/null || echo 0)"
    NOW_TS="$(date +%s)"
    AGE_DAYS=$(( (NOW_TS - LAST_TS) / 86400 ))
    # Only proceed on schedule if repo has new commits OR >= 25 days elapsed since last release (monthly Slowroll cycle)
    if [[ "$CUR_HEAD" == "$LAST_HEAD" && "$AGE_DAYS" -lt 25 ]]; then
        echo "[*] Scheduled check: no new commits and last release was ${AGE_DAYS} day(s) ago (<25d). Skipping build & release."
        exit 0
    fi
    REFRESH_EXTRAS=1
fi

if [[ "$REFRESH_EXTRAS" -eq 1 && "$FROM_EXISTING" -eq 0 ]]; then
    echo "[*] Refreshing upstream extras, browser extensions, and GPG keys..."
    "${PROJECT_DIR}/fetch-extras.sh" --refresh
fi

WANT_DVD=0
WANT_LIVE=0
WANT_IMM_DVD=0
WANT_IMM_LIVE=0
case "$TARGET" in
    all)               WANT_DVD=1; WANT_LIVE=1; WANT_IMM_DVD=1; WANT_IMM_LIVE=1 ;;
    both)              WANT_DVD=1; WANT_LIVE=1 ;;
    immutable)         WANT_IMM_DVD=1; WANT_IMM_LIVE=1 ;;
    dvd-usb)           WANT_DVD=1 ;;
    live)              WANT_LIVE=1 ;;
    immutable-dvd-usb) WANT_IMM_DVD=1 ;;
    immutable-live)    WANT_IMM_LIVE=1 ;;
esac

DVD_ISO=""
LIVE_ISO=""
IMM_DVD_ISO=""
IMM_LIVE_ISO=""

if [[ "$FROM_EXISTING" -eq 0 ]]; then
    # Always roll latest KuvaHaus & upstream RPM updates into imagineos-repo before building ISOs
    if [[ -x "${PROJECT_DIR}/tools/build-kuvahaus-rpm.sh" ]]; then
        echo "[*] Checking KuvaHaus source freshness before ISO builds..."
        "${PROJECT_DIR}/tools/build-kuvahaus-rpm.sh" --if-changed --publish
    fi
    if [[ -x "${PROJECT_DIR}/tools/sync-upstream-rpms.sh" ]]; then
        echo "[*] Syncing latest upstream GitHub RPMs before ISO builds..."
        "${PROJECT_DIR}/tools/sync-upstream-rpms.sh" --publish || true
    fi
    if [[ "$WANT_DVD" -eq 1 ]]; then
        echo "[*] Building Rolling DVD-USB Installer ISO (${DISTRO_VERSION})..."
        IMAGINEOS_IMMUTABLE=0 "${PROJECT_DIR}/build-dvd-remaster.sh"
        DVD_ISO="${PROJECT_DIR}/out-dvd-remaster/${DISTRO_NAME}-${DISTRO_VERSION}-DVD-USB-x86_64.iso"
    fi
    if [[ "$WANT_LIVE" -eq 1 ]]; then
        echo "[*] Building Rolling Live + Calamares ISO (${DISTRO_VERSION})..."
        IMAGINEOS_IMMUTABLE=0 "${PROJECT_DIR}/build-kiwi-live.sh"
        LIVE_ISO="${PROJECT_DIR}/out-kiwi-live/${DISTRO_NAME}-${DISTRO_VERSION}-Live-x86_64.iso"
    fi
    if [[ "$WANT_IMM_DVD" -eq 1 ]]; then
        echo "[*] Building Immutable DVD-USB Installer ISO (${DISTRO_VERSION})..."
        "${PROJECT_DIR}/build-dvd-immutable.sh"
        IMM_DVD_ISO="${PROJECT_DIR}/out-dvd-immutable/${DISTRO_NAME}-Immutable-${DISTRO_VERSION}-DVD-USB-x86_64.iso"
    fi
    if [[ "$WANT_IMM_LIVE" -eq 1 ]]; then
        echo "[*] Building Immutable Live + Calamares ISO (${DISTRO_VERSION})..."
        "${PROJECT_DIR}/build-kiwi-immutable.sh"
        IMM_LIVE_ISO="${PROJECT_DIR}/out-kiwi-immutable/${DISTRO_NAME}-Immutable-${DISTRO_VERSION}-Live-x86_64.iso"
    fi
else
    if [[ "$WANT_DVD" -eq 1 ]]; then
        DVD_ISO="$(ls -1t "${PROJECT_DIR}/out-dvd-remaster/${DISTRO_NAME}-"[0-9]*-DVD*.iso 2>/dev/null | head -n 1 || true)"
    fi
    if [[ "$WANT_LIVE" -eq 1 ]]; then
        LIVE_ISO="$(ls -1t "${PROJECT_DIR}/out-kiwi-live/${DISTRO_NAME}-"[0-9]*-Live*.iso 2>/dev/null | head -n 1 || true)"
    fi
    if [[ "$WANT_IMM_DVD" -eq 1 ]]; then
        IMM_DVD_ISO="$(ls -1t "${PROJECT_DIR}/out-dvd-immutable/${DISTRO_NAME}-Immutable-"*-DVD*.iso 2>/dev/null | head -n 1 || true)"
    fi
    if [[ "$WANT_IMM_LIVE" -eq 1 ]]; then
        IMM_LIVE_ISO="$(ls -1t "${PROJECT_DIR}/out-kiwi-immutable/${DISTRO_NAME}-Immutable-"*-Live*.iso 2>/dev/null | head -n 1 || true)"
    fi
fi

# Collect and strictly verify built ISOs (abort immediately if any requested build is missing or corrupt!)
verify_iso() {
    local iso_path="$1" label="$2" do_checkmedia="$3"
    if [[ -z "$iso_path" || ! -f "$iso_path" ]]; then
        echo "[!] ${label} ISO missing or build failed. Aborting release!" >&2
        exit 1
    fi
    local sz
    sz="$(stat -c%s "$iso_path")"
    if [[ "$sz" -lt 1073741824 ]]; then
        echo "[!] ${label} ISO is unexpectedly small (${sz} bytes). Aborting release!" >&2
        exit 1
    fi
    if [[ "$do_checkmedia" -eq 1 ]]; then
        echo "[*] Verifying ${label} ISO integrity via checkmedia..."
        local cm_out
        cm_out="$(checkmedia "$iso_path" 2>&1)"
        echo "$cm_out"
        if ! grep -q "iso sha256 ok" <<< "$cm_out"; then
            echo "[!] checkmedia verification FAILED for ${iso_path}. Aborting release!" >&2
            exit 1
        fi
    fi
    ISOS+=("$iso_path")
}

ISOS=()
[[ "$WANT_DVD" -eq 1 ]] && verify_iso "$DVD_ISO" "Rolling DVD-USB" 1
[[ "$WANT_LIVE" -eq 1 ]] && verify_iso "$LIVE_ISO" "Rolling Live" 0
[[ "$WANT_IMM_DVD" -eq 1 ]] && verify_iso "$IMM_DVD_ISO" "Immutable DVD-USB" 1
[[ "$WANT_IMM_LIVE" -eq 1 ]] && verify_iso "$IMM_LIVE_ISO" "Immutable Live" 0

if [[ ${#ISOS[@]} -eq 0 ]]; then
    echo "[!] No verified ISOs found to publish. Exiting without creating a release." >&2
    exit 1
fi

# Derive release version tag from the newest ISO filename (preserves YYYY.MM.DD-HHMM cadence)
FIRST_BASE="$(basename "${ISOS[0]}")"
if [[ "$FIRST_BASE" =~ (([0-9]+\.[0-9]+-)?[0-9]{4}\.[0-9]{2}\.[0-9]{2}-[0-9]{4}) ]]; then
    RELEASE_VER="${BASH_REMATCH[1]}"
else
    RELEASE_VER="${DISTRO_VERSION}"
fi
RELEASE_TAG="v${RELEASE_VER}"

# Compute combined SHA-256 fingerprint across all verified ISOs; skip if already published!
COMBINED_SHA=""
for iso in "${ISOS[@]}"; do
    h="$(sha256sum "$iso" | awk '{print $1}')"
    COMBINED_SHA+="$(basename "$iso"):${h}"$'\n'
done
NEW_FINGERPRINT="$(printf '%s' "$COMBINED_SHA" | sha256sum | awk '{print $1}')"
LAST_FINGERPRINT="$(cat "${STATE_DIR}/last_published.fingerprint" 2>/dev/null || true)"

if [[ "$NEW_FINGERPRINT" == "$LAST_FINGERPRINT" ]]; then
    echo "[*] Verified ISO(s) match the last published release (${NEW_FINGERPRINT:0:12}). No new build to publish — skipping."
    exit 0
fi

if [[ "$DRY_RUN" -eq 0 ]] && gh release view "$RELEASE_TAG" --repo "$GITHUB_REPO" >/dev/null 2>&1; then
    echo "[*] Release tag ${RELEASE_TAG} already exists on ${GITHUB_REPO}. Skipping duplicate release."
    exit 0
fi

# Stage split parts (<2 GiB each), SHA256SUMS.txt, GPG signature, and reassembly script
STAGE_DIR="${PROJECT_DIR}/release-stage/${RELEASE_TAG}"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"
trap 'rm -rf "$STAGE_DIR"' EXIT

SUMS_FILE="${STAGE_DIR}/SHA256SUMS.txt"
: > "$SUMS_FILE"

ISO_TABLE=""
ASSEMBLE_CMDS_LINUX=""
ASSEMBLE_CMDS_WIN=""

for iso in "${ISOS[@]}"; do
    base="$(basename "$iso")"
    # Normalize any legacy "-DVD-x86_64.iso" filename to "-DVD-USB-x86_64.iso" for GitHub Releases
    if [[ "$base" == *-DVD-x86_64.iso ]]; then
        base="${base/-DVD-x86_64.iso/-DVD-USB-x86_64.iso}"
    fi
    size_h="$(du -h "$iso" | awk '{print $1}')"
    full_sha="$(sha256sum "$iso" | awk '{print $1}')"
    echo "${full_sha}  ${base}" >> "$SUMS_FILE"

    echo "[*] Splitting ${base} (${size_h}) into ${SPLIT_CHUNK_SIZE} parts..."
    split -b "$SPLIT_CHUNK_SIZE" -d -a 2 "$iso" "${STAGE_DIR}/${base}.part."

    part_count="$(ls -1 "${STAGE_DIR}/${base}.part."* | wc -l)"
    for p in "${STAGE_DIR}/${base}.part."*; do
        pbase="$(basename "$p")"
        psha="$(sha256sum "$p" | awk '{print $1}')"
        echo "${psha}  ${pbase}" >> "$SUMS_FILE"
    done

    if [[ "$base" == *"-Immutable-"*"-Live-"* ]]; then
        edition="Immutable Live Desktop + Calamares"
    elif [[ "$base" == *"-Immutable-"* ]]; then
        edition="Immutable DVD-USB Offline Installer"
    elif [[ "$base" == *"-Live-"* ]]; then
        edition="Rolling Live Desktop + Calamares"
    else
        edition="Rolling DVD-USB Offline Installer"
    fi
    ISO_TABLE+="| **${edition}** | \`${base}\` | ${size_h} (${part_count} parts) | \`${full_sha}\` |"$'\n'
    ASSEMBLE_CMDS_LINUX+="cat ${base}.part.* > ${base}"$'\n'
    ASSEMBLE_CMDS_WIN+="copy /b ${base}.part.* ${base}"$'\n'
done

# Export public release signing key and GPG-sign SHA256SUMS.txt
PUB_KEY_SRC="${PROJECT_DIR}/assets/IMAGINEOS-RELEASE-KEY.asc"
if [[ -d "$GPG_HOME" ]] && gpg --homedir "$GPG_HOME" --list-secret-keys "$GPG_SIGNER" >/dev/null 2>&1; then
    gpg --homedir "$GPG_HOME" --armor --export "$GPG_SIGNER" > "$PUB_KEY_SRC"
    cp -f "$PUB_KEY_SRC" "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc"
    gpg --homedir "$GPG_HOME" --batch --yes --armor --detach-sign \
        -u "$GPG_SIGNER" -o "${STAGE_DIR}/SHA256SUMS.txt.asc" "$SUMS_FILE"
    gpg --homedir "$GPG_HOME" --verify "${STAGE_DIR}/SHA256SUMS.txt.asc" "$SUMS_FILE"
    GPG_FPR="$(gpg --homedir "$GPG_HOME" --with-colons --fingerprint "$GPG_SIGNER" | awk -F: '$1=="fpr"{print $10; exit}')"
else
    echo "[!] GPG release signing key not found in ${GPG_HOME}. Aborting unsigned release!" >&2
    exit 1
fi

# Create 1-command Linux/macOS verify & reassemble helper attached to the release
cat <<'ASM_EOF' > "${STAGE_DIR}/assemble-and-verify.sh"
#!/usr/bin/env bash
set -euo pipefail

echo "=== ImagineOS Release Verifier & ISO Assembler ==="
if [ -f IMAGINEOS-RELEASE-KEY.asc ] && [ -f SHA256SUMS.txt.asc ] && command -v gpg >/dev/null 2>&1; then
    echo "[1/3] Importing public key & verifying GPG signature..."
    gpg --import IMAGINEOS-RELEASE-KEY.asc >/dev/null 2>&1 || true
    gpg --verify SHA256SUMS.txt.asc SHA256SUMS.txt
fi

echo "[2/3] Reassembling downloaded ISO part(s)..."
FOUND=0
for first_part in *.iso.part.00; do
    [ -f "$first_part" ] || continue
    iso_name="${first_part%.part.00}"
    echo "  -> Joining ${iso_name}.part.* into ${iso_name}..."
    cat "${iso_name}.part."* > "$iso_name"
    FOUND=1
done
if [ "$FOUND" -eq 0 ]; then
    echo "[!] No *.iso.part.00 files found in current directory." >&2
    exit 1
fi

echo "[3/3] Verifying SHA-256 checksums..."
sha256sum -c --ignore-missing SHA256SUMS.txt
echo "[+] All checksums verified! Your ImagineOS ISO is ready to flash to USB or boot in a VM."
ASM_EOF
chmod +x "${STAGE_DIR}/assemble-and-verify.sh"

# Extract latest CHANGELOG.md section + git commits since previous tag
PREV_TAG="$(git -C "$PROJECT_DIR" describe --tags --abbrev=0 2>/dev/null || true)"
if [[ -n "$PREV_TAG" ]]; then
    GIT_LOG="$(git -C "$PROJECT_DIR" log "${PREV_TAG}..HEAD" --pretty=format:"- %s (\`%h\`)" 2>/dev/null || true)"
else
    GIT_LOG="$(git -C "$PROJECT_DIR" log -n 15 --pretty=format:"- %s (\`%h\`)" 2>/dev/null || true)"
fi
[[ -n "$GIT_LOG" ]] || GIT_LOG="- Routine build refresh against latest openSUSE Slowroll packages & upstream apps."

CHANGELOG_TOP=""
if [[ -f "${PROJECT_DIR}/CHANGELOG.md" ]]; then
    CHANGELOG_TOP="$(awk '/^## \[/{if(seen) exit; seen=1} seen{print}' "${PROJECT_DIR}/CHANGELOG.md")"
fi

# ------------------------------------------------------------------------------
# 1. Primary Fast Global Mirror: SourceForge FRS (rsync over SSH)
# ------------------------------------------------------------------------------
SF_UPLOADED=0
SF_PROJECT_URL=""
SF_SSH_CMD="ssh -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=accept-new"
if [[ -f "$SF_SSH_KEY" ]]; then
    SF_SSH_CMD="ssh -i ${SF_SSH_KEY} -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=accept-new"
fi

if [[ -n "$SOURCEFORGE_DEST" && -n "$SF_PROJECT" ]]; then
    SF_PROJECT_URL="https://sourceforge.net/projects/${SF_PROJECT}/files/releases/${RELEASE_TAG}/"
    if [[ "$DRY_RUN" -eq 0 ]]; then
        echo "[*] Uploading full unsplit ISO(s) to SourceForge fast mirror (${SOURCEFORGE_DEST%/}/${RELEASE_TAG}/)..."
        SF_SFTP_OPTS="-o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=accept-new"
        [[ -f "$SF_SSH_KEY" ]] && SF_SFTP_OPTS="-i ${SF_SSH_KEY} ${SF_SFTP_OPTS}"
        # Quick non-invasive banner check so we fail cleanly if SourceForge FRS is in maintenance
        if ! timeout 8 bash -c 'exec 3<>/dev/tcp/frs.sourceforge.net/22; head -n 1 <&3' 2>/dev/null | grep -q '^SSH-'; then
            echo "[!] Warning: SourceForge FRS (frs.sourceforge.net:22) is currently offline/unavailable; skipping SourceForge mirror for now." >&2
        else
            # SourceForge FRS runs rsync 3.1.4dev (no --mkpath), so pre-create directories via sftp
            sftp $SF_SFTP_OPTS "${SF_USER}@frs.sourceforge.net" >/dev/null 2>&1 <<SFTP_MK || true
-mkdir /home/frs/project/${SF_PROJECT}/releases
-mkdir /home/frs/project/${SF_PROJECT}/releases/${RELEASE_TAG}
SFTP_MK
            # Stage symlinks and upload all ISOs + checksums in ONE single rsync SSH session (avoids tripping FRS rate limits)
            SF_BATCH_DIR="$(mktemp -d "${STAGE_DIR}/sf-batch.XXXXXX")"
            for iso in "${ISOS[@]}"; do
                base="$(basename "$iso")"
                [[ "$base" == *-DVD-x86_64.iso ]] && base="${base/-DVD-x86_64.iso/-DVD-USB-x86_64.iso}"
                ln -sf "$iso" "${SF_BATCH_DIR}/${base}"
            done
            ln -sf "$SUMS_FILE" "${SF_BATCH_DIR}/SHA256SUMS.txt"
            [[ -f "${STAGE_DIR}/SHA256SUMS.txt.asc" ]] && ln -sf "${STAGE_DIR}/SHA256SUMS.txt.asc" "${SF_BATCH_DIR}/SHA256SUMS.txt.asc"
            [[ -f "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc" ]] && ln -sf "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc" "${SF_BATCH_DIR}/IMAGINEOS-RELEASE-KEY.asc"
            if rsync -aLvP --partial -e "$SF_SSH_CMD" "${SF_BATCH_DIR}/" "${SOURCEFORGE_DEST%/}/${RELEASE_TAG}/"; then
                SF_UPLOADED=1
            else
                echo "[!] Warning: SourceForge batched rsync upload failed." >&2
            fi
            rm -rf "$SF_BATCH_DIR"
        fi
        if [[ "$SF_UPLOADED" -eq 1 ]]; then
            echo "[+] SourceForge fast mirror upload complete: ${SF_PROJECT_URL}"
            # Keep SourceForge storage tidy (within 20-30 GB FOSS guideline); Archive.org retains all past releases
            if [[ "$SF_PRUNE_OLD" -eq 1 && -n "$SF_USER" ]]; then
                echo "[*] Pruning older release directories on SourceForge (keeping ${RELEASE_TAG})..."
                SF_EMPTY="$(mktemp -d)"
                SF_SFTP_OPTS="-o BatchMode=yes -o StrictHostKeyChecking=accept-new"
                [[ -f "$SF_SSH_KEY" ]] && SF_SFTP_OPTS="-i ${SF_SSH_KEY} ${SF_SFTP_OPTS}"
                for old_dir in $(sftp $SF_SFTP_OPTS "${SF_USER}@frs.sourceforge.net" <<< "ls -1 /home/frs/project/${SF_PROJECT}/releases" 2>/dev/null | awk -F/ '/\/releases\/v/{print $NF}' | sort -u); do
                    [[ -z "$old_dir" || "$old_dir" == "$RELEASE_TAG" ]] && continue
                    rsync -r --delete -e "$SF_SSH_CMD" "${SF_EMPTY}/" "${SOURCEFORGE_DEST%/}/${old_dir}/" >/dev/null 2>&1 || true
                    sftp $SF_SFTP_OPTS "${SF_USER}@frs.sourceforge.net" <<< "rmdir /home/frs/project/${SF_PROJECT}/releases/${old_dir}" >/dev/null 2>&1 || true
                done
                rm -rf "$SF_EMPTY"
            fi
        fi
    else
        echo "[DRY-RUN] Would rsync full ISOs to SourceForge: ${SOURCEFORGE_DEST%/}/${RELEASE_TAG}/"
    fi
else
    echo "[*] SourceForge mirror not configured yet (~/.config/imagineos/sourceforge.env); using Archive.org + WebSeed Torrents."
fi

# ------------------------------------------------------------------------------
# 2. Permanent Fallback & Historical Archive: Internet Archive (archive.org)
#    (Uploaded BEFORE generating .torrent files so direct non-redirecting WebSeed
#     storage URLs can be embedded and verified live!)
# ------------------------------------------------------------------------------
ARCHIVE_ITEM="${ARCHIVE_ITEM_PREFIX}-${RELEASE_VER//./-}"
ARCHIVE_PAGE_URL="https://archive.org/details/${ARCHIVE_ITEM}"
ARCHIVE_UPLOADED=0
ARCHIVE_DIRECT_SERVERS=()
PRIMARY_LINKS_MD=""
TORRENT_LINKS_MD=""
ARCHIVE_LINKS_MD=""
ARCHIVE_JSON_ENTRIES=""

if [[ "$ARCHIVE_ORG_ENABLED" -eq 1 && "$DRY_RUN" -eq 0 && -x "$IA_BIN" ]]; then
    if [[ -f "$HOME/.config/internetarchive/ia.ini" || -f "$HOME/.ia" || ( -n "${IAS3_ACCESS_KEY:-}" && -n "${IAS3_SECRET_KEY:-}" ) ]]; then
        echo "[*] Uploading full unsplit ISO(s) to Internet Archive (${ARCHIVE_PAGE_URL})..."
        IA_FILES=("$SUMS_FILE" "${STAGE_DIR}/SHA256SUMS.txt.asc" "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc")
        for iso in "${ISOS[@]}"; do
            IA_FILES+=("$iso")
        done
        if "$IA_BIN" upload "$ARCHIVE_ITEM" "${IA_FILES[@]}" \
            --metadata="mediatype:software" \
            --metadata="collection:open_source_software" \
            --metadata="title:ImagineOS ${RELEASE_VER} (openSUSE Slowroll + KDE Plasma 6)" \
            --metadata="creator:ImagineOS Project (rinkydinkyproject)" \
            --metadata="subject:ImagineOS;Linux;openSUSE;Slowroll;KDE Plasma;Gaming Linux" \
            --metadata="description:Official ImagineOS ${RELEASE_VER} verified DVD-USB and Live ISO images with GPG-signed SHA256SUMS." \
            --checksum \
            --retries 5; then
            # Verify via Archive.org metadata API that EVERY ISO actually landed (no silent 404s!)
            sleep 5
            META_CHECK="$(python3 - "$ARCHIVE_ITEM" "${ISOS[@]}" <<'PYMETA' || true
import json, os, sys, urllib.request
item = sys.argv[1]
want = [os.path.basename(x) for x in sys.argv[2:]]
d = json.loads(urllib.request.urlopen(f"https://archive.org/metadata/{item}", timeout=20).read().decode())
present = {f.get("name"): int(f.get("size", 0)) for f in d.get("files", [])}
ok = all(present.get(w, 0) > 100_000_000 for w in want)
d1, d2, idir = d.get("d1", ""), d.get("d2", ""), d.get("dir", "")
print(f"OK={1 if ok else 0}")
for srv in (d1, d2):
    if srv and idir:
        print(f"SRV=https://{srv}{idir}")
PYMETA
)"
            if grep -q '^OK=1$' <<< "$META_CHECK"; then
                ARCHIVE_UPLOADED=1
                while IFS= read -r line; do
                    [[ "$line" == SRV=* ]] && ARCHIVE_DIRECT_SERVERS+=("${line#SRV=}")
                done <<< "$META_CHECK"
                echo "[+] Internet Archive upload verified live: ${ARCHIVE_PAGE_URL} (${#ARCHIVE_DIRECT_SERVERS[@]} direct WebSeed host(s))"
            else
                echo "[!] Warning: Internet Archive metadata check showed missing ISO(s); marking ARCHIVE_UPLOADED=0." >&2
            fi
        else
            echo "[!] Warning: Internet Archive upload failed; continuing with remaining mirrors." >&2
        fi
    else
        echo "[*] Internet Archive CLI not configured yet (run '~/.local/bin/ia configure' once to enable Archive.org fallback)."
    fi
fi

# ------------------------------------------------------------------------------
# 3. Generate BitTorrent (.torrent) + Direct Non-Redirecting BEP-19 HTTP WebSeeds
#    (Only generated when at least one verified HTTP WebSeed mirror is live!)
# ------------------------------------------------------------------------------
TORRENT_FILES=()
declare -A EDITION_TORRENT_URL=()
declare -A EDITION_MAGNET_URL=()

if [[ "$SF_UPLOADED" -eq 1 || "$ARCHIVE_UPLOADED" -eq 1 ]]; then
    for iso in "${ISOS[@]}"; do
        base="$(basename "$iso")"
        [[ "$base" == *-DVD-x86_64.iso ]] && base="${base/-DVD-x86_64.iso/-DVD-USB-x86_64.iso}"
        t_file="${STAGE_DIR}/${base}.torrent"
        m_file="${STAGE_DIR}/${base}.magnet"
        WS_ARGS=()
        if [[ "$SF_UPLOADED" -eq 1 && -n "$SF_PROJECT" ]]; then
            WS_ARGS+=(--webseed "https://master.dl.sourceforge.net/project/${SF_PROJECT}/releases/${RELEASE_TAG}/${base}")
            WS_ARGS+=(--webseed "https://downloads.sourceforge.net/project/${SF_PROJECT}/releases/${RELEASE_TAG}/${base}")
        fi
        if [[ "$ARCHIVE_UPLOADED" -eq 1 ]]; then
            for srv in "${ARCHIVE_DIRECT_SERVERS[@]}"; do
                WS_ARGS+=(--webseed "${srv}/${base}")
            done
            WS_ARGS+=(--webseed "https://archive.org/download/${ARCHIVE_ITEM}/${base}")
        fi

        echo "[*] Building BEP-19 WebSeed torrent for ${base}..."
        if python3 "${PROJECT_DIR}/tools/make-torrent.py" "$iso" \
            -o "$t_file" \
            --magnet-out "$m_file" \
            --comment "Official ImagineOS ${RELEASE_VER} ISO (${base}) with direct HTTP WebSeeds" \
            "${WS_ARGS[@]}" >/dev/null; then
            TORRENT_FILES+=("$t_file")
            EDITION_TORRENT_URL["$base"]="https://github.com/${GITHUB_REPO}/releases/download/${RELEASE_TAG}/${base}.torrent"
            # Leave magnet blank unless seeded by active BitTorrent peers (zero-peer magnets cannot fetch metadata from HTTP WebSeeds)
            EDITION_MAGNET_URL["$base"]=""
            if [[ "$SF_UPLOADED" -eq 1 && "$DRY_RUN" -eq 0 ]]; then
                rsync -avP -e "$SF_SSH_CMD" "$t_file" "${SOURCEFORGE_DEST%/}/${RELEASE_TAG}/" >/dev/null 2>&1 || true
            fi
        else
            echo "[!] Warning: failed to generate .torrent for ${base}" >&2
        fi
    done
    if [[ "$ARCHIVE_UPLOADED" -eq 1 && ${#TORRENT_FILES[@]} -gt 0 ]]; then
        "$IA_BIN" upload "$ARCHIVE_ITEM" "${TORRENT_FILES[@]}" --checksum --retries 3 >/dev/null 2>&1 || true
    fi
fi

for iso in "${ISOS[@]}"; do
    base="$(basename "$iso")"
    [[ "$base" == *-DVD-x86_64.iso ]] && base="${base/-DVD-x86_64.iso/-DVD-USB-x86_64.iso}"
    size_h="$(du -h "$iso" | awk '{print $1}')"
    full_sha="$(sha256sum "$iso" | awk '{print $1}')"
    if [[ "$base" == *"-Immutable-"*"-Live-"* ]]; then
        edition_label="Immutable Live Desktop + Calamares"
        edition_key="immutable_live"
    elif [[ "$base" == *"-Immutable-"* ]]; then
        edition_label="Immutable DVD-USB Offline Installer"
        edition_key="immutable_dvd_usb"
    elif [[ "$base" == *"-Live-"* ]]; then
        edition_label="Rolling Live Desktop + Calamares"
        edition_key="live"
    else
        edition_label="Rolling DVD-USB Offline Installer"
        edition_key="dvd_usb"
    fi
    sf_dl_url=""
    if [[ "$SF_UPLOADED" -eq 1 && -n "$SF_PROJECT" ]]; then
        sf_dl_url="https://sourceforge.net/projects/${SF_PROJECT}/files/releases/${RELEASE_TAG}/${base}/download"
        PRIMARY_LINKS_MD+="- **${edition_label}** (${size_h}): [Direct Fast Download (SourceForge)](${sf_dl_url})"$'\n'
    fi
    t_url="${EDITION_TORRENT_URL[$base]:-}"
    m_url="${EDITION_MAGNET_URL[$base]:-}"
    if [[ -n "$t_url" ]]; then
        TORRENT_LINKS_MD+="- **${edition_label}** (${size_h}): [Download \`.torrent\` (with HTTP WebSeeds)](${t_url})"$'\n'
    fi
    ia_dl_url="https://archive.org/download/${ARCHIVE_ITEM}/${base}"
    if [[ "$ARCHIVE_UPLOADED" -eq 1 ]]; then
        ARCHIVE_LINKS_MD+="- **${edition_label}** (${size_h}): [Archive.org Fallback Direct ISO](${ia_dl_url}) · [Item Page](${ARCHIVE_PAGE_URL})"$'\n'
    fi
    ARCHIVE_JSON_ENTRIES+="\"${edition_key}\": {\"filename\": \"${base}\", \"size\": \"${size_h}\", \"sha256\": \"${full_sha}\", \"sourceforge_url\": \"${sf_dl_url}\", \"torrent_url\": \"${t_url}\", \"magnet_url\": \"${m_url}\", \"archive_url\": \"$([ "$ARCHIVE_UPLOADED" -eq 1 ] && echo "$ia_dl_url" || echo "")\"},"
done

PRIMARY_DL_SECTION=""
if [[ -n "$PRIMARY_LINKS_MD" ]]; then
    PRIMARY_DL_SECTION+="## Primary Fast Download — Full Single ISO (SourceForge Global Mirror)
${PRIMARY_LINKS_MD}
"
fi
if [[ -n "$TORRENT_LINKS_MD" ]]; then
    PRIMARY_DL_SECTION+="## BitTorrent Download (with HTTP WebSeeds)
Fast peer-to-peer downloads backed by embedded HTTP WebSeeds (works at full speed even with zero peers):
${TORRENT_LINKS_MD}
"
fi
if [[ -n "$ARCHIVE_LINKS_MD" ]]; then
    PRIMARY_DL_SECTION+="## Fallback Mirror — Internet Archive (Permanent Archive)
${ARCHIVE_LINKS_MD}
"
fi

# Generate comprehensive Release Notes (Primary Archive.org + GitHub Mirror + Changelog + Verification)
NOTES_FILE="${STAGE_DIR}/RELEASE_NOTES.md"
cat <<NOTES_EOF > "$NOTES_FILE"
# ImagineOS ${RELEASE_VER}

**Creation, Gaming & Productivity Linux** built on **openSUSE Tumbleweed-Slowroll** and **KDE Plasma 6 (Wayland)**.

${PRIMARY_DL_SECTION}## Included ISO Builds
| Edition | ISO Filename | Size | Full ISO SHA-256 |
|---|---|---|---|
${ISO_TABLE}
## What's Contained in This Build
- **Desktop & Visual Identity**: Custom KDE Plasma Desktop theme (KDE Plasma 6), centered floating Fit-Content panel, custom ImagineOS Start icon, custom wallpaper, animated 3-frame Plymouth boot splash & KDE Plasma 6 splash, themed GRUB2-EFI/BIOS bootloader & Btrfs snapshot entries.
- **Synced Editions (Rolling Slowroll + Immutable Atomic Btrfs, both in DVD-USB & Live)**:
  - **ImagineOS Slowroll (Rolling)**: Traditional mutable openSUSE Slowroll with Snapper Btrfs snapshots, \`zypper\`, and \`imos\`.
  - **ImagineOS Immutable (Atomic Btrfs)**: Read-only root filesystem (\`transactional-update\` + nested writable \`/etc\` + instant Btrfs rollback) with the exact same desktop, performance tuning, and \`imos\` overlay CLI.
- **Installer Modes (DVD-USB vs. Live)**:
  - **DVD-USB**: Boots directly into the **100% offline YaST installer only** (no live desktop environment).
  - **Live**: Boots into a full **Live KDE Plasma 6 desktop** with the **Calamares GUI installer** *(Live CD Login: \`imagineos\` / \`imagineos\`)*.
- **Browsers (Pre-installed Extensions, Zero Setup)**:
  - **LibreWolf** (default) with **uBlock Origin**, **Bitwarden**, and **SponsorBlock** pre-installed offline & auto-updating.
  - **Helium Browser** with built-in Manifest V2 **uBlock Origin** plus pre-installed **Bitwarden** and **SponsorBlock**.
- **Productivity & Creative**: **KuvaHaus** (clean-room unified 32-bit RAW, Develop, Analog Film, Geometry, FX & ArtsyIntel photography workstation + \`kuvahaus-cli\`), **Aerion** (lightweight default email client via Flatpak), **Euro-Office**, **BentoPDF** (100% offline local desktop app), **ArtCraft Launcher** (AppImage), **Strawberry** (audio), **VLC** (video + Packman codecs), and **DaVinci Resolve Flatpak** meta-installer *(note: DaVinci Resolve menu icons appear as placeholders ONLY until DaVinci Resolve is installed via the bundled Flatpak installer)*.
- **Gaming Stack**: **Steam**, **Lutris (\`0.5.23+\`)**, **MangoHud** (32/64-bit), **Goverlay**, **GameMode**, **Wine-Staging**, **Winetricks**, **ProtonUp-Qt** + native **\`protonup-rs\`**, 32/64-bit Mesa Vulkan.
- **Performance & Hardware-Aware Tuning**: \`zstd\` ZRAM swap, gaming/desktop sysctls (\`vm.swappiness=10\`, \`vm.max_map_count=2147483642\`, \`kernel.split_lock_mitigate=0\`, BBR+FQ), NVMe/SSD/HDD I/O schedulers, \`irqbalance\`, \`fstrim.timer\`, and automatic hardware-conditional AMD/NVIDIA/bare-metal kernel tuning.
- **Retroactive Hardware Support**: Broad support for older but still usable/serviceable desktops and laptops—portable legacy SATA/USB/Apple HID initramfs drivers, automatic low-RAM (\`< 6 GiB\`) tuning, bundled \`alsa-firmware\`, and opt-in Broadcom (\`wl\`) Wi-Fi support.
- **System, Apps & Security**: **Chameleon App Store & TUI** (unified installer, system updater, CVE advisories, cross-machine backup/migration & duplicate shortcut cleaner), **ImagineOS Sound Configurator (Experimental)** (Stereo / 2.1 / 5.1 / 7.1 PipeWire surround profiles + \`imos sound\`), **Cockpit Web Console** (System Settings PWA, also accessible at \`https://localhost:9090\`), **AppImagePool** + **Gear Lever** + **AM / AppMan + AM-GUI** + native FUSE2/FUSE3 AppImage support, official **Proton VPN** + OpenVPN/WireGuard, **Tailscale** (+ **Trayscale** GUI), **RustDesk** remote desktop, **RTTX Terminal** + **Konsole**.
- **Software Ecosystem**: **43 3rd party RPM repositories** (Slowroll, Packman Full, Tiers 1–3 with conflict-free priorities) and **10 verified Flatpak remotes**.

## Changelog
${CHANGELOG_TOP}

### Commits in This Release
${GIT_LOG}

## Mirror Download — GitHub Releases (1-Command Auto-Join & Verify)
Use the automatic ImagineOS ISO Downloader to download from GitHub Releases, verify GPG + SHA-256, and reassemble into a single ISO with one command:

- **Linux / macOS**:
  \`\`\`bash
  curl -fsSL https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/tools/download-imagineos.sh | bash
  \`\`\`
- **Windows 10/11 (PowerShell)**:
  \`\`\`powershell
  irm https://raw.githubusercontent.com/rinkydinkyproject/ImagineOS/main/tools/download-imagineos.ps1 | iex
  \`\`\`
- **Cross-Platform GUI / CLI Tool**: Download \`imagineos-downloader.py\` from this release and run \`python3 imagineos-downloader.py\`.

## Manual Download, Reassemble & Verify (GPG + SHA-256)
Because GitHub Releases caps individual files at 2 GiB, each ISO is split into ~1.9 GB \`.part.XX\` files. Download all \`.part.*\` files for your chosen edition plus \`SHA256SUMS.txt\`, \`SHA256SUMS.txt.asc\`, \`IMAGINEOS-RELEASE-KEY.asc\`, and \`assemble-and-verify.sh\` into the same folder.

**Release Signing Key Fingerprint**: \`${GPG_FPR}\`

### Linux / macOS (Automatic)
\`\`\`bash
chmod +x assemble-and-verify.sh && ./assemble-and-verify.sh
\`\`\`

### Linux / macOS (Manual)
\`\`\`bash
gpg --import IMAGINEOS-RELEASE-KEY.asc
gpg --verify SHA256SUMS.txt.asc SHA256SUMS.txt
${ASSEMBLE_CMDS_LINUX}sha256sum -c --ignore-missing SHA256SUMS.txt
\`\`\`

### Windows (Command Prompt)
\`\`\`cmd
${ASSEMBLE_CMDS_WIN}
\`\`\`
NOTES_EOF

# Build asset list for upload
ASSETS=(
    "${STAGE_DIR}/SHA256SUMS.txt"
    "${STAGE_DIR}/SHA256SUMS.txt.asc"
    "${STAGE_DIR}/IMAGINEOS-RELEASE-KEY.asc"
    "${STAGE_DIR}/assemble-and-verify.sh"
)
if [[ -f "${PROJECT_DIR}/tools/imagineos-downloader.py" ]]; then
    ASSETS+=("${PROJECT_DIR}/tools/imagineos-downloader.py")
fi
for p in "${STAGE_DIR}"/*.iso.part.*; do
    ASSETS+=("$p")
done

# Include WebSeed .torrent files in GitHub Release assets (~25 KB each)
for tf in "${TORRENT_FILES[@]}"; do
    [[ -f "$tf" ]] && ASSETS+=("$tf")
done

if [[ "$DRY_RUN" -eq 1 ]]; then
    echo ""
    echo "[DRY-RUN] Would create GitHub Release ${RELEASE_TAG} on ${GITHUB_REPO} with ${#ASSETS[@]} assets:"
    ls -lh "${ASSETS[@]}"
    echo ""
    echo "[DRY-RUN] Release notes preview (first 30 lines):"
    head -n 30 "$NOTES_FILE"
    exit 0
fi

echo "[*] Publishing GitHub Release ${RELEASE_TAG} to ${GITHUB_REPO} (${#ASSETS[@]} assets)..."
if ! gh release view "$RELEASE_TAG" --repo "$GITHUB_REPO" >/dev/null 2>&1; then
    gh release create "$RELEASE_TAG" \
        --repo "$GITHUB_REPO" \
        --title "ImagineOS ${RELEASE_VER}" \
        --notes-file "$NOTES_FILE"
else
    gh release edit "$RELEASE_TAG" \
        --repo "$GITHUB_REPO" \
        --title "ImagineOS ${RELEASE_VER}" \
        --notes-file "$NOTES_FILE"
fi

idx=0
for asset in "${ASSETS[@]}"; do
    idx=$((idx + 1))
    ab="$(basename "$asset")"
    echo "[*] Uploading GitHub asset (${idx}/${#ASSETS[@]}): ${ab}..."
    ok=0
    for attempt in 1 2 3 4; do
        if gh release upload "$RELEASE_TAG" "$asset" --repo "$GITHUB_REPO" --clobber; then
            ok=1
            break
        fi
        echo "[!] Attempt ${attempt}/4 failed for ${ab} — retrying in 10s..." >&2
        sleep 10
    done
    if [[ "$ok" -ne 1 ]]; then
        echo "[!] Failed to upload ${ab} after 4 attempts." >&2
        exit 1
    fi
done

# Update website/latest.json so Netlify & GitHub Pages Download buttons auto-update live!
if [[ -d "${PROJECT_DIR}/website" ]]; then
    cat <<JSON_EOF > "${PROJECT_DIR}/website/latest.json"
{
  "version": "${RELEASE_VER}",
  "tag": "${RELEASE_TAG}",
  "published_at": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "gpg_fingerprint": "${GPG_FPR}",
  "github_release_url": "https://github.com/${GITHUB_REPO}/releases/tag/${RELEASE_TAG}",
  "sourceforge_project_url": "$([ "$SF_UPLOADED" -eq 1 ] && echo "$SF_PROJECT_URL" || echo "")",
  "archive_item_url": "$([ "$ARCHIVE_UPLOADED" -eq 1 ] && echo "$ARCHIVE_PAGE_URL" || echo "")",
  "editions": { ${ARCHIVE_JSON_ENTRIES%,} }
}
JSON_EOF
    # Also update website/changelog.json automatically so latest release highlights stay current!
    if [[ -f "${PROJECT_DIR}/website/changelog.json" ]]; then
        python3 - "${PROJECT_DIR}/website/changelog.json" "${RELEASE_VER}" "${RELEASE_TAG}" "${GITHUB_REPO}" "$([ "$ARCHIVE_UPLOADED" -eq 1 ] && echo "$ARCHIVE_PAGE_URL" || echo "")" "${GIT_LOG:-}" <<'PYCL' || true
import datetime, json, re, sys
from pathlib import Path

p = Path(sys.argv[1])
ver, tag, repo, arch_url, git_log = sys.argv[2:7]
data = json.loads(p.read_text())
rels = data.get("releases", [])

# Demote any previous "latest" badge to "archive"
for r in rels:
    if r.get("badge") == "latest":
        r["badge"] = "archive"
        if "Latest Published" in r.get("status", ""):
            r["status"] = "Published Release"

# If top entry is an "upcoming" stub matching this release series, promote it; otherwise prepend a new entry
existing = next((r for r in rels if r.get("version") == ver), None)
upcoming = rels[0] if rels and rels[0].get("badge") == "upcoming" else None
target = existing or upcoming

if target:
    target["version"] = ver
    target["date"] = datetime.date.today().isoformat()
    target["status"] = "Latest Published Release"
    target["badge"] = "latest"
    target["release_url"] = f"https://github.com/{repo}/releases/tag/{tag}"
    if arch_url:
        target["archive_url"] = arch_url
else:
    highlights = []
    for ln in git_log.splitlines():
        clean = re.sub(r"^-\s*", "", ln).strip()
        if not clean:
            continue
        low = clean.lower()
        t = "fixed" if any(k in low for k in ("fix", "bug", "repair")) else ("visual" if any(k in low for k in ("theme", "logo", "wallpaper", "purple", "css")) else ("new" if low.startswith("add") else "improved"))
        highlights.append({"tag": t, "text": clean})
    if not highlights:
        highlights = [{"tag": "improved", "text": f"Updated openSUSE Slowroll packages, kernel, and ImagineOS system components for {ver}."}]
    rels.insert(0, {
        "version": ver,
        "date": datetime.date.today().isoformat(),
        "status": "Latest Published Release",
        "badge": "latest",
        "release_url": f"https://github.com/{repo}/releases/tag/{tag}",
        "archive_url": arch_url,
        "summary": f"Verified ImagineOS {ver} DVD-USB and Live + Calamares release.",
        "highlights": highlights[:8],
        "details": [h["text"] for h in highlights],
    })

data["updated_at"] = datetime.date.today().isoformat()
data["releases"] = rels
p.write_text(json.dumps(data, indent=2) + "\n")
PYCL
    fi
    if [[ -f "${PROJECT_DIR}/website/sync-chameleon-release.py" ]]; then
        python3 "${PROJECT_DIR}/website/sync-chameleon-release.py" || true
    fi
    if git -C "$PROJECT_DIR" status --porcelain website/latest.json website/changelog.json website/chameleon-latest.json | grep -q .; then
        git -C "$PROJECT_DIR" add website/latest.json website/changelog.json website/chameleon-latest.json
        git -C "$PROJECT_DIR" commit -m "Update website release metadata for ImagineOS ${RELEASE_VER}" || true
        git -C "$PROJECT_DIR" pull --rebase origin main || true
        git -C "$PROJECT_DIR" push origin main || true
    fi
fi

# Record state ONLY after GitHub Release upload succeeds
printf '%s\n' "$NEW_FINGERPRINT" > "${STATE_DIR}/last_published.fingerprint"
git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null > "${STATE_DIR}/last_scheduled_head" || true
date +%s > "${STATE_DIR}/last_published_epoch"

echo "[+] Successfully published release ${RELEASE_TAG} -> https://github.com/${GITHUB_REPO}/releases/tag/${RELEASE_TAG}"
