#!/usr/bin/env python3
"""Cheese Terminator - the 1992 game, as a native GNOME application.

The game itself is a reconstruction of MCT.EXE (Microsoft, 1992, by Zsolt
Krajcsik): the fifty levels and the artwork are decoded out of the original
executable, and the play area is drawn in the original's 16-colour Windows 3.x
look - grey face, recessed corridors, LED step counter, mice for lives.

The shell around it is a libadwaita application, following the GNOME HIG:
header bar with the classic Game / Options / Help menus, toast feedback, and the
standard About and Keyboard Shortcuts windows.
"""

from __future__ import annotations

import base64
import io
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import cairo
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from mct_data import LEVELS, SPRITES  # noqa: E402

APP_ID = "io.github.clove3am.CheeseTerminator"
APP_NAME = "Cheese Terminator"
APP_VERSION = "1.0.0"
HERE = os.path.dirname(os.path.abspath(__file__))

# ---------------------------------------------------------------- the palette
# Sampled from screenshots of MCT.EXE running on Windows 3.x.
FACE = (195 / 255, 195 / 255, 195 / 255)
HILIGHT = (1.0, 1.0, 1.0)
SHADOW = (130 / 255, 130 / 255, 130 / 255)
BLACK = (0.0, 0.0, 0.0)
RED = (1.0, 0.0, 0.0)
DARK_RED = (195 / 255, 0.0, 0.0)
# The counter's unlit segments are a half-tone of red and black in the
# original - a sixteen-colour display dithering a maroon. At our size the
# same halftone reads as this dark red.
LED_DIM = (96 / 255, 0.0, 0.0)
YELLOW = (1.0, 1.0, 0.0)

TILE = 30           # the original's cell size, in pixels
# The original's proportions, in cell units: an 82px cell, 8px of face around
# the playfield, and a counter 1.6 cells wide by 0.7 tall, with roughly a
# third of a cell of face all round it.
PAD = 4             # face between the window edge and the playfield
INSET = 0.35        # face between the window edge and the counter / lives
DIGIT_W, DIGIT_H = 12, 18                       # one counter digit
LED_W, LED_H = 4 * DIGIT_W + 2, DIGIT_H + 2     # its panel, border included
# Big boards must fit whatever the window size, and every level has to be
# drawn at the same cell size - so the zoom comes from the largest board, not
# from the one on screen.
MAX_COLS = max(level["width"] for level in LEVELS)
MAX_ROWS = max(level["height"] for level in LEVELS)
NORTH, SOUTH, WEST, EAST = 1, 2, 4, 8

# The twelve mouse poses are rotations in 30 degree steps, 0 = facing east.
# They run clockwise as seen on screen: 3 faces south (down), 6 west, 9 north.
# Screen y grows downwards, so the angle is atan2(dy, dx) - negating dy here
# turned the mouse upside down, travelling north while walking south.
def mouse_frame(dx: int, dy: int) -> int:
    if dx == 0 and dy == 0:
        return 0
    angle = math.degrees(math.atan2(dy, dx)) % 360
    return int(round(angle / 30)) % 12


def enter_chooses_default(widget, dialog) -> None:
    """Make Return in a dialog's extra child choose the default response.

    A GtkSpinButton commits the typed text on Return without ever emitting
    “activate”, so the key has to be caught before the child sees it.
    """

    def pressed(_controller, keyval, _keycode, _state):
        if keyval not in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter):
            return False
        update = getattr(widget, "update", None)
        if update is not None:
            update()          # commit whatever was typed into the field
        return dialog.activate_default()

    controller = Gtk.EventControllerKey()
    controller.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
    controller.connect("key-pressed", pressed)
    widget.add_controller(controller)


