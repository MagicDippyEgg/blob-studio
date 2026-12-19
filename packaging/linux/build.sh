#!/bin/sh
# Turn the PyInstaller folder (dist/blob-studio) into Linux downloads in dist/out:
# AppImage, .deb, .rpm and a self-installing .run file.
# Needs: appimagetool, fpm (with rpmbuild), makeself.   Usage: build.sh VERSION
set -eu
VERSION="$1"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
L="$ROOT/packaging/linux"; ICONS="$ROOT/blobstudio/icons"; APP="$ROOT/dist/blob-studio"
OUT="$ROOT/dist/out"; WORK="$ROOT/build/linux"
rm -rf "$WORK"; mkdir -p "$OUT" "$WORK"
chmod -R u+rwX,go+rX "$APP"
cp "$ROOT/LICENSE" "$APP/LICENSE"

# --- AppImage ---
D="$WORK/AppDir"
mkdir -p "$D/usr/lib" "$D/usr/share/applications" "$D/usr/share/icons/hicolor/256x256/apps"
cp -a "$APP" "$D/usr/lib/blob-studio"
install -m755 "$L/AppRun" "$D/AppRun"
cp "$L/blob-studio.desktop" "$D/blob-studio.desktop"
cp "$L/blob-studio.desktop" "$D/usr/share/applications/"
cp "$ICONS/blob-studio.png" "$D/blob-studio.png"
cp "$ICONS/blob-studio.png" "$D/usr/share/icons/hicolor/256x256/apps/"
ln -s blob-studio.png "$D/.DirIcon"
ARCH=x86_64 appimagetool --appimage-extract-and-run --no-appstream "$D" \
  "$OUT/BlobStudio-$VERSION-x86_64.AppImage"

# --- .deb and .rpm (installed to /opt, with menu entry and icon) ---
P="$WORK/pkg"
mkdir -p "$P/opt" "$P/usr/bin" "$P/usr/share/applications" \
         "$P/usr/share/icons/hicolor/256x256/apps" "$P/usr/share/icons/hicolor/scalable/apps"
cp -a "$APP" "$P/opt/blob-studio"
ln -s /opt/blob-studio/blob-studio "$P/usr/bin/blob-studio"
cp "$L/blob-studio.desktop" "$P/usr/share/applications/"
cp "$ICONS/blob-studio.png" "$P/usr/share/icons/hicolor/256x256/apps/"
cp "$ICONS/blob-studio.svg" "$P/usr/share/icons/hicolor/scalable/apps/"
COMMON="-s dir -C $P -n blob-studio -v $VERSION --architecture x86_64
  --description 'Design blob 3D prints and export G-code for Ender 3 V3 SE / V2 Neo, Bambu A1, A1 mini and X2D'
  --url https://github.com/MagicDippyEgg/blob-studio --maintainer MagicDippyEgg
  --license MIT --category graphics"
eval fpm $COMMON -t deb --depends libgl1 --depends libegl1 --depends libxkbcommon0 \
  --depends libfontconfig1 --depends libdbus-1-3 -p "$OUT/blob-studio_${VERSION}_amd64.deb" .
eval fpm $COMMON -t rpm --rpm-rpmbuild-define "'_build_id_links none'" \
  -p "$OUT/blob-studio-$VERSION-1.x86_64.rpm" .

# --- self-installing .run (for any distro, no AppImage needed) ---
R="$WORK/run"
mkdir -p "$R"
cp -a "$APP" "$R/blob-studio"
cp "$L/install.sh" "$L/blob-studio.desktop" "$ICONS/blob-studio.png" "$ICONS/blob-studio.svg" "$R/"
echo "$VERSION" > "$R/VERSION"
chmod +x "$R/install.sh"
makeself --xz --nox11 --tar-quietly "$R" "$OUT/BlobStudio-$VERSION-Linux-Installer.run" \
  "Blob Studio $VERSION installer" ./install.sh

ls -la "$OUT"
