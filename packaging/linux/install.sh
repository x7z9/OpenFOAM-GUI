#!/usr/bin/env bash
# User-level install of the portable Linux tarball (no root required).
# Usage: ./install.sh [tarball-or-extracted-dir]
set -euo pipefail

SRC="${1:-.}"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/openfoam-gui"
APPS_DIR="$HOME/.local/share/applications"
ICONS_DIR="$HOME/.local/share/icons/hicolor"

mkdir -p "$BIN_DIR" "$APP_DIR" "$APPS_DIR" "$ICONS_DIR/48x48/apps" "$ICONS_DIR/128x128/apps" "$ICONS_DIR/256x256/apps" "$ICONS_DIR/512x512/apps"

if [ -d "$SRC" ]; then
  cp -a "$SRC"/. "$APP_DIR/"
else
  tar -xzf "$SRC" -C "$APP_DIR" --strip-components=1
fi
chmod 755 "$APP_DIR/openfoam-gui"
ln -sf "$APP_DIR/openfoam-gui" "$BIN_DIR/openfoam-gui"

cat > "$APPS_DIR/openfoam-gui.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=OpenFOAM GUI
GenericName=CFD Case Manager (OpenFOAM Foundation v14)
Comment=Create, validate, run, monitor and post-process OpenFOAM Foundation v14 cases
Exec=$APP_DIR/openfoam-gui
Icon=openfoam-gui
Terminal=false
Categories=Science;Engineering;Simulation;
DESKTOP

cp -f "$APP_DIR/openfoam-gui-48.png"  "$ICONS_DIR/48x48/apps/openfoam-gui.png" 2>/dev/null || true
cp -f "$APP_DIR/openfoam-gui-256.png" "$ICONS_DIR/256x256/apps/openfoam-gui.png" 2>/dev/null || true
echo "Installed to $APP_DIR; launcher at $BIN_DIR/openfoam-gui"
echo "OpenFOAM Foundation v14: the app installs and verifies the official openfoam14 package automatically on first start; administrator approval and internet access may be required."