# ---------------------------------------------------------------- game state
class Board:
    """One level plus the rules: push one wheel at a time, dots deliver."""

    def __init__(self, level: dict):
        self.level = level
        self.w = level["width"]
        self.h = level["height"]
        self.walls = level["walls"]
        self.solid = {(x, y) for x, y in level["solid"]}
        self.holes = {(x, y) for x, y in level["holes"]}
        self.start_cheese = frozenset((x, y) for x, y in level["cheese"])
        self.start_mouse = tuple(level["mouse"])
        self.reset()

    # -- queries
    def is_open(self, x: int, y: int) -> bool:
        return 0 <= x < self.w and 0 <= y < self.h and (x, y) not in self.solid

    def wall(self, x: int, y: int) -> int:
        return self.walls[y][x]

    def remaining(self) -> int:
        return len(self.holes - self.cheese)

    def solved(self) -> bool:
        return not (self.holes - self.cheese)

    def delivered(self, x: int, y: int) -> bool:
        return (x, y) in self.holes and (x, y) in self.cheese

    # -- actions
    def reset(self) -> None:
        self.mouse = self.start_mouse
        self.cheese = set(self.start_cheese)
        self.steps = 0
        self.face = (1, 0)
        self._undo = []

    def _snapshot(self):
        return (self.mouse, frozenset(self.cheese), self.steps, self.face)

    def move(self, dx: int, dy: int) -> bool:
        """Try to move/push. Returns True if anything happened."""
        mx, my = self.mouse
        self.face = (dx, dy)
        bit = NORTH if dy < 0 else SOUTH if dy > 0 else WEST if dx < 0 else EAST
        if self.wall(mx, my) & bit:
            return False
        nx, ny = mx + dx, my + dy
        if not self.is_open(nx, ny):
            return False
        if (nx, ny) in self.cheese:
            bx, by = nx + dx, ny + dy
            if not self.is_open(bx, by) or (bx, by) in self.cheese:
                return False
            if self.wall(nx, ny) & bit:
                return False
            self._undo.append(self._snapshot())
            self.cheese.discard((nx, ny))
            self.cheese.add((bx, by))
        else:
            self._undo.append(self._snapshot())
        self.mouse = (nx, ny)
        self.steps += 1
        return True

    def undo(self) -> bool:
        if not self._undo:
            return False
        mouse, cheese, steps, face = self._undo.pop()
        self.mouse, self.cheese, self.steps, self.face = mouse, set(cheese), steps, face
        return True


# ---------------------------------------------------------------- sprites
_sprites: dict[str, cairo.ImageSurface] = {}
_body: dict[int, tuple[float, float]] = {}


def mouse_body(frame: int) -> tuple[float, float]:
    """Centre of the mouse's body inside its 30x30 sprite, in cell units.

    Measured from the body's bounding box (the tail, half the head and the
    whiskers are left out), so the four cardinal poses recentre the body on
    the cell and the diagonal poses stay within their own row and column.
    """
    if frame not in _body:
        surface = sprite("mouse_%02d" % frame)
        x0, y0, x1, y1 = surface.get_width(), surface.get_height(), 0, 0
        surface.flush()
        data = surface.get_data()
        stride = surface.get_stride()
        for yy in range(surface.get_height()):
            row = yy * stride
            for xx in range(surface.get_width()):
                if data[row + xx * 4 + 3] > 0x80:   # ink, not a soft edge
                    if xx < x0: x0 = xx
                    if xx > x1: x1 = xx
                    if yy < y0: y0 = yy
                    if yy > y1: y1 = yy
        _body[frame] = ((x0 + x1 + 1) / 60, (y0 + y1 + 1) / 60)
    return _body[frame]


def sprite(name: str):
    """A sprite bitmap decoded from the executable, or None."""
    if name not in _sprites:
        blob = SPRITES.get(name)
        if not blob:
            return None
        data = base64.b64decode(blob)
        _sprites[name] = cairo.ImageSurface.create_from_png(io.BytesIO(data))
    return _sprites[name]


def paint_sprite(cr, name: str, x: float, y: float, w: float, h: float) -> bool:
    """Blit a sprite with nearest-neighbour scaling, so the pixels stay square."""
    surface = sprite(name)
    if surface is None:
        return False
    cr.save()
    cr.translate(x, y)
    cr.scale(w / surface.get_width(), h / surface.get_height())
    pattern = cairo.SurfacePattern(surface)
    pattern.set_filter(cairo.FILTER_NEAREST)
    cr.set_source(pattern)
    cr.paint()
    cr.restore()
    return True


# ---------------------------------------------------------------- drawing
# The counter's digits. Each is a seven-segment cell; the lit segments are
# red, and the ones the display is not using are a dark red - the original
# dithers them into that shade, the way a sixteen-colour Windows display has
# to, and a dark red reads the same at any size.
SEGMENTS = {
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
    "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg",
}
ALL_SEGMENTS = "abcdefg"


