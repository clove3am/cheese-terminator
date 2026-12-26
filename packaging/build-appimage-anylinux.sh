#!/bin/sh
# Build a portable AppImage with quick-sharun (pkgforge-dev/Anylinux-AppImages).
# Run on Arch Linux, usually inside ghcr.io/pkgforge-dev/archlinux:latest.
#
#   pacman -Syu --needed base-devel python python-gobject python-cairo \
#       gtk4 libadwaita librsvg gdk-pixbuf2 shared-mime-info \
#       gsettings-desktop-schemas adwaita-icon-theme hicolor-icon-theme \
#       ttf-dejavu fontconfig patchelf wget xorg-server-xvfb
#   quick-sharun (from the anylinux setup action or Anylinux-AppImages)
#   ./packaging/build-appimage-anylinux.sh
set -eux

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$ROOT"

command -v quick-sharun >/dev/null

ARCH=$(uname -m)
VERSION=$(sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' cheese_terminator.py)
test -n "$VERSION"

export ARCH VERSION
export APPDIR="$ROOT/AppDir"
export OUTPATH="$ROOT/dist"
export OUTNAME="Cheese-Terminator-$VERSION-$ARCH.AppImage"
export UPINFO="gh-releases-zsync|clove3am|cheese-terminator|latest|*$ARCH.AppImage.zsync"
export ICON="$ROOT/icons/hicolor/256x256/apps/io.github.clove3am.CheeseTerminator.png"
export DESKTOP="$ROOT/packaging/io.github.clove3am.CheeseTerminator.desktop"

# Python and GTK are not detected from a script entry point, so ask for them.
export DEPLOY_PYTHON=1
export DEPLOY_GTK=1
export GTK_DIR=gtk-4.0
export ALWAYS_SOFTWARE=1
export STARTUPWMCLASS=io.github.clove3am.CheeseTerminator
export GTK_CLASS_FIX=1

rm -rf "$APPDIR" "$OUTPATH" "$ROOT/.appimage-stage"

# quick-sharun names the bundled program after the file it is given, and the
# desktop entry launches "cheese-terminator", so stage a hyphenated copy with
# the data the app loads relative to itself.
stage="$ROOT/.appimage-stage"
mkdir -p "$stage"
cp "$ROOT/cheese_terminator.py" "$stage/cheese-terminator"
cp "$ROOT/mct_data.py" "$stage/"
cp -a "$ROOT/art" "$ROOT/icons" "$stage/"
chmod +x "$stage/cheese-terminator"

quick-sharun \
    "$stage/cheese-terminator" \
    /usr/lib/libadwaita-1.so*

# quick-sharun only copies the entry script itself; put the rest of the
# runtime data next to it in the bundle.
mkdir -p "$APPDIR/bin/art" "$APPDIR/bin/icons"
cp -a "$ROOT/art/." "$APPDIR/bin/art/"
cp -a "$ROOT/icons/." "$APPDIR/bin/icons/"
cp -a "$ROOT/mct_data.py" "$APPDIR/bin/"
rm -rf "$stage"

# Adwaita icons are used by the GNOME dialogs and menus; keep them and the
# GSettings schemas with the bundle.
mkdir -p "$APPDIR/share/icons"
cp -a /usr/share/icons/Adwaita "$APPDIR/share/icons/"
cp -a "$ROOT/icons/hicolor" "$APPDIR/share/icons/"
if [ -d /usr/share/glib-2.0/schemas ]; then
    mkdir -p "$APPDIR/share/glib-2.0/schemas"
    cp -a /usr/share/glib-2.0/schemas/. "$APPDIR/share/glib-2.0/schemas/"
    glib-compile-schemas "$APPDIR/share/glib-2.0/schemas"
fi

quick-sharun --make-appimage

echo "built $OUTPATH/$OUTNAME"
