#!/usr/bin/env bash
# ==============================================================================
# ImagineOS SourceForge Mirror Backfill & Website Link Activator
#
# Uploads the latest published ImagineOS release ISOs (from website/latest.json)
# to SourceForge FRS in a single batched rsync session, verifies live HTTP URLs,
# updates website/latest.json with all 4 SourceForge links, pushes to GitHub
# Pages (imagineos.net), and disables the automatic retry timer once complete.
#
# Usage:
#   ./tools/backfill-sourceforge.sh               # Check FRS, upload, verify & wire site
#   ./tools/backfill-sourceforge.sh --wire-only   # Verify already-uploaded Web UI files & wire site
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LATEST_JSON="${PROJECT_DIR}/website/latest.json"
WIRE_ONLY=0
for arg in "$@"; do [[ "$arg" == "--wire-only" ]] && WIRE_ONLY=1; done

if [[ -f "$HOME/.config/imagineos/sourceforge.env" ]]; then
    # shellcheck disable=SC1091
    source "$HOME/.config/imagineos/sourceforge.env"
fi
SF_USER="${SF_USER:-paradexes}"
SF_PROJECT="${SF_PROJECT:-imagineos}"
SF_SSH_KEY="${SF_SSH_KEY:-$HOME/.ssh/id_ed25519_sourceforge}"
SF_PRUNE_OLD="${SF_PRUNE_OLD:-1}"
SOURCEFORGE_DEST="${SF_USER}@frs.sourceforge.net:/home/frs/project/${SF_PROJECT}/releases"

# Read current release tag & edition filenames from website/latest.json
eval "$(python3 - "$LATEST_JSON" <<'PY'
import json, shlex, sys
d = json.load(open(sys.argv[1]))
print(f"RELEASE_VER={shlex.quote(d['version'])}")
print(f"RELEASE_TAG={shlex.quote(d['tag'])}")
eds = d.get("editions", {})
already = all(bool(v.get("sourceforge_url")) for v in eds.values()) and bool(eds)
print(f"ALREADY_WIRED={1 if already else 0}")
for k, v in eds.items():
    print(f"ED_{k.upper()}={shlex.quote(v['filename'])}")
PY
)"

if [[ "$ALREADY_WIRED" -eq 1 ]]; then
    echo "[=] website/latest.json already has live SourceForge URLs for ${RELEASE_TAG}. Nothing to do."
    systemctl --user disable --now imagineos-sf-backfill.timer >/dev/null 2>&1 || true
    exit 0
fi

SF_PROJECT_URL="https://sourceforge.net/projects/${SF_PROJECT}/files/releases/${RELEASE_TAG}/"

if [[ "$WIRE_ONLY" -eq 0 ]]; then
    echo "[*] Probing SourceForge FRS (frs.sourceforge.net:22)..."
    if ! timeout 8 bash -c 'exec 3<>/dev/tcp/frs.sourceforge.net/22; head -n 1 <&3' 2>/dev/null | grep -q '^SSH-'; then
        echo "[!] SourceForge FRS (frs.sourceforge.net:22) is still offline/in maintenance. Will retry later."
        exit 0
    fi

    echo "[+] SourceForge FRS is ONLINE! Staging ${RELEASE_TAG} ISOs for single-session rsync..."
    WORK="$(mktemp -d /tmp/imagineos-sf-backfill.XXXXXX)"
    trap 'rm -rf "$WORK"' EXIT

    declare -a SEARCH_DIRS=(
        "${PROJECT_DIR}/out-dvd-remaster"
        "${PROJECT_DIR}/out-kiwi-live"
        "${PROJECT_DIR}/out-dvd-immutable"
        "${PROJECT_DIR}/out-kiwi-immutable"
    )
    for fname in "${ED_DVD_USB:-}" "${ED_LIVE:-}" "${ED_IMMUTABLE_DVD_USB:-}" "${ED_IMMUTABLE_LIVE:-}"; do
        [[ -z "$fname" ]] && continue
        found=""
        for d in "${SEARCH_DIRS[@]}"; do
            if [[ -f "${d}/${fname}" ]]; then
                found="${d}/${fname}"
                break
            fi
        done
        if [[ -z "$found" ]]; then
            echo "[!] Missing local ISO: ${fname}. Cannot backfill." >&2
            exit 1
        fi
        ln -sf "$found" "${WORK}/${fname}"
    done

    # Pull SHA256SUMS.txt + .asc + release key from GitHub Release if available
    gh release download "$RELEASE_TAG" --repo rinkydinkyproject/ImagineOS \
        -p "SHA256SUMS.txt" -p "SHA256SUMS.txt.asc" -p "IMAGINEOS-RELEASE-KEY.asc" \
        -D "$WORK" >/dev/null 2>&1 || true

    SF_OPTS="-i ${SF_SSH_KEY} -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=accept-new"
    SF_SSH_CMD="ssh ${SF_OPTS}"

    sftp $SF_OPTS "${SF_USER}@frs.sourceforge.net" >/dev/null 2>&1 <<SFTP_MK || true