def draw_digit(cr, digit: str, x: float, y: float, w: float, h: float) -> None:
    """One counter digit: chunky hexagonal segments with visible gaps."""
    lit = SEGMENTS.get(digit, "")
    t = w * 0.21                        # segment thickness, as in the original
    half = t / 2
    gap = t * 0.35                     # the dark gap around every segment
    left, right = x + half + gap * 0.5, x + w - half - gap * 0.5
    top, bottom = y + gap, y + h - gap
    mid = (top + bottom) / 2

    def hseg(y0, x0, x1):
        cr.move_to(x0 + half, y0 - half)
        cr.line_to(x1 - half, y0 - half)
        cr.line_to(x1, y0)
        cr.line_to(x1 - half, y0 + half)
        cr.line_to(x0 + half, y0 + half)
        cr.line_to(x0, y0)
        cr.close_path()
        cr.fill()

    def vseg(x0, y0, y1):
        cr.move_to(x0 - half, y0 + half)
        cr.line_to(x0, y0)
        cr.line_to(x0 + half, y0 + half)
        cr.line_to(x0 + half, y1 - half)
        cr.line_to(x0, y1)
        cr.line_to(x0 - half, y1 - half)
        cr.close_path()
        cr.fill()

    shapes = {
        "a": (hseg, (top, left, right)),
        "g": (hseg, (mid, left, right)),
        "d": (hseg, (bottom, left, right)),
        "f": (vseg, (left, top, mid)),
        "b": (vseg, (right, top, mid)),
        "e": (vseg, (left, mid, bottom)),
        "c": (vseg, (right, mid, bottom)),
    }
    for name in ALL_SEGMENTS:
        cr.set_source_rgb(*(RED if name in lit else LED_DIM))
        draw, args = shapes[name]
        draw(*args)


