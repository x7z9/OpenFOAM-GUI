#!/usr/bin/env bash
# Rebuild the pinned static export of x7z9/openfoam-case-generator and copy it
# into openfoam_gui/web/masterclass/. Requires Node.js >= 20 and npm >= 10.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC_REPO="https://github.com/x7z9/openfoam-case-generator"
SRC_COMMIT="8fcf3dfd2cf5cea8e5ee46fa5bb4445f769354b6"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

echo "> cloning $SRC_REPO @ $SRC_COMMIT"
git clone --quiet "$SRC_REPO" "$WORK/src"
git -C "$WORK/src" checkout --quiet "$SRC_COMMIT"

echo "> npm ci + build:static (offline export, basePath '/')"
cd "$WORK/src/openfoam-generator"
npm ci --no-audit --no-fund
cd apps/web
NEXT_PUBLIC_BASE_PATH= NEXT_PUBLIC_SITE_URL=http://127.0.0.1 npm run build:static

echo "> copying export into the package"
rm -rf "$REPO_ROOT/openfoam_gui/web/masterclass"
mkdir -p "$REPO_ROOT/openfoam_gui/web"
cp -a out "$REPO_ROOT/openfoam_gui/web/masterclass"
cp "$WORK/src/LICENSE" "$REPO_ROOT/openfoam_gui/web/masterclass/LICENSE.upstream"
cat > "$REPO_ROOT/openfoam_gui/web/masterclass/BUILD.json" <<JSON
{
  "source_repo": "$SRC_REPO",
  "source_commit": "$SRC_COMMIT",
  "build": "Next.js static export, basePath '/'",
  "license": "MIT (see LICENSE.upstream)"
}
JSON
echo "> done. Review 'git status' and commit the refreshed export."
