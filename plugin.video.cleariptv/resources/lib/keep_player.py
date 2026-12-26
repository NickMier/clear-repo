# -*- coding: utf-8 -*-
"""Stops FFmpeg Direct from crashing Kodi after a channel is stopped.

FFmpeg Direct (pause/rewind) hands the FFmpeg library, which it shares with
Kodi, a function to call for log messages, and never takes it back. About two
seconds after the last channel stops, Kodi unloads FFmpeg Direct. The next
time FFmpeg has anything to log, even while Kodi loads a picture for a menu,
it calls a function that is gone and Kodi crashes.

So once FFmpeg Direct is in use, ask the system to never unload it. It costs
a few MB of memory until Kodi closes.
"""
import os

_kept = set()


def _loaded():
    """Files of FFmpeg Direct that this Kodi has in memory now."""
    found = set()
    with open("/proc/self/maps", encoding="utf-8", errors="replace") as f:
        for line in f:
            parts = line.rstrip("\n").split(None, 5)
            if len(parts) == 6 and "inputstream.ffmpegdirect" in os.path.basename(parts[5]):
                if not parts[5].endswith("(deleted)"):
                    found.add((parts[5], parts[4]))  # name and inode: an update is a new file
    return found


def keep():
    """Returns True if there was something new to keep."""
    if not hasattr(os, "RTLD_NODELETE") or not os.path.exists("/proc/self/maps"):
        return False  # not Linux
    new = _loaded() - _kept
    if not new:
        return False
    import ctypes

    for item in new:
        # NOLOAD: only ever touches a copy that Kodi has loaded itself
        ctypes.CDLL(item[0], mode=os.RTLD_NOW | os.RTLD_NOLOAD | os.RTLD_NODELETE)
        _kept.add(item)
    return True