class BoardView(Gtk.DrawingArea):
    """Draws the whole 1992 client area: playfield, LED counter, lives.

    The counter and the mice sit below the playfield - bottom left and
    bottom right - and the playfield grows around them; they never move.
    """

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.board: Board | None = None
        self.lives = 3
        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_draw_func(self._draw)
        self.set_focusable(True)
        # Clicking the play area puts the keyboard back on the game, the way a
        # canvas widget behaves everywhere else in GNOME. Without this a menu
        # button keeps focus - and its focus ring - after being used.
        click = Gtk.GestureClick()
        click.connect("pressed", lambda *_: self.grab_focus())
        self.add_controller(click)

    # match the window's share of space
    def do_measure(self, orientation, for_size):
        return (240, 240, -1, -1)

    def _draw(self, area, cr, width, height):
        cr.set_antialias(cairo.ANTIALIAS_NONE)
        cr.set_source_rgb(*FACE)
        cr.paint()
        self._frame(cr, width, height)

        board = self.board
        if board is None:
            return

        scale = self._scale(width, height)
        tile = TILE * scale
        pad = PAD * scale
        inset = int(tile * INSET)
        band = self._band(scale)      # the strip of face under the playfield
        ox = (width - board.w * tile) // 2
        play_h = height - band - 2 * pad
        oy = pad + (play_h - board.h * tile) // 2

        self._field(cr, board, ox, oy, tile, scale)
        self._items(cr, board, ox, oy, tile, scale)

        # As in the original, the counter sits at the bottom left of the
        # client area and the mice at the bottom right, on a strip of face
        # under the playfield, each with the same margin from the edge.
        band_y = height - band
        self._led(cr, inset, band_y + (band - LED_H * scale) // 2, scale,
                  board.steps)
        lives_h = int(tile * 0.85)
        self._lives(cr, width - inset,
                    band_y + (band - lives_h) // 2, tile)

    @staticmethod
    def _band(scale: int) -> int:
        """Height of the strip under the playfield that holds the status."""
        tile = TILE * scale
        inset = int(tile * INSET)
        return max(LED_H * scale, int(tile * 0.85)) + 2 * inset

    @classmethod
    def _scale(cls, width: int, height: int) -> int:
        """The zoom: one cell size for every level, set by the largest board."""
        for scale in (4, 3, 2, 1):
            tile = TILE * scale
            if (width - 2 * PAD * scale >= MAX_COLS * tile
                    and height - cls._band(scale) - 2 * PAD * scale
                    >= MAX_ROWS * tile):
                return scale
        return 1

    # -- chrome
    def _frame(self, cr, width, height):
        """The raised client edge of a Windows 3.x window."""
        cr.set_source_rgb(*BLACK)
        cr.rectangle(0, 0, width, height)
        cr.set_line_width(1)
        cr.stroke()
        cr.set_source_rgb(*HILIGHT)
        cr.rectangle(1, 1, width - 2, 2)
        cr.rectangle(1, 1, 2, height - 2)
        cr.fill()
        cr.set_source_rgb(*SHADOW)
        cr.rectangle(1, height - 3, width - 2, 2)
        cr.rectangle(width - 3, 1, 2, height - 2)
        cr.fill()

    def _field(self, cr, board, ox, oy, tile, scale):
        # One open cell with all four walls is a detached block rather than a
        # corridor, and the original draws those as raised islands: a black
        # outline with a shadow along the bottom and right. Every other cell
        # is part of the window face, so its grooves get shadows on the
        # top/left and highlights on the bottom/right, as in the original.
        all_walls = NORTH | SOUTH | WEST | EAST
        island = set()
        for y in range(board.h):
            for x in range(board.w):
                if board.is_open(x, y) and board.wall(x, y) == all_walls:
                    island.add((x, y))
        # The buoys around an island are drawn as plain face after the islands.
        around = set()
        for x, y in island:
            around |= {(x, y - 1), (x - 1, y), (x, y + 1), (x + 1, y)}
        edge = max(2, 2 * scale)
        for x, y in sorted(around - island):
            if board.is_open(x, y):
                cr.set_source_rgb(*FACE)
                cr.rectangle(ox + x * tile, oy + y * tile, tile, tile)
                cr.fill()
        for x, y in sorted(island):
            px, py = ox + x * tile, oy + y * tile
            # A closed 1px outline sits just outside the cell, then the drop
            # shadow runs along its bottom and right.
            cr.set_line_width(1)
            cr.set_source_rgb(*BLACK)
            cr.rectangle(px - 0.5, py - 0.5, tile + 1, tile + 1)
            cr.stroke()
            cr.set_source_rgb(*SHADOW)
            cr.rectangle(px - 0.5, py + tile + 0.5, tile + edge + 1.5, edge)
            cr.rectangle(px + tile + 0.5, py + edge + 0.5, edge, tile - edge)
            cr.fill()
        for y in range(board.h):
            for x in range(board.w):
                if not board.is_open(x, y) or (x, y) in island or (x, y) in around:
                    continue
                px, py = ox + x * tile, oy + y * tile
                walls = board.wall(x, y)
                # Shadows on the top/left, highlights on the bottom/right.
                cr.set_source_rgb(*SHADOW)
                if walls & NORTH:
                    cr.rectangle(px, py, tile, edge)
                if walls & WEST:
                    cr.rectangle(px, py, edge, tile)
                cr.fill()
                cr.set_source_rgb(*HILIGHT)
                if walls & SOUTH:
                    cr.rectangle(px, py + tile - edge, tile, edge)
                if walls & EAST:
                    cr.rectangle(px + tile - edge, py, edge, tile)
                cr.fill()

    def _items(self, cr, board, ox, oy, tile, scale):
        # delivery squares
        for x, y in board.holes:
            if not board.is_open(x, y):
                continue
            cx = ox + x * tile + tile / 2
            cy = oy + y * tile + tile / 2
            r = tile * 0.10
            cr.set_source_rgb(*DARK_RED)
            cr.arc(cx, cy, r, 0, 2 * math.pi)
            cr.fill()
            cr.set_source_rgb(*RED)
            cr.arc(cx - tile * 0.012, cy - tile * 0.012, r * 0.78, 0, 2 * math.pi)
            cr.fill()

        # wheels, bitten once delivered
        for x, y in board.cheese:
            name = "cheese_bitten" if board.delivered(x, y) else "cheese_whole"
            px, py = ox + x * tile, oy + y * tile
            if not paint_sprite(cr, name, px, py, tile, tile):
                cr.set_source_rgb(*YELLOW)
                cr.arc(px + tile / 2, py + tile / 2, tile * 0.36, 0, 2 * math.pi)
                cr.fill()

        # the mouse. The sprite is not centred in its 30x30 frame - the head
        # and nose sit out in front of the body - so it is placed by its body
        # instead, which keeps the mouse on the middle of its cell.
        mx, my = board.mouse
        frame = mouse_frame(*board.face)
        px, py = ox + mx * tile, oy + my * tile
        bx, by = mouse_body(frame)
        px += tile / 2 - bx * tile
        py += tile / 2 - by * tile
        if not paint_sprite(cr, "mouse_%02d" % frame, px, py, tile, tile):
            cr.set_source_rgb(*HILIGHT)
            cr.arc(px + tile / 2, py + tile / 2, tile * 0.3, 0, 2 * math.pi)
            cr.fill()

    def _led(self, cr, x, y, scale, steps):
        """The four-digit step counter, as the original paints it.

        Four digits on a black window, in a panel recessed into the face: a
        one-pixel shadow along the top and left and a one-pixel highlight
        along the bottom and right.
        """
        w, h = LED_W * scale, LED_H * scale
        cr.set_source_rgb(*SHADOW)
        cr.rectangle(x + scale, y, w - scale, scale)
        cr.rectangle(x, y + scale, scale, h - scale)
        cr.fill()
        cr.set_source_rgb(*HILIGHT)
        cr.rectangle(x + scale, y + h - scale, w - scale, scale)
        cr.rectangle(x + w - scale, y + scale, scale, h - scale)
        cr.fill()
        cr.set_source_rgb(*BLACK)
        cr.rectangle(x + scale, y + scale, w - 2 * scale, h - 2 * scale)
        cr.fill()

        text = "%04d" % (int(steps) % 10000)
        for side, digit in enumerate(text):
            draw_digit(cr, digit, x + scale + side * DIGIT_W * scale,
                       y + scale, DIGIT_W * scale, DIGIT_H * scale)

    def _lives(self, cr, right, y, tile):
        """One mouse per life, right-aligned in the band under the playfield."""
        size = tile * 0.85
        for i in range(self.lives):
            px = right - size * (i + 1) - size * 0.25 * i
            paint_sprite(cr, "mouse_00", px, y, size, size)


# ---------------------------------------------------------------- persistence
def data_dir() -> str:
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")
    path = os.path.join(base, "cheese-terminator")
    os.makedirs(path, exist_ok=True)
    return path


class Scores:
    """Hall of Fame plus the level the player reached, in one JSON file."""

    def __init__(self):
        self.path = os.path.join(data_dir(), "scores.json")
        self.load()

    def load(self):
        try:
            with open(self.path) as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            data = {}
        self.entries = data.get("entries", [])
        self.progress = int(data.get("progress", 0))
        self.lives = int(data.get("lives", 3))

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as fh:
            json.dump({"entries": self.entries,
                       "progress": self.progress,
                       "lives": self.lives}, fh, indent=1)
        os.replace(tmp, self.path)

    def add(self, name: str, level: int, steps: int):
        self.entries.append({"name": name, "level": level, "steps": steps})
        self.entries.sort(key=lambda e: (-e["level"], e["steps"]))
        del self.entries[8:]
        self.save()


# ---------------------------------------------------------------- the window
class MainWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app)
        self.scores = Scores()
        self.set_default_size(780, 880)
        self.set_title(APP_NAME)

        self.level_index = max(0, min(self.scores.progress, len(LEVELS) - 1))
        self.lives = max(1, min(self.scores.lives, 3))
        self.board = Board(LEVELS[self.level_index])
        self.pending_next = False

        self.view = BoardView(self)
        self.view.board = self.board
        self.view.lives = self.lives

        self.toasts = Adw.ToastOverlay()
        self.toasts.set_child(self.view)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(self._headerbar())
        toolbar.set_content(self.toasts)
        self.set_content(toolbar)

        self._install_actions()
        self._sync_title()
        self.view.grab_focus()

    # -- header bar ------------------------------------------------------
    def _headerbar(self) -> Adw.HeaderBar:
        bar = Adw.HeaderBar()
        bar.set_show_end_title_buttons(True)

        self.title_widget = Adw.WindowTitle(title=APP_NAME)
        bar.set_title_widget(self.title_widget)

        bar.pack_start(self._menu_button("Game", "game-menu"))
        bar.pack_start(self._menu_button("Options", "options-menu"))
        bar.pack_end(self._menu_button("Help", "help-menu"))
        return bar

    def _menu_button(self, label: str, which: str) -> Gtk.MenuButton:
        button = Gtk.MenuButton(label=label)
        button.set_menu_model(self._menu_model(which))
        return button

    def _menu_model(self, which: str) -> Gio.Menu:
        menu = Gio.Menu()
        if which == "game-menu":
            section = Gio.Menu()
            section.append("New Game", "win.new")
            section.append("Practice Level…", "win.practice")
            section.append("Hall of Fame…", "win.hall")
            menu.append_section(None, section)
            section = Gio.Menu()
            section.append("Quit", "win.quit")
            menu.append_section(None, section)
        elif which == "options-menu":
            section = Gio.Menu()
            section.append("Undo Move", "win.undo")
            section.append("Give Up", "win.giveup")
            menu.append_section(None, section)
        else:
            section = Gio.Menu()
            section.append("How to Play", "win.help")
            section.append("Keyboard Shortcuts", "win.shortcuts")
            menu.append_section(None, section)
            section = Gio.Menu()
            section.append("About Cheese Terminator…", "win.about")
            menu.append_section(None, section)
        return menu

    # -- actions ---------------------------------------------------------
    def _install_actions(self) -> None:
        def add(name, callback, accels=()):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)
            for accel in accels:
                self.get_application().set_accels_for_action("win." + name, [accel])

        add("new", lambda *_: self.new_game(), ["F2"])
        add("practice", lambda *_: self.choose_level(), ["F3"])
        add("hall", lambda *_: self.show_hall())
        add("undo", lambda *_: self.undo(), ["BackSpace"])
        add("giveup", lambda *_: self.give_up(), ["Escape"])
        add("restart", lambda *_: self.restart_level(), ["r"])
        add("help", lambda *_: self.show_help(), ["F1"])
        add("shortcuts", lambda *_: self.show_shortcuts(), ["<Control>question"])
        add("about", lambda *_: self.show_about())
        add("quit", lambda *_: self.get_application().quit(), ["<Control>q"])

    # -- helpers ---------------------------------------------------------
    def _sync_title(self) -> None:
        text = "%s - Level %d" % (APP_NAME, self.level_index + 1)
        self.title_widget.set_title(text)
        self.set_title(text)

    def _refresh(self) -> None:
        self.view.lives = self.lives
        self.view.queue_draw()
        self.scores.progress = self.level_index
        self.scores.lives = self.lives
        self.scores.save()

    def _toast(self, text: str) -> None:
        self.toasts.add_toast(Adw.Toast.new(text))

    # -- commands --------------------------------------------------------
    def start_level(self, index: int) -> None:
        self.level_index = max(0, min(index, len(LEVELS) - 1))
        self.board = Board(LEVELS[self.level_index])
        self.view.board = self.board
        self.pending_next = False
        self._sync_title()
        self._refresh()

    def new_game(self) -> None:
        self.lives = 3
        self.start_level(0)
        self._toast("New game — level 1")

    def choose_level(self) -> None:
        dialog = Adw.AlertDialog(
            heading="Practice a Level",
            body="Play any of the fifty levels. Nothing is scored.")
        spin = Gtk.SpinButton.new_with_range(1, len(LEVELS), 1)
        spin.set_value(self.level_index + 1)
        spin.set_halign(Gtk.Align.CENTER)
        spin.set_activates_default(True)
        dialog.set_extra_child(spin)
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("play", "Play")
        dialog.set_response_appearance("play", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("play")
        dialog.connect("response", lambda d, r: self.start_level(int(spin.get_value()) - 1)
                       if r == "play" else None)
        enter_chooses_default(spin, dialog)
        dialog.present(self)
        spin.grab_focus()
        spin.select_region(0, -1)   # typing replaces the level number

    def undo(self) -> None:
        if self.board.undo():
            self._refresh()

    def restart_level(self) -> None:
        self.lives -= 1
        if self.lives <= 0:
            self.game_over()
            return
        self.board.reset()
        self._refresh()
        self._toast("Level restarted — %d %s left"
                    % (self.lives, "life" if self.lives == 1 else "lives"))

    def give_up(self) -> None:
        dialog = Adw.AlertDialog(
            heading="Give up this level?",
            body="The wheel goes back to the start and you lose one of your three lives.")
        dialog.add_response("cancel", "Keep Playing")
        dialog.add_response("giveup", "Give Up")
        dialog.set_response_appearance("giveup", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.connect("response", lambda d, r: self.restart_level() if r == "giveup" else None)
        dialog.present(self)

    # -- level flow ------------------------------------------------------
    def after_move(self) -> None:
        self._refresh()
        if not self.board.solved():
            return
        if self.level_index + 1 >= len(LEVELS):
            self.win_game()
            return
        self.pending_next = True
        self._toast("Level %d cleared in %d steps" % (self.level_index + 1, self.board.steps))
        GLib.timeout_add(700, self._advance)

    def _advance(self) -> bool:
        if self.pending_next:
            self.start_level(self.level_index + 1)
        return False

    def game_over(self) -> None:
        self.lives = 0
        self._refresh()
        dialog = Adw.AlertDialog(
            heading="Out of lives",
            body="You reached level %d in %d steps. Add your name to the Hall of Fame."
                 % (self.level_index + 1, self.board.steps))
        entry = Gtk.Entry()
        entry.set_text("Anonymous")
        entry.set_activates_default(True)
        enter_chooses_default(entry, dialog)
        dialog.set_extra_child(entry)
        # The name is the only thing to fill in, so it starts focused with its
        # text selected: typing replaces "Anonymous", Enter saves.
        dialog.set_focus(entry)
        entry.select_region(0, -1)
        dialog.add_response("skip", "Skip")
        dialog.add_response("save", "Save Score")
        dialog.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)
        dialog.set_default_response("save")

        def on_response(_dialog, response):
            if response == "save":
                self.scores.add(entry.get_text().strip() or "Anonymous",
                                self.level_index + 1, self.board.steps)
                self.show_hall()
            self.lives = 3
            self.start_level(0)
        dialog.connect("response", on_response)
        dialog.present(self)

        # grab_focus() returns True, so it has to be wrapped: as an idle
        # callback itself it would re-run -and re-select the text- forever,
        # which made every keystroke replace the whole name.
        def focus_entry() -> bool:
            entry.grab_focus()
            return False

        GLib.idle_add(focus_entry)

    def win_game(self) -> None:
        self.scores.add("Champion", len(LEVELS), self.board.steps)
        self.show_hall()
        self.lives = 3
        self.start_level(0)

    # -- dialogs ---------------------------------------------------------
    @staticmethod
    def _dialog_header(title: str) -> Adw.HeaderBar:
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.WindowTitle(title=title))
        return header

    def show_hall(self) -> None:
        dialog = Adw.Dialog()
        dialog.set_content_width(400)
        dialog.set_content_height(460)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(self._dialog_header("Hall of Fame"))

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        for side, value in (("top", 6), ("bottom", 18), ("start", 18), ("end", 18)):
            getattr(box, "set_margin_" + side)(value)

        if self.scores.entries:
            group = Adw.PreferencesGroup(title="Best deliveries")
            for i, entry in enumerate(self.scores.entries, 1):
                row = Adw.ActionRow(
                    title="%d. %s" % (i, entry["name"]),
                    subtitle="Level %d" % entry["level"])
                steps = Gtk.Label(label="%d steps" % entry["steps"])
                steps.add_css_class("dim-label")
                row.add_suffix(steps)
                group.add(row)
            box.append(group)
        else:
            empty = Adw.StatusPage(
                icon_name="media-floppy-symbolic",
                title="Nothing yet",
                description="Finish a game to put a name on the board.")
            empty.remove_css_class("background")
            box.append(empty)

        clamp = Adw.Clamp()
        clamp.set_maximum_size(420)
        clamp.set_tightening_threshold(360)
        clamp.set_child(box)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(clamp)
        scroller.set_vexpand(True)
        toolbar.set_content(scroller)
        dialog.set_child(toolbar)
        dialog.present(self)

    def show_help(self) -> None:
        dialog = Adw.Dialog()
        dialog.set_content_width(480)
        dialog.set_content_height(560)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(self._dialog_header("How to Play"))

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, "set_margin_" + side)(22)

        art_path = os.path.join(HERE, "art", "mouse_cheese.png")
        if os.path.exists(art_path):
            art = Gtk.Picture.new_for_filename(art_path)
            art.set_content_fit(Gtk.ContentFit.CONTAIN)
            art.set_can_shrink(True)
            art.set_size_request(-1, 120)
            art.set_halign(Gtk.Align.CENTER)
            box.append(art)

        # A read-only TextView wraps to the dialog width; a wrapping Label
        # reports its full unwrapped width as its natural size and drags the
        # dialog off the screen instead.
        view = Gtk.TextView()
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.set_editable(False)
        view.set_cursor_visible(False)
        view.set_left_margin(2)
        view.set_right_margin(2)
        view.add_css_class("body")
        view.get_buffer().set_text("\n\n".join([
            "Push every wheel of cheese onto a red dot without blocking your "
            "further moves. When a wheel arrives on a dot, a slice breaks off.",
            "You can move one piece of cheese at a time, and only in a forward "
            "direction. Use the arrow keys to lead the mouse around. Backspace "
            "takes back your last move.",
            "A new game starts at level one and feeds the Hall of Fame. Practice "
            "plays any single level without scoring. You have three lives; giving "
            "up a level costs one.",
        ]))
        box.append(view)

        toolbar.set_content(box)
        dialog.set_child(toolbar)
        dialog.present(self)

    def show_shortcuts(self) -> None:
        builder = Gtk.Builder()
        builder.add_from_string(SHORTCUTS_XML)
        window = builder.get_object("shortcuts")
        window.set_transient_for(self)
        window.set_modal(True)
        window.present()

    def show_about(self) -> None:
        about = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=APP_VERSION,
            comments="The 1992 Windows 3.x game, rebuilt from MCT.EXE.\n\n"
                     "All fifty levels and the artwork are decoded out of the "
                     "original executable, and the play area is drawn in the "
                     "original's sixteen-colour Windows look.",
            copyright="© 1992 Microsoft Corporation",
            developers=["Zsolt Krajcsik"],
            translator_credits="Reconstruction: decoded from MCT.EXE",
            # chroscielski.pl no longer resolves, so the link goes to the
            # archived page for the original 1992 game.
            website="https://web.archive.org/web/20260215191630/"
                    "https://chroscielski.pl/cheese-terminator/")
        about.present(self)


