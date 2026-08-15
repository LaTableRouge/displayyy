#!/usr/bin/env bash
# Apply a Displayyy GitHub release onto an existing install (keeps local data).
#
# Usage (on the Pi, from the install root, usually ~/displayyy):
#   ./scripts/update-from-release.sh              # latest release
#   ./scripts/update-from-release.sh 0.2.0        # specific tag (or v0.2.0)
#   DISPLAYYY_REPO=owner/name ./scripts/update-from-release.sh
#
# Preserved: config.json, content.json, history.json, image_sequence/
# Replaced:  app/, setup/, hat/, systemd/, lang/, samples, VERSION, this script

set -euo pipefail

REPO="${DISPLAYYY_REPO:-LaTableRouge/displayyy}"
TAG="${1:-}"
INSTALL_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "${TMP}"' EXIT

need() {
  command -v "$1" >/dev/null 2>&1 || {
    echo "Missing command: $1" >&2
    exit 1
  }
}

need curl
need tar
need python3

api_url="https://api.github.com/repos/${REPO}/releases"
if [[ -n "${TAG}" ]]; then
  api_url="${api_url}/tags/${TAG}"
else
  api_url="${api_url}/latest"
fi

echo "Fetching release metadata: ${api_url}"
meta="$(curl -fsSL "${api_url}")"

python3 - "${meta}" "${TMP}" <<'PY'
import json, sys, urllib.request
from pathlib import Path

meta = json.loads(sys.argv[1])
out = Path(sys.argv[2])
tag = meta.get("tag_name") or ""
assets = meta.get("assets") or []
url = None
name = None
for a in assets:
    n = a.get("name") or ""
    if n.endswith(".tar.gz"):
        url = a.get("browser_download_url")
        name = n
        break
if not url:
    raise SystemExit("No .tar.gz asset found on this release.")
(out / "tag.txt").write_text(tag + "\n", encoding="utf-8")
(out / "url.txt").write_text(url + "\n", encoding="utf-8")
(out / "name.txt").write_text(name + "\n", encoding="utf-8")
print(f"Release {tag}: {name}")
PY

TAG_RESOLVED="$(tr -d '\n' <"${TMP}/tag.txt")"
ASSET_URL="$(tr -d '\n' <"${TMP}/url.txt")"
ASSET_NAME="$(tr -d '\n' <"${TMP}/name.txt")"
ARCHIVE="${TMP}/${ASSET_NAME}"

echo "Downloading ${ASSET_URL}"
curl -fsSL -o "${ARCHIVE}" -L "${ASSET_URL}"

echo "Extracting…"
tar -xzf "${ARCHIVE}" -C "${TMP}"
# Archive root is displayyy-<tag>/ (e.g. displayyy-v0.2.0 or displayyy-0.2.0)
SRC="$(find "${TMP}" -maxdepth 1 -type d -name 'displayyy-*' ! -name 'displayyy-*.tar.gz' | head -n 1)"
if [[ -z "${SRC}" || "${SRC}" == "${TMP}" ]]; then
  echo "Could not find extracted package directory." >&2
  exit 1
fi

cd "${INSTALL_ROOT}"
echo "Install root: ${INSTALL_ROOT}"
echo "Updating from ${TAG_RESOLVED}…"

# Backup runtime trees (lightweight)
BACKUP="${TMP}/backup"
mkdir -p "${BACKUP}"
for dir in app setup hat systemd scripts lang; do
  if [[ -d "${dir}" ]]; then
    cp -a "${dir}" "${BACKUP}/"
  fi
done

sync_tree() {
  local name="$1"
  mkdir -p "${INSTALL_ROOT}/${name}"
  # Prefer rsync if available; else replace directory carefully.
  if command -v rsync >/dev/null 2>&1; then
    rsync -a --delete \
      --exclude 'README.md' \
      --exclude '__pycache__/' \
      "${SRC}/${name}/" "${INSTALL_ROOT}/${name}/"
  else
    rm -rf "${INSTALL_ROOT}/${name}.new"
    cp -a "${SRC}/${name}" "${INSTALL_ROOT}/${name}.new"
    rm -rf "${INSTALL_ROOT}/${name}"
    mv "${INSTALL_ROOT}/${name}.new" "${INSTALL_ROOT}/${name}"
  fi
}

for dir in app setup hat systemd scripts lang; do
  if [[ -d "${SRC}/${dir}" ]]; then
    sync_tree "${dir}"
  fi
done

[[ -f "${SRC}/config.sample.json" ]] && cp -f "${SRC}/config.sample.json" "${INSTALL_ROOT}/"
[[ -f "${SRC}/content.sample.json" ]] && cp -f "${SRC}/content.sample.json" "${INSTALL_ROOT}/"
[[ -f "${SRC}/VERSION" ]] && cp -f "${SRC}/VERSION" "${INSTALL_ROOT}/"
chmod +x "${INSTALL_ROOT}/scripts/update-from-release.sh" 2>/dev/null || true

# Refresh systemd unit files if installed system-wide (optional)
if [[ -f /etc/systemd/system/displayyy.service ]] && [[ -f "${INSTALL_ROOT}/systemd/displayyy.service" ]]; then
  echo "Refreshing systemd unit files (needs sudo)…"
  sudo cp "${INSTALL_ROOT}/systemd/"displayyy*.service \
    "${INSTALL_ROOT}/systemd/"displayyy*.timer \
    /etc/systemd/system/ 2>/dev/null || true
  sudo systemctl daemon-reload || true
fi

echo "Done. Now at ${TAG_RESOLVED}."
echo "Local data kept: config.json, content.json, history.json, image_sequence/"
if [[ -f VERSION ]]; then
  echo "VERSION=$(tr -d '\n' <VERSION)"
fi