-mkdir /home/frs/project/${SF_PROJECT}/releases
-mkdir /home/frs/project/${SF_PROJECT}/releases/${RELEASE_TAG}
SFTP_MK

    echo "[*] Uploading all ${RELEASE_TAG} ISOs & checksums to ${SOURCEFORGE_DEST}/${RELEASE_TAG}/..."
    rsync -aLvP --partial -e "$SF_SSH_CMD" "${WORK}/" "${SOURCEFORGE_DEST}/${RELEASE_TAG}/"

    if [[ "$SF_PRUNE_OLD" -eq 1 ]]; then
        echo "[*] Pruning older release directories on SourceForge (keeping ${RELEASE_TAG})..."
        SF_EMPTY="$(mktemp -d)"
        for old_dir in $(sftp $SF_OPTS "${SF_USER}@frs.sourceforge.net" <<< "ls -1 /home/frs/project/${SF_PROJECT}/releases" 2>/dev/null | awk -F/ '/\/releases\/v/{print $NF}' | sort -u); do
            [[ -z "$old_dir" || "$old_dir" == "$RELEASE_TAG" ]] && continue
            rsync -r --delete -e "$SF_SSH_CMD" "${SF_EMPTY}/" "${SOURCEFORGE_DEST}/${old_dir}/" >/dev/null 2>&1 || true
            sftp $SF_OPTS "${SF_USER}@frs.sourceforge.net" <<< "rmdir /home/frs/project/${SF_PROJECT}/releases/${old_dir}" >/dev/null 2>&1 || true
        done
        rm -rf "$SF_EMPTY"
    fi
fi

# Verify all 4 SourceForge URLs return HTTP 200/302 before activating on website!
echo "[*] Verifying live SourceForge download URLs for ${RELEASE_TAG}..."
for fname in "${ED_DVD_USB:-}" "${ED_LIVE:-}" "${ED_IMMUTABLE_DVD_USB:-}" "${ED_IMMUTABLE_LIVE:-}"; do
    [[ -z "$fname" ]] && continue
    url="https://sourceforge.net/projects/${SF_PROJECT}/files/releases/${RELEASE_TAG}/${fname}/download"
    code="$(curl -sI -o /dev/null -w '%{http_code}' "$url" || echo 000)"
    echo "    ${fname} -> HTTP ${code}"
    if [[ "$code" != "200" && "$code" != "301" && "$code" != "302" ]]; then
        echo "[!] SourceForge URL not live yet (${url} -> HTTP ${code}). Aborting website update." >&2
        exit 1
    fi
done

# Wire SourceForge URLs into website/latest.json and push to GitHub Pages
python3 - "$LATEST_JSON" "$SF_PROJECT" "$RELEASE_TAG" "$SF_PROJECT_URL" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
sf_proj, tag, proj_url = sys.argv[2:5]
d = json.loads(p.read_text(encoding="utf-8"))
d["sourceforge_project_url"] = proj_url
for k, ed in d.get("editions", {}).items():
    fn = ed["filename"]
    ed["sourceforge_url"] = f"https://sourceforge.net/projects/{sf_proj}/files/releases/{tag}/{fn}/download"
p.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
print("Updated website/latest.json with all 4 verified SourceForge URLs!")
PY

cd "$PROJECT_DIR"
git fetch origin
git pull --rebase --autostash origin main
git add website/latest.json
if ! git diff --cached --quiet; then
    git commit -m "Enable verified SourceForge download mirrors for ImagineOS ${RELEASE_VER}"
    git push origin main
fi

echo "[+] SourceForge links are now LIVE on https://imagineos.net/ for ${RELEASE_TAG}!"
systemctl --user disable --now imagineos-sf-backfill.timer >/dev/null 2>&1 || true