# ---------------------------------------------------------------- shortcuts
SHORTCUTS_XML = """
<interface>
  <object class="GtkShortcutsWindow" id="shortcuts">
    <property name="title">Keyboard Shortcuts</property>
    <property name="modal">True</property>
    <child>
      <object class="GtkShortcutsSection">
        <property name="section-name">playing</property>
        <property name="max-height">10</property>
        <child>
          <object class="GtkShortcutsGroup">
            <property name="title">Moving</property>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">Lead the mouse</property>
                <property name="accelerator">Up Down Left Right</property>
              </object>
            </child>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">Take back the last move</property>
                <property name="accelerator">BackSpace</property>
              </object>
            </child>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">Restart the level (costs a life)</property>
                <property name="accelerator">r</property>
              </object>
            </child>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">Give up the level</property>
                <property name="accelerator">Escape</property>
              </object>
            </child>
          </object>
        </child>
        <child>
          <object class="GtkShortcutsGroup">
            <property name="title">Game</property>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">New game</property>
                <property name="accelerator">F2</property>
              </object>
            </child>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">Practice a level</property>
                <property name="accelerator">F3</property>
              </object>
            </child>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">How to play</property>
                <property name="accelerator">F1</property>
              </object>
            </child>
            <child>
              <object class="GtkShortcutsShortcut">
                <property name="title">Keyboard shortcuts</property>
                <property name="accelerator">&lt;Control&gt;question</property>
              </object>
            </child>
          </object>
        </child>
      </object>
    </child>
  </object>
</interface>
"""

