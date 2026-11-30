#!/usr/bin/env bash
# Build dist/openfoam-gui_<version>_amd64.deb from the PyInstaller one-dir bundle.
# Usage: packaging/linux/build_deb.sh 1.1.0 [dist/openfoam-gui]
set -euo pipefail

VERSION="${1:?usage: build_deb.sh <version> [bundle-dir]}"
BUNDLE="${2:-dist/openfoam-gui}"
ARCH=amd64
PKG="openfoam-gui"
ROOT="$(mktemp -d)"
STAGE="$ROOT/${PKG}_${VERSION}_${ARCH}"
trap 'rm -rf "$ROOT"' EXIT

[ -x "$BUNDLE/openfoam-gui" ] || { echo "bundle not found: $BUNDLE"; exit 2; }

mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/usr/lib/$PKG" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/48x48/apps" \
         "$STAGE/usr/share/icons/hicolor/256x256/apps"

# Payload
cp -a "$BUNDLE/." "$STAGE/usr/lib/$PKG/"
chmod 755 "$STAGE/usr/lib/$PKG/openfoam-gui"
ln -s "/usr/lib/$PKG/openfoam-gui" "$STAGE/usr/bin/$PKG"

# Desktop integration
cp packaging/openfoam-gui.desktop "$STAGE/usr/share/applications/$PKG.desktop"
cp packaging/assets/openfoam-gui-48.png  "$STAGE/usr/share/icons/hicolor/48x48/apps/$PKG.png"
cp packaging/assets/openfoam-gui-256.png "$STAGE/usr/share/icons/hicolor/256x256/apps/$PKG.png"

# First-install provisioning: apt postinst that installs the official
# openfoam14 package (openfoam.org) unless already present or opted out.
cp packaging/linux/postinst "$STAGE/DEBIAN/postinst"
chmod 0755 "$STAGE/DEBIAN/postinst"

# Metadata. Deps = Qt runtime system libraries (the bundle ships Qt itself).
cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: $PKG
Version: $VERSION
Section: science
Priority: optional
Architecture: $ARCH
Depends: libgl1, libegl1, libxkbcommon0, libdbus-1-3, libfontconfig1, libglib2.0-0, libxcb-cursor0, libxcb-icccm4, libxcb-keysyms1
Maintainer: OpenFOAM GUI contributors <https://github.com/x7z9/OpenFOAM-GUI>
Homepage: https://github.com/x7z9/OpenFOAM-GUI
Description: Desktop GUI for the OpenFOAM Foundation v14 CFD suite
 OpenFOAM GUI creates, validates, runs, monitors and post-processes
 OpenFOAM Foundation v14 cases: case wizard (cavity/duct), BC editor,
 checkMesh quality verdicts, pre-flight validation, live residual plots.
 .
 On install, this package automatically installs the official OpenFOAM
 Foundation v14 package (openfoam14, from https://dl.openfoam.org/ubuntu)
 via its postinst unless one is already present at /opt/openfoam14, or
 opted out via /etc/default/openfoam-gui (AUTO_INSTALL_OPENFOAM=0).
 OpenFOAM is NOT redistributed inside this package. If the machine is
 offline at install time, the app retries automatically on first start.
CONTROL

mkdir -p dist
dpkg-deb --build --root-owner-group "$STAGE" "dist/${PKG}_${VERSION}_${ARCH}.deb"
echo "built dist/${PKG}_${VERSION}_${ARCH}.deb"
