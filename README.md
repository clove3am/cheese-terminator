# Cheese Terminator

The 1992 Windows 3.x game, rebuilt as a native GNOME application: GTK 4 and
libadwaita on the outside, the original game on the inside.

![The window](screenshots/window.png)

All fifty levels and every sprite come out of the original `MCT.EXE`: the play
area is drawn in its sixteen-colour palette, with the recessed corridors, the
red LED step counter and the mice for lives that the 1992 release used.

## Play the AppImage

Download the latest `Cheese-Terminator-*-x86_64.AppImage` from the
[releases page](https://github.com/clove3am/cheese-terminator/releases), make it
executable and run it:

```bash
chmod +x Cheese-Terminator-1.0.0-x86_64.AppImage
./Cheese-Terminator-1.0.0-x86_64.AppImage
```

It carries Python, GTK 4, libadwaita and the game data inside, so there is
nothing to install and nothing is written next to the program. Scores live in
`$XDG_DATA_HOME/cheese-terminator/scores.json` (usually
`~/.local/share/cheese-terminator/scores.json`).

## Run from source

```bash
python3 cheese_terminator.py
```

Requires Python 3 with PyGObject, GTK 4 and libadwaita:

| distro | packages |
| --- | --- |
| Fedora | `python3-gobject gtk4 libadwaita` |
| Debian/Ubuntu | `python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-cairo` |
| Arch | `python-gobject gtk4 libadwaita python-cairo` |

The application folder is self-contained: `mct_data.py` holds the decoded
levels and sprites, and `art/` supplies the picture in **How to Play**.

## Controls

| Input | Action |
| --- | --- |
| Arrow keys (or WASD) | lead the mouse around |
| Backspace | take back the last move |
| R | restart the level — costs one of three lives |
| Escape | give up the level (asks first) |
| F2 / F3 | new game / practice any level |
| F1 | how to play |
| Ctrl+? | keyboard shortcuts |
| Enter | confirm the default button in any dialog |
| Click the play area | hand the keyboard back to the game |

The game also has the classic **Game**, **Options** and **Help** menus in the
title bar, with the same items as the original: New, Practice Level, Hall of
Fame, Quit; Undo Move, Give Up; How to Play, Keyboard Shortcuts, About.

## Screenshots

| | |
| --- | --- |
| ![The Game menu](screenshots/menu.png) | ![A cleared level](screenshots/level-clear.png) |
| ![Practice a Level](screenshots/practice.png) | ![Give up this level?](screenshots/giveup.png) |
| ![Hall of Fame](screenshots/hall.png) | ![Out of lives](screenshots/gameover.png) |
| ![Level 25](screenshots/level25.png) | ![Level 50, the biggest board](screenshots/level50.png) |
| ![How to Play](screenshots/help.png) | ![About](screenshots/about.png) |

![Keyboard shortcuts](screenshots/shortcuts.png)

## How the 1992 look maps onto modern GNOME

The original is a Windows 3.x application: blue title bar, menu bar, grey client
area. Only the client area is reproduced — the window around it is a plain GNOME
window with no stylesheet of its own, so the header bar, menus, popovers and
dialogs follow whatever theme the desktop uses (light, dark, HighContrast, a
third-party theme) exactly like every other app:

| 1992 | here |
| --- | --- |
| title bar and menu bar | standard `Adw.HeaderBar`, plain `Gtk.MenuButton`s with `Gio.Menu` models, and an `Adw.WindowTitle` reading `Cheese Terminator - Level N`; no custom CSS, no fixed colours |
| grey #C3C3C3 client area, sunken corridors | `BoardView`, a `DrawingArea` painting the original palette (shadow `#828282` on the north/west edges, white `#FFFFFF` on the south/east) |
| red LED step counter | four seven-segment digits drawn as polygons in a white/black frame |
| mice for lives | the original 30x30 mouse bitmap, sliced from the executable's resources |
| cheese and red dots | the original sprites, background keyed out at build time |
| "Cheese Terminator - Level 1" | window *and* header bar title |

The playfield is the one part with a fixed look, and it keeps one cell size on
every level: 30 px scaled by a factor that comes from the largest board (9x11),
not from the level on screen. Level 1 is a small board in the middle of the
window rather than a zoomed-in one, level 50 is the biggest, and both draw their
cells at the same size. Make the window too small and the whole set steps down
together — nothing is ever clipped.

Everything else is deliberately modern GNOME, because the HIG is about the
shell, not the game's skin:

* **Adw.ToastOverlay** for "Level 1 cleared in 10 steps" instead of a message box.
* **Adw.AlertDialog** for Practice a Level, Give Up and the end-of-game name
  prompt.
* **Adw.AboutDialog** with the 1992 copyright, the original author in the
  credits, and the app icon generated from the game's own artwork.
* **Gtk.ShortcutsWindow** (Ctrl+?) rather than a hand-rolled help table.
* **Adw.Dialog** + **Adw.PreferencesGroup** for the Hall of Fame and How to Play.
* Scores and progress live in `$XDG_DATA_HOME/cheese-terminator/scores.json`;
  nothing is written next to the application.

The window controls stay native (they are drawn by the shell), and the dialogs
follow the system light/dark preference while the playfield keeps its fixed VGA
palette — a 1992 game has no dark mode.

## Files

```
cheese_terminator.py        the application (board rules, renderer, window, dialogs)
mct_data.py                 embedded: the 50 levels + sprite bitmaps, base64
art/                        artwork for the How to Play dialog
icons/hicolor/              the app icon, 64 through 512 px
screenshots/                what it looks like
packaging/                  desktop entry and quick-sharun build script
.github/workflows/          CI that builds the AppImage and publishes releases
```

The application carries its own level and sprite data: copy the folder anywhere
and `python3 cheese_terminator.py` still works.

## Building the AppImage

CI builds on every push to `main` and attaches the AppImage to the workflow run;
pushing a tag such as `v1.0.0` also publishes it as a GitHub release:

```bash
git tag v1.0.0
git push origin v1.0.0
```

The AppImage is built with [quick-sharun](https://github.com/pkgforge-dev/Anylinux-AppImages),
which bundles libc, Python, PyGObject, GTK 4 and libadwaita along with the
game. The result does not depend on the host's GTK or Python, and runs on
glibc and musl distributions alike.

To build locally, run the build inside Arch Linux:

```bash
podman run --rm -it -v "$PWD:/work:Z" -w /work \
    ghcr.io/pkgforge-dev/archlinux:latest
```

Then, in the container:

```bash
curl -fsSL https://raw.githubusercontent.com/pkgforge-dev/anylinux-setup-action/main/setup.sh | sh
pacman -S --needed --noconfirm python python-gobject python-cairo gtk4 \
    libadwaita librsvg gdk-pixbuf2 shared-mime-info gsettings-desktop-schemas \
    adwaita-icon-theme hicolor-icon-theme ttf-dejavu fontconfig
sh packaging/build-appimage-anylinux.sh
```

The AppImage and its zsync file land in `dist/`. The GitHub workflow does the
same in `ghcr.io/pkgforge-dev/archlinux:latest` and smoke-tests the result
under Xvfb before uploading it.

## Credits

*Cheese Terminator* (1992) was written by Zsolt Krajcsik for Microsoft. This
reconstruction is for preservation and personal play; it is not affiliated with
or endorsed by Microsoft. The level layouts and sprite bitmaps are decoded from
the original executable, and the GNOME application is an independent rebuild
around them.