MOVE_KEYS = {
    Gdk.KEY_Up: (0, -1), Gdk.KEY_Down: (0, 1),
    Gdk.KEY_Left: (-1, 0), Gdk.KEY_Right: (1, 0),
    Gdk.KEY_w: (0, -1), Gdk.KEY_s: (0, 1),
    Gdk.KEY_a: (-1, 0), Gdk.KEY_d: (1, 0),
    Gdk.KEY_W: (0, -1), Gdk.KEY_S: (0, 1),
    Gdk.KEY_A: (-1, 0), Gdk.KEY_D: (1, 0),
}


# ---------------------------------------------------------------- application
class Application(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID,
                         flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.window = None

    def do_startup(self):
        Adw.Application.do_startup(self)
        # Let the About dialog and the shell find our icon, whether the app
        # runs from this source folder or from an AppImage.
        icons = os.path.join(HERE, "icons")
        display = Gdk.Display.get_default()
        if os.path.isdir(icons) and display is not None:
            Gtk.IconTheme.get_for_display(display).add_search_path(icons)

    def do_activate(self):
        if self.window is None:
            self.window = MainWindow(self)
            controller = Gtk.EventControllerKey()
            controller.connect("key-pressed", self._on_key)
            self.window.add_controller(controller)
        self.window.present()

    def _on_key(self, _controller, keyval, _keycode, state):
        window = self.window
        if window is None or window.board is None:
            return False
        direction = MOVE_KEYS.get(keyval)
        if direction is None:
            return False
        dialog_open = window.get_visible_dialog() is not None
        if dialog_open:
            return False
        if not window.view.has_focus():
            window.view.grab_focus()
        if window.board.move(*direction):
            window.after_move()
        else:
            window._refresh()
        return True


def main(argv: list[str]) -> int:
    GLib.set_application_name(APP_NAME)
    return Application().run(argv)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
