# -*- coding: utf-8 -*-
"""ClearIPTV background service.

- Optionally starts the last watched channel when Kodi starts.
- Keeps watched status in step with other devices (if sharing is on).
- Spots channels that crash Kodi's FFmpeg Direct player (pause/rewind) and
  plays those without pause from then on.
"""
import json
import os

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

import timeshift_guard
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


def _timeshift_on():
    addon = xbmcaddon.Addon(ADDON_ID)
    if addon.getSetting("live_timeshift").lower() == "false":
        return False
    if xbmcgui.Window(10000).getProperty("cleariptv.timeshift.failed"):
        return False
    return bool(xbmc.getCondVisibility("System.AddonIsEnabled(inputstream.ffmpegdirect)"))


class GuardPlayer(xbmc.Player):
    """Notes a live channel while it opens; clears the note once the
    picture is up or playback stops."""

    def onPlayBackStarted(self):
        try:
            url = self.getPlayingFile()
        except RuntimeError:
            return
        if not timeshift_guard.is_live(url) or not _timeshift_on():
            return
        if timeshift_guard.blocked(url):
            return
        name = xbmcgui.Window(10000).getProperty("cleariptv.opening_name")
        timeshift_guard.mark_opening(url, name)

    def onAVStarted(self):
        timeshift_guard.clear_opening()

    def onPlayBackStopped(self):
        timeshift_guard.clear_opening()

    def onPlayBackEnded(self):
        timeshift_guard.clear_opening()

    def onPlayBackError(self):
        timeshift_guard.clear_opening()


def _check_last_crash():
    name, switched_off = timeshift_guard.check_after_start()
    if not name:
        return
    addon = xbmcaddon.Addon(ADDON_ID)
    xbmc.log(f"[ClearIPTV] Kodi closed while opening '{name}' with pause/rewind; that channel now plays without it", xbmc.LOGWARNING)
    if switched_off:
        addon.setSetting("live_timeshift", "false")
        msg = "Pause and rewind switched off: Kodi's FFmpeg Direct player kept crashing on this box"
    else:
        msg = f"{name} closed Kodi when paused TV was on. It will now play without pause/rewind."
    xbmcgui.Dialog().notification("ClearIPTV", msg, addon.getAddonInfo("icon"), 10000)


def run():
    monitor = xbmc.Monitor()
    try:
        _check_last_crash()
    except Exception as e:
        xbmc.log(f"[ClearIPTV] Crash check error: {e}", xbmc.LOGWARNING)
    player = GuardPlayer()  # noqa: F841 - keeps the callbacks alive
    _autoplay(monitor)
    while not monitor.waitForAbort(WATCHED_SYNC_EVERY):
        try:
            watched_sync.sync(xbmcaddon.Addon(ADDON_ID))
        except Exception as e:
            xbmc.log(f"[ClearIPTV] Service watched sync error: {e}", xbmc.LOGWARNING)


if __name__ == "__main__":
    run()
