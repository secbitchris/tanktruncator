#!/usr/bin/env python3
# vtank_log_guard_tray.py -- system-tray control for the VTank error-log guard.
#
# A tray icon that keeps VTank's error log from bloating and stalling macros.
# Right-click the icon for a menu:
#     Status (live)   -- storm rate + total reclaimed, at a glance
#     Enabled  [x]    -- toggle trimming on/off
#     Pause 10 min    -- temporary snooze (auto-resumes)
#     Trim now        -- force an immediate truncate
#     Open log folder -- jump to the Virindi Tank folder
#     Quit
# The icon is GREEN when actively guarding, YELLOW when paused/disabled, RED if the
# log is over cap and can't be trimmed (file busy).
#
# Dependencies: pip install pystray Pillow   (Python 3 stdlib otherwise)
# Run (no console window): double-click  start_vtank_guard.vbs
# Or directly:  python vtank_log_guard_tray.py
#
# Configuration (all optional, via environment variables):
#   VTANK_LOG_PATH   full path to vtank-error.txt (default: under your user profile)
#   VTANK_MAX_MB     trim once the log passes this many MB (default: 5)
#   VTANK_INTERVAL   seconds between size checks (default: 5)
#
# This is a BAND-AID: it caps disk bloat so macros survive. It does NOT fix the
# root cause (a server-side value exceeding signed-Int16 range).

import os
import subprocess
import threading
import time
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

# Default Decal install location: <user home>\Documents\Decal Plugins\Virindi Tank
LOG_PATH = os.environ.get("VTANK_LOG_PATH") or str(
    Path.home() / "Documents" / "Decal Plugins" / "Virindi Tank" / "vtank-error.txt"
)
MAX_BYTES = int(float(os.environ.get("VTANK_MAX_MB", "5")) * 1024 * 1024)
INTERVAL = float(os.environ.get("VTANK_INTERVAL", "5"))


# ---------- log operations -------------------------------------------------

def log_size():
    try:
        return os.path.getsize(LOG_PATH)
    except OSError:
        return 0


def truncate():
    """Reset the log to empty. Returns bytes reclaimed, or -1 if busy/unavailable."""
    size = log_size()
    if size == 0:
        return 0
    try:
        with open(LOG_PATH, "r+b") as f:
            f.truncate(0)
        return size
    except OSError:
        return -1


def human(n):
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


# ---------- tray icon images ----------------------------------------------

def make_icon(color):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((6, 6, 58, 58), fill=color, outline=(30, 30, 30, 255), width=3)
    # a little shield tick in the middle
    d.line((22, 34, 30, 44), fill=(255, 255, 255, 255), width=6)
    d.line((30, 44, 46, 20), fill=(255, 255, 255, 255), width=6)
    return img


ICON_GREEN = make_icon((60, 190, 90, 255))    # guarding
ICON_YELLOW = make_icon((230, 190, 40, 255))   # paused / disabled
ICON_RED = make_icon((220, 70, 60, 255))       # over cap, couldn't trim


# ---------- guard state / worker ------------------------------------------

class Guard:
    def __init__(self):
        self.enabled = True
        self.pause_until = 0.0        # monotonic time; 0 = not paused
        self.total_reclaimed = 0
        self.trims = 0
        self.rate = 0.0               # bytes/sec, smoothed
        self.over_cap_busy = False
        self._last_size = log_size()
        self._last_t = time.monotonic()
        self._stop = threading.Event()
        self.icon = None

    def active(self):
        return self.enabled and time.monotonic() >= self.pause_until

    def status_text(self, _item=None):
        if not os.path.exists(LOG_PATH):
            return f"Log not found -- set VTANK_LOG_PATH\n{LOG_PATH}"
        if not self.enabled:
            state = "Disabled"
        elif time.monotonic() < self.pause_until:
            mins = (self.pause_until - time.monotonic()) / 60
            state = f"Paused {mins:.0f}m"
        else:
            state = "Guarding"
        rate = f"{human(self.rate)}/s" if self.rate > 512 else "quiet"
        return (f"{state}  |  storm: {rate}  |  "
                f"log: {human(log_size())}  |  reclaimed: {human(self.total_reclaimed)} "
                f"({self.trims} trims)")

    def _refresh_icon(self):
        if self.icon is None:
            return
        if not os.path.exists(LOG_PATH):
            self.icon.icon = ICON_YELLOW      # nothing to guard yet
        elif self.over_cap_busy:
            self.icon.icon = ICON_RED
        elif self.active():
            self.icon.icon = ICON_GREEN
        else:
            self.icon.icon = ICON_YELLOW
        self.icon.title = "VTank Log Guard\n" + self.status_text()

    def worker(self):
        while not self._stop.is_set():
            time.sleep(INTERVAL)
            size = log_size()

            now = time.monotonic()
            dt = now - self._last_t
            grew = size - self._last_size
            if dt > 0:
                inst = max(0.0, grew) / dt
                # light smoothing so the readout isn't jumpy
                self.rate = 0.5 * self.rate + 0.5 * inst
            self._last_t = now
            self._last_size = size

            if self.active() and size > MAX_BYTES:
                got = truncate()
                if got > 0:
                    self.total_reclaimed += got
                    self.trims += 1
                    self._last_size = 0
                    self.over_cap_busy = False
                elif got == -1:
                    self.over_cap_busy = True
            else:
                if size <= MAX_BYTES:
                    self.over_cap_busy = False

            self._refresh_icon()

    # ----- menu actions -----
    def toggle_enabled(self, icon, item):
        self.enabled = not self.enabled
        self.pause_until = 0.0
        self._refresh_icon()

    def is_enabled(self, item):
        return self.enabled

    def pause_10(self, icon, item):
        self.pause_until = time.monotonic() + 10 * 60
        self._refresh_icon()

    def trim_now(self, icon, item):
        got = truncate()
        if got > 0:
            self.total_reclaimed += got
            self.trims += 1
            self._last_size = 0
        self._refresh_icon()

    def open_folder(self, icon, item):
        folder = os.path.dirname(LOG_PATH)
        try:
            os.startfile(folder)  # Windows
        except OSError:
            subprocess.Popen(["explorer", folder])

    def quit(self, icon, item):
        self._stop.set()
        icon.stop()


def main():
    guard = Guard()
    menu = pystray.Menu(
        pystray.MenuItem(guard.status_text, None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Enabled", guard.toggle_enabled, checked=guard.is_enabled),
        pystray.MenuItem("Pause 10 min", guard.pause_10),
        pystray.MenuItem("Trim now", guard.trim_now),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Open log folder", guard.open_folder),
        pystray.MenuItem("Quit", guard.quit),
    )
    icon = pystray.Icon("vtank_guard", ICON_GREEN, "VTank Log Guard", menu)
    guard.icon = icon

    # clean slate on startup, then start the worker
    truncate()
    threading.Thread(target=guard.worker, daemon=True).start()
    icon.run()


if __name__ == "__main__":
    main()
