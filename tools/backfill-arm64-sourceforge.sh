#!/usr/bin/env bash
# ==============================================================================
# Mirror All Live ARM64 Images to SourceForge FRS (/releases-arm64/<tag>/)
# & Activate SourceForge Primary Links in website/arm64-latest.json
# ==============================================================================
set -euo pipefail

export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=/run/user/$(id -u)/bus}"
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ARM_JSON="${PROJECT_DIR}/website/arm64-latest.json"

if [[ -f "$HOME/.config/imagineos/sourceforge.env" ]]; then
    # shellcheck disable=SC1091
    source "$HOME/.config/imagineos/sourceforge.env"
fi
SF_USER="${SF_USER:-paradexes}"
SF_PROJECT="${SF_PROJECT:-imagineos}"
SF_SSH_KEY="${SF_SSH_KEY:-$HOME/.ssh/id_ed25519_sourceforge}"
SF_DEST_BASE="${SF_USER}@frs.sourceforge.net:/home/frs/project/${SF_PROJECT}/releases-arm64"

eval "$(python3 - "$ARM_JSON" <<'PY'
import json, shlex, sys
d = json.load(open(sys.argv[1]))
print(f"RELEASE_VER={shlex.quote(d['version'])}")
print(f"RELEASE_TAG={shlex.quote(d['tag'])}")
PY
)"

SF_PROJECT_URL="https://sourceforge.net/projects/${SF_PROJECT}/files/releases-arm64/${RELEASE_TAG}/"

WORK="$(mktemp -d /tmp/imagineos-sf-arm64.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT

FILES=(
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${RELEASE_VER}-UEFI-Live-aarch64.iso"
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${RELEASE_VER}-Chromebook-RK3399-gru.img.xz"
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${RELEASE_VER}-Chromebook-MediaTek-kukui-oak-asurada.img.xz"
    "${PROJECT_DIR}/out-arm64/rolling/ImagineOS-ARM64-${RELEASE_VER}-Chromebook-Snapdragon7c-trogdor.img.xz"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${RELEASE_VER}-UEFI-Live-aarch64.iso"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${RELEASE_VER}-Chromebook-RK3399-gru.img.xz"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${RELEASE_VER}-Chromebook-MediaTek-kukui-oak-asurada.img.xz"
    "${PROJECT_DIR}/out-arm64/immutable/ImagineOS-Immutable-ARM64-${RELEASE_VER}-Chromebook-Snapdragon7c-trogdor.img.xz"
)

for f in "${FILES[@]}"; do
    [[ -f "$f" ]] || { echo "[!] Missing ARM64 image: $f" >&2; exit 1; }
    ln -sf "$f" "${WORK}/$(basename "$f")"
done

gh release download "$RELEASE_TAG" --repo rinkydinkyproject/ImagineOS \
    -p "SHA256SUMS-*.txt*" -p "IMAGINEOS-RELEASE-KEY.asc" -p "*.torrent" \
    -D "$WORK" >/dev/null 2>&1 || true

SF_OPTS="-i ${SF_SSH_KEY} -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=20 -o StrictHostKeyChecking=accept-new"
SF_SSH_CMD="ssh ${SF_OPTS}"

sftp $SF_OPTS "${SF_USER}@frs.sourceforge.net" >/dev/null 2>&1 <<SFTP_MK || true
-mkdir /home/frs/project/${SF_PROJECT}/releases-arm64
-mkdir /home/frs/project/${SF_PROJECT}/releases-arm64/${RELEASE_TAG}
SFTP_MK

echo "[*] Uploading all 8 ARM64 images + checksums + torrents to ${SF_DEST_BASE}/${RELEASE_TAG}/..."
rsync -aLvP --partial -e "$SF_SSH_CMD" "${WORK}/" "${SF_DEST_BASE}/${RELEASE_TAG}/"

echo "[*] Verifying live SourceForge ARM64 download URLs..."
for f in "${FILES[@]}"; do
    bn="$(basename "$f")"
    url="https://sourceforge.net/projects/${SF_PROJECT}/files/releases-arm64/${RELEASE_TAG}/${bn}/download"
    code="$(curl -sI -o /dev/null -w '%{http_code}' "$url" || echo 000)"
    echo "    ${bn} -> HTTP ${code}"
    if [[ "$code" != "200" && "$code" != "301" && "$code" != "302" ]]; then
        echo "[!] SourceForge ARM64 URL failed (${url} -> HTTP ${code})" >&2
        exit 1
    fi
done

python3 - "$ARM_JSON" "$SF_PROJECT" "$RELEASE_TAG" "$SF_PROJECT_URL" <<'PY'
import json, sys
from pathlib import Path
p = Path(sys.argv[1])
sf_proj, tag, proj_url = sys.argv[2:5]
d = json.loads(p.read_text(encoding="utf-8"))
d["sourceforge_project_url"] = proj_url
for ed_name, targets in d.get("editions", {}).items():
    for k, it in targets.items():
        fn = it.get("filename", "")
        if fn:
            it["sourceforge_url"] = f"https://sourceforge.net/projects/{sf_proj}/files/releases-arm64/{tag}/{fn}/download"
p.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")
print("Updated website/arm64-latest.json with all 8 verified SourceForge primary URLs!")
PY

cd "$PROJECT_DIR"
git fetch origin
git pull --rebase --autostash origin main
git add website/arm64-latest.json
if ! git diff --cached --quiet; then
    git commit -m "Enable verified SourceForge primary links for ImagineOS ARM64 ${RELEASE_VER}"
    git push origin main
fi
echo "[+] All 8 ARM64 SourceForge primary links are now LIVE on https://imagineos.net/!"
