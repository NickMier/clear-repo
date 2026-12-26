# -*- coding: utf-8 -*-
"""ClearIPTV background service.

- Optionally starts the last watched channel when Kodi starts.
- Keeps watched status in step with other devices (if sharing is on).
- Keeps FFmpeg Direct loaded, because Kodi can crash after unloading it.
- Spots channels that crash Kodi's FFmpeg Direct player (pause/rewind) and
  plays those without pause from then on.
- Channel up / down buttons change channel while watching live TV.
- Asks when a programme you set a reminder for is starting.
"""
import json
import os
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

import keep_player
import reminders
import timeshift_guard
import watched_sync

ADDON_ID = "plugin.video.cleariptv"
WATCHED_SYNC_EVERY = 300  # seconds
STOP_WATCH = 10  # seconds after a stop in which a crash is blamed on it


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
    if timeshift_guard.load().get("all_off"):
        return False
    if xbmcgui.Window(10000).getProperty("cleariptv.timeshift.failed"):
        return False
    return bool(xbmc.getCondVisibility("System.AddonIsEnabled(inputstream.ffmpegdirect)"))


def _keep_player():
    try:
        if keep_player.keep():
            xbmc.log("[ClearIPTV] FFmpeg Direct stays loaded, so that stopping can't crash Kodi", xbmc.LOGINFO)
    except Exception as e:
        xbmc.log(f"[ClearIPTV] Couldn't keep FFmpeg Direct loaded: {e}", xbmc.LOGWARNING)


class GuardPlayer(xbmc.Player):
    """Notes a live channel while it opens; clears the note once the
    picture is up. Notes it again when it stops, until Kodi has survived the
    next few seconds."""

    def __init__(self):
        super().__init__()
        self.live = None  # (address, name) while playing with pause/rewind
        self.stopped_at = 0

    def onPlayBackStarted(self):
        _keep_player()  # Kodi's own TV guide uses the same player
        self.live = None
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
        self.stopped_at = 0
        self.live = (url, name)

    def onAVStarted(self):
        timeshift_guard.clear_opening()

    def _over(self):
        _keep_player()  # a channel stopped while opening
        if self.live:
            timeshift_guard.mark_stopping(*self.live)
            self.live, self.stopped_at = None, time.monotonic()
        else:
            timeshift_guard.clear_opening()

    def onPlayBackStopped(self):
        self._over()

    def onPlayBackEnded(self):
        self._over()

    def onPlayBackError(self):
        self._over()

    def settle(self, now=False):
        """Kodi came through the stop: forget the note."""
        if self.stopped_at and (now or time.monotonic() - self.stopped_at >= STOP_WATCH):
            self.stopped_at = 0
            timeshift_guard.clear_stopping()


def _check_last_crash():
    name, switched_off, stopping = timeshift_guard.check_after_start()
    if not name:
        return
    addon = xbmcaddon.Addon(ADDON_ID)
    xbmc.log(f"[ClearIPTV] Kodi closed {'just after stopping' if stopping else 'while opening'} '{name}' with pause/rewind; that channel now plays without it", xbmc.LOGWARNING)
    if switched_off:
        data = timeshift_guard.load()
        data["all_off"] = True  # this TV only: the shared setting is left alone
        timeshift_guard.save(data)
        msg = "Pause and rewind switched off: Kodi's FFmpeg Direct player kept crashing on this box"
    elif stopping:
        msg = f"Kodi closed just after you stopped {name}. It will now play without pause/rewind."
    else:
        msg = f"{name} closed Kodi when paused TV was on. It will now play without pause/rewind."
    xbmcgui.Dialog().notification("ClearIPTV", msg, addon.getAddonInfo("icon"), 10000)


KEYMAP = "special://profile/keymaps/cleariptv_zap.xml"
_ZAP = "RunPlugin(plugin://plugin.video.cleariptv/?mode=zap&amp;dir={})"
KEYMAP_XML = f"""<?xml version="1.0" encoding="UTF-8"?>
<!-- ClearIPTV: channel up / down change channel while watching live TV.
     For films and anything else they keep their usual next / previous meaning.
     Switch off in ClearIPTV settings > Live TV. -->
<keymap>
  <FullscreenVideo>
    <keyboard>
      <pageup>{_ZAP.format("next")}</pageup>
      <pagedown>{_ZAP.format("prev")}</pagedown>
    </keyboard>
    <remote>
      <channelplus>{_ZAP.format("next")}</channelplus>
      <channelminus>{_ZAP.format("prev")}</channelminus>
      <pageplus>{_ZAP.format("next")}</pageplus>
      <pageminus>{_ZAP.format("prev")}</pageminus>
    </remote>
  </FullscreenVideo>
</keymap>
"""


