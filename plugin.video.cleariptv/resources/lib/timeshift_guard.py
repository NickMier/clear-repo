# -*- coding: utf-8 -*-
"""Protects Kodi from channels that crash FFmpeg Direct (pause/rewind).

FFmpeg Direct can crash Kodi outright while opening some streams - no
Python error, Kodi just closes. So the background service writes a note as
a live channel starts opening and removes it once the picture is up (or
playback stops). If Kodi starts and the note is still there, Kodi died
while opening that channel. The fault is in FFmpeg Direct, not the channel
(three different ones so far), so one crash is enough: pause/rewind is
switched off for every channel on this TV.
The same goes for the first seconds after a channel is stopped, when Kodi
can crash while it clears the player away. That only blocks the one channel,
until it happens on 3 different ones.
"""
import json
import os
import time
from urllib.parse import parse_qs, urlparse

import xbmcaddon
import xbmcvfs

ADDON_ID = "plugin.video.cleariptv"
FILE = "timeshift_guard.json"
MAX_CHANNELS = 3


def _path(addon=None):
    addon = addon or xbmcaddon.Addon(ADDON_ID)
    return os.path.join(xbmcvfs.translatePath(addon.getAddonInfo("profile")), FILE)


def load(addon=None):
    try:
        with open(_path(addon), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(data, addon=None):
    path = _path(addon)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())  # must survive Kodi crashing a moment later
        os.replace(tmp, path)
    except OSError:
        pass


def channel_key(url):
    """Same key for the stream URL and for ClearIPTV's plugin:// play link."""
    url = (url or "").strip()
    if url.startswith("plugin://"):
        inner = parse_qs(urlparse(url).query).get("url", [""])[0]
        if inner:
            url = inner
    url = url.split("|")[0]
    p = urlparse(url)
    if not p.scheme.startswith("http"):
        return ""
    return f"{p.hostname or ''}{p.path}".lower()


def is_live(url):
    key = channel_key(url)
    if not key:
        return False
    if "/movie/" in key or "/series/" in key or "/vod/" in key:
        return False
    return "/live/" in key or key.endswith(".ts") or key.endswith(".m3u8") or "." not in key.rsplit("/", 1)[-1]


def blocked(url, data=None):
    key = channel_key(url)
    return bool(key) and key in (data if data is not None else load()).get("blocked", {})


def mark_opening(url, name=""):
    data = load()
    data["pending"] = {"key": channel_key(url), "name": name, "at": time.time()}
    data.pop("stopping", None)  # Kodi got through that stop
    save(data)


def mark_stopping(url, name=""):
    data = load()
    data.pop("pending", None)
    data["stopping"] = {"key": channel_key(url), "name": name, "at": time.time()}
    save(data)


def clear_stopping():
    data = load()
    if data.pop("stopping", None) is not None:
        save(data)


def clear_opening():
    data = load()
    if data.pop("pending", None) is not None:
        save(data)


def check_after_start():
    """Run once when Kodi (and the service) starts. Returns
    (crashed_channel_name, pause_switched_off, was_stopping) or
    (None, False, False)."""
    data = load()
    opening, stopping = data.pop("pending", None), data.pop("stopping", None)
    pending = opening or stopping
    if not pending or not pending.get("key"):
        return None, False, False
    blocked_map = data.setdefault("blocked", {})
    blocked_map[pending["key"]] = {
        "name": pending.get("name", ""),
        "at": time.time(),
        "while": "opening" if opening else "stopping",
    }
    off = bool(opening) or len(blocked_map) >= MAX_CHANNELS
    if off:
        data["all_off"] = True  # this TV only: the shared setting is left alone
    save(data)
    return pending.get("name") or pending["key"], off, not opening


def carry_over():
    """Channels noted before 1.4.5 were nearly all crashes while opening, on a
    TV that goes on crashing: switch off there too, once. True = done now."""
    data = load()
    if data.get("carried_over"):
        return False
    data["carried_over"] = True
    off = bool(data.get("blocked")) and not data.get("all_off")
    if off:
        data["all_off"] = True
    save(data)
    return off


def reset():
    data = load()
    data.pop("blocked", None)
    data.pop("pending", None)
    data.pop("stopping", None)
    data.pop("all_off", None)
    save(data)
