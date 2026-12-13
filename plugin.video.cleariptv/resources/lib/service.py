# -*- coding: utf-8 -*-
"""ClearIPTV background service.

- Optionally starts the last watched channel when Kodi starts.
- Keeps watched status in step with other devices (if sharing is on).
"""
import json
import os

import xbmc
import xbmcaddon
import xbmcvfs

import watched_sync

ADDON_ID = "plugin.video.cleariptv"
WATCHED_SYNC_EVERY = 300  # seconds


def _last_channels(addon):
    path = os.path.join(xbmcvfs.translatePath(addon.getAddonInfo("profile")), "last_channels.json")
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _autoplay(monitor):
    addon = xbmcaddon.Addon(ADDON_ID)
    if addon.getSetting("autoplay_last_channel").lower() != "true":
        return
    # Give Kodi (and its network) a moment to finish starting
    if monitor.waitForAbort(8):
        return
    if xbmc.Player().isPlaying():
        return
    last = _last_channels(addon)
    if last and last[0].get("plugin_url"):
        xbmc.log(f"[ClearIPTV] Auto-playing last channel: {last[0].get('name', '')}", xbmc.LOGINFO)
        xbmc.executebuiltin(f"PlayMedia({last[0]['plugin_url']})")


def run():
    monitor = xbmc.Monitor()
    _autoplay(monitor)
    while not monitor.waitForAbort(WATCHED_SYNC_EVERY):
        try:
            watched_sync.sync(xbmcaddon.Addon(ADDON_ID))
        except Exception as e:
            xbmc.log(f"[ClearIPTV] Service watched sync error: {e}", xbmc.LOGWARNING)


if __name__ == "__main__":
    run()
