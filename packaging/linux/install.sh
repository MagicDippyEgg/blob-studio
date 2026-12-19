#!/bin/sh
# Blob Studio installer (runs from inside the self-extracting .run file).
# Installs for just you (no password) or for everyone (asks for your password),
# adds Blob Studio to the app menu, and leaves an uninstaller.
# Options (used by Blob Studio's built-in updater):
#   --user / --system   install for just you / everyone without asking
#   --quiet             no windows or messages
set -e
SCOPE=; QUIET=
for arg in "$@"; do
  case $arg in
    --user) SCOPE=user ;;
    --system) SCOPE=system ;;
    --quiet) QUIET=1 ;;
  esac
done
SRC="$(cd "$(dirname "$0")" && pwd)"
VERSION="$(cat "$SRC/VERSION")"
TITLE="Blob Studio $VERSION setup"

# --- talk to the user: a window if possible, else the terminal ---
if [ -t 0 ]; then UI=tty
elif command -v kdialog >/dev/null 2>&1; then UI=kdialog
elif command -v zenity >/dev/null 2>&1; then UI=zenity
else UI=none; fi
[ -n "$QUIET" ] && UI=none

ask_scope() {  # prints "user" or "system" (or nothing = cancel)
  case $UI in
    kdialog) kdialog --title "$TITLE" --radiolist "Install Blob Studio for:" \
               user "Just me (no password needed)" on system "Everyone on this computer" off ;;
    zenity) zenity --list --radiolist --title "$TITLE" --text "Install Blob Studio for:" \
              --column "" --column "" --column "Who" --hide-column 2 --print-column 2 \
              TRUE user "Just me (no password needed)" FALSE system "Everyone on this computer" ;;
    tty) printf '\n%s\n\n  1) Just me (no password needed)\n  2) Everyone on this computer (needs sudo)\n\nChoose [1]: ' "$TITLE" >&2
         read -r a; [ "$a" = 2 ] && echo system || echo user ;;
    *) echo user ;;
  esac
}
say() {
  case $UI in
    kdialog) kdialog --title "$TITLE" --msgbox "$1" ;;
    zenity) zenity --info --title "$TITLE" --text "$1" ;;
    tty) printf '\n%s\n' "$1" ;;
    *) [ -z "$QUIET" ] && command -v notify-send >/dev/null 2>&1 && notify-send "$TITLE" "$1" || true ;;
  esac
}
fail() {
  case $UI in
    kdialog) kdialog --title "$TITLE" --error "$1" ;;
    zenity) zenity --error --title "$TITLE" --text "$1" ;;
    *) printf '\nError: %s\n' "$1" >&2 ;;
  esac
  exit 1
}

if [ -z "$SCOPE" ]; then SCOPE="$(ask_scope)" || exit 0
elif [ "$SCOPE" = system ] && [ "$(id -u)" = 0 ] && [ ! -t 0 ]; then
  UI=none  # pkexec/sudo lose the desktop session, so no windows
fi
[ -n "$SCOPE" ] || exit 0

if [ "$SCOPE" = system ]; then
  PREFIX=/opt/blob-studio; BIN=/usr/local/bin; SHARE=/usr/share
  if [ "$(id -u)" != 0 ]; then
    if [ "$UI" = tty ] && command -v sudo >/dev/null 2>&1; then exec sudo sh "$0" --system
    elif command -v pkexec >/dev/null 2>&1; then exec pkexec sh "$0" --system ${QUIET:+--quiet}
    else fail "Installing for everyone needs sudo or pkexec. Run this file again and choose \"Just me\"."; fi
  fi
else
  PREFIX="$HOME/.local/share/blob-studio"; BIN="$HOME/.local/bin"
  SHARE="${XDG_DATA_HOME:-$HOME/.local/share}"
fi

rm -rf "$PREFIX"
mkdir -p "$PREFIX" "$BIN" "$SHARE/applications" "$SHARE/icons/hicolor/256x256/apps" \
         "$SHARE/icons/hicolor/scalable/apps" || fail "Couldn't create $PREFIX"
cp -a "$SRC/blob-studio/." "$PREFIX/"
cp "$SRC/blob-studio.png" "$SHARE/icons/hicolor/256x256/apps/blob-studio.png"
cp "$SRC/blob-studio.svg" "$SHARE/icons/hicolor/scalable/apps/blob-studio.svg"
ln -sf "$PREFIX/blob-studio" "$BIN/blob-studio"
sed "s|^Exec=.*|Exec=\"$PREFIX/blob-studio\" %f|" "$SRC/blob-studio.desktop" \
  > "$SHARE/applications/blob-studio.desktop"

cat > "$PREFIX/uninstall.sh" <<UNINSTALL
#!/bin/sh
# Removes Blob Studio (your saved settings in ~/.config/BlobStudio are kept).
rm -f "$BIN/blob-studio" "$SHARE/applications/blob-studio.desktop" \\
      "$SHARE/icons/hicolor/256x256/apps/blob-studio.png" \\
      "$SHARE/icons/hicolor/scalable/apps/blob-studio.svg"
rm -rf "$PREFIX"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$SHARE/applications" || true
echo "Blob Studio was removed."
UNINSTALL
chmod +x "$PREFIX/uninstall.sh"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database -q "$SHARE/applications" || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -q -t "$SHARE/icons/hicolor" 2>/dev/null || true

say "Blob Studio $VERSION is installed.

Open it from your app menu, or run: blob-studio
To uninstall, run: $PREFIX/uninstall.sh"
