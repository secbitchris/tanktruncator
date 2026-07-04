#!/usr/bin/env python3
# vtank_log_guard.py -- keep VTank's error log from bloating and stalling macros.
#
# Band-aid for the "Value was either too large or too small for an Int16" storm:
# VTank rethrows+logs the same exception ~15x/sec, growing vtank-error.txt ~15 KB/s
# until it hits ~32 MB and chokes the plugin thread. This watcher truncates the log
# back to empty whenever it crosses a size threshold, so the macro stays alive.
#
# This does NOT fix the root cause (that's a server-side out-of-range value) -- it
# only caps the disk-bloat half of the problem. As a bonus it reports the storm's
# write rate, so you can SEE when the admin's fix lands (rate drops to ~0).
#
# Dependencies: none (Python 3 stdlib only). Run with:  python vtank_log_guard.py
#
# Usage:
#   python vtank_log_guard.py                 # watch default path, cap at 5 MB
#   python vtank_log_guard.py --once          # single pass then exit (for testing)
#   python vtank_log_guard.py --max-mb 10 --interval 5
#   python vtank_log_guard.py --path "D:\Games\...\vtank-error.txt"
#
# The default log location is derived from your user profile, or override it with
# the VTANK_LOG_PATH environment variable / the --path flag.

import argparse
import os
import time
from pathlib import Path

# Default Decal install location: <user home>\Documents\Decal Plugins\Virindi Tank
DEFAULT_PATH = os.environ.get("VTANK_LOG_PATH") or str(
    Path.home() / "Documents" / "Decal Plugins" / "Virindi Tank" / "vtank-error.txt"
)


def truncate(path):
    """Reset the log to empty. VTank appends per-write (FileMode.Append), so an
    external truncate is safe -- the next append lands at offset 0, no null padding.
    Returns bytes reclaimed, or -1 if the file was busy/unavailable."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0
    try:
        # r+b + truncate(0) works whether or not VTank holds a shared handle.
        with open(path, "r+b") as f:
            f.truncate(0)
        return size
    except OSError:
        return -1  # locked without share-write; skip this round, try again later


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def main():
    ap = argparse.ArgumentParser(description="Cap VTank's runaway error log.")
    ap.add_argument("--path", default=DEFAULT_PATH, help="path to vtank-error.txt")
    ap.add_argument("--max-mb", type=float, default=5.0,
                    help="truncate once the log exceeds this many MB (default 5)")
    ap.add_argument("--interval", type=float, default=10.0,
                    help="seconds between size checks (default 10)")
    ap.add_argument("--once", action="store_true",
                    help="do a single truncate pass and exit (for testing)")
    args = ap.parse_args()

    threshold = int(args.max_mb * 1024 * 1024)
    path = args.path

    print(f"[guard] watching: {path}")
    print(f"[guard] cap: {args.max_mb} MB   check every {args.interval}s")

    # Clean slate on startup so you're not carrying an already-huge file.
    reclaimed = truncate(path)
    if reclaimed > 0:
        print(f"[guard] startup: cleared {human(reclaimed)}")
    elif reclaimed == -1:
        print("[guard] startup: file busy (is AC/VTank holding it exclusively?) -- will retry")

    if args.once:
        return

    total_reclaimed = 0
    trims = 0
    last_check = time.monotonic()
    last_size = 0
    try:
        while True:
            time.sleep(args.interval)
            try:
                size = os.path.getsize(path)
            except OSError:
                continue

            # Report the storm's write rate between checks (diagnostic).
            now = time.monotonic()
            dt = now - last_check
            grew = size - last_size
            if dt > 0 and grew > 0:
                rate = grew / dt
                if rate > 1024:  # only chatter when it's actually storming
                    print(f"[guard] storm ~{human(rate)}/s   log at {human(size)}")
            last_check, last_size = now, size

            if size > threshold:
                reclaimed = truncate(path)
                if reclaimed > 0:
                    total_reclaimed += reclaimed
                    trims += 1
                    last_size = 0
                    print(f"[guard] trimmed {human(reclaimed)} "
                          f"(trim #{trims}, {human(total_reclaimed)} total)")
                elif reclaimed == -1:
                    print("[guard] over cap but file busy -- retrying next round")
    except KeyboardInterrupt:
        print(f"\n[guard] stopped. {trims} trims, {human(total_reclaimed)} reclaimed total.")


if __name__ == "__main__":
    main()