def _apply_keymap():
    addon = xbmcaddon.Addon(ADDON_ID)
    want = addon.getSetting("zap_buttons").lower() != "false"
    path = xbmcvfs.translatePath(KEYMAP)
    have = os.path.exists(path)
    current = ""
    if have:
        try:
            with open(path, "r", encoding="utf-8") as f:
                current = f.read()
        except OSError:
            current = ""
    if want and current != KEYMAP_XML:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(KEYMAP_XML)
        xbmc.executebuiltin("Action(reloadkeymaps)")
    elif not want and have:
        os.remove(path)
        xbmc.executebuiltin("Action(reloadkeymaps)")


def _sync_dir(addon):
    folder = (addon.getSetting("sync_folder") or "").strip()
    if not folder:
        return ""
    if "://" in folder:
        return folder.rstrip("/") + "/cleariptv/"
    return os.path.join(folder, "cleariptv") + os.sep


def _check_reminders(with_shared):
    addon = xbmcaddon.Addon(ADDON_ID)
    profile = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
    store = reminders.Store(profile, _sync_dir(addon), xbmcvfs)
    for rid, r in reminders.due(store.load(with_shared=with_shared), store.fired()):
        store.mark_fired(rid)
        title, channel = r.get("title", ""), r.get("channel", "")
        if xbmcgui.Dialog().yesno(
            "ClearIPTV",
            f"{title} is starting on {channel}.[CR]Watch it now?",
            nolabel="Not now",
            yeslabel="Watch",
            autoclose=45000,
        ):
            play = dict(r.get("play") or {})
            if play.get("url"):
                from urllib.parse import urlencode

                play["mode"] = "play_stream"
                xbmc.executebuiltin(f"PlayMedia(plugin://{ADDON_ID}/?{urlencode(play)})")


def _adopt_folder_from_clearstream():
    """Sync folder set in ClearStream but not here: use the same one, so a
    new TV needs pointing at the sync folder only once."""
    addon = xbmcaddon.Addon(ADDON_ID)
    if (addon.getSetting("sync_folder") or "").strip():
        return
    try:
        other = (xbmcaddon.Addon("plugin.video.clearstream").getSetting("clearsync.folder") or "").strip()
    except Exception:
        return
    if other:
        addon.setSetting("sync_folder", other)
        xbmc.log("[ClearIPTV] Using the sync folder set in ClearStream", xbmc.LOGINFO)


class SettingsWatcher(xbmc.Monitor):
    def onSettingsChanged(self):
        try:
            _apply_keymap()
        except Exception as e:
            xbmc.log(f"[ClearIPTV] Keymap update error: {e}", xbmc.LOGWARNING)


def run():
    monitor = SettingsWatcher()
    try:
        _check_last_crash()
    except Exception as e:
        xbmc.log(f"[ClearIPTV] Crash check error: {e}", xbmc.LOGWARNING)
    try:
        _apply_keymap()
    except Exception as e:
        xbmc.log(f"[ClearIPTV] Keymap error: {e}", xbmc.LOGWARNING)
    player = GuardPlayer()
    _autoplay(monitor)
    tick, last_sync, last_shared, last_setup = 20, time.time(), 0, time.time() - 270
    next_tick = time.monotonic() + tick
    while not monitor.waitForAbort(2):
        player.settle()
        if time.monotonic() < next_tick:
            continue
        next_tick = time.monotonic() + tick
        now = time.time()
        try:
            _check_reminders(with_shared=now - last_shared > 300)
            if now - last_shared > 300:
                last_shared = now
        except Exception as e:
            xbmc.log(f"[ClearIPTV] Reminder check error: {e}", xbmc.LOGWARNING)
        try:
            _adopt_folder_from_clearstream()
        except Exception as e:
            xbmc.log(f"[ClearIPTV] Sync folder check error: {e}", xbmc.LOGWARNING)
        if now - last_setup >= 300 and not xbmc.Player().isPlaying():
            last_setup = now
            # Same setup on every TV (new TV takes it, changes go to the others)
            xbmc.executebuiltin(f"RunPlugin(plugin://{ADDON_ID}/?mode=sync_auto)")
        if now - last_sync >= WATCHED_SYNC_EVERY:
            last_sync = now
            try:
                watched_sync.sync(xbmcaddon.Addon(ADDON_ID))
            except Exception as e:
                xbmc.log(f"[ClearIPTV] Service watched sync error: {e}", xbmc.LOGWARNING)
    player.settle(now=True)  # Kodi is closing normally, not crashing


if __name__ == "__main__":
    run()
