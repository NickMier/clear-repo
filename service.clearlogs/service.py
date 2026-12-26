# -*- coding: utf-8 -*-
import os
import sys
import time

import xbmc
import xbmcgui

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "lib"))
import analyse  # noqa: E402
import logs  # noqa: E402

RETRY = 300


class Watcher(xbmc.Player):
    """Notes what is on, so a crash can be tied to it. Written straight to
    disk: Kodi may be gone a moment later."""

    now = {}

    def _save(self):
        try:
            logs.write_json(logs.profile("playing.json"), self.now)
        except OSError:
            pass

    def onAVStarted(self):
        try:
            name = self.getVideoInfoTag().getTitle() if self.isPlayingVideo() else ""
            name = name or xbmc.getInfoLabel("Player.Title")
        except RuntimeError:
            return
        self.now = {"at": time.time(), "name": name}
        self._save()

    def _over(self):
        if self.now and not self.now.get("stopped"):
            self.now["stopped"] = time.time()
            self._save()

    onPlayBackStopped = onPlayBackEnded = onPlayBackError = _over


def tell(text, ms=10000):
    xbmcgui.Dialog().notification("ClearLogs", text, logs.addon().getAddonInfo("icon"), ms)


def check_players():
    major = logs.kodi_major()
    bad = analyse.wrong_players(logs.box_details()["addons"], major)
    path = logs.profile("told.json")
    key = " ".join("%s %s" % b for b in bad)
    if bad and logs.read_json(path, {}).get("players") != key:
        tell("%s %s is not made for Kodi %d and may crash it" % (bad[0][0], bad[0][1], major))
    logs.write_json(path, {"players": key})


def run():
    monitor = xbmc.Monitor()
    if logs.addon().getSetting("enabled").lower() == "false":
        return
    new = None
    try:
        new = logs.collect()      # first: before anything here can overwrite playing.json
    except Exception as e:  # noqa: BLE001
        logs.log("Couldn't save the last session: %r" % e, xbmc.LOGERROR)
    player = Watcher()  # noqa: F841 - keeps the callbacks alive
    if monitor.waitForAbort(15):  # network, and the home screen for the messages
        return
    if new and new["kind"] == "crash" and logs.addon().getSetting("notify").lower() != "false":
        tell("Kodi crashed last time. The report is saved.")
    try:
        check_players()
    except Exception as e:  # noqa: BLE001
        logs.log("Version check failed: %r" % e, xbmc.LOGWARNING)
    shared = False
    while not monitor.abortRequested():
        if not shared or logs.waiting():
            shared = not logs.share()
            if shared:
                logs.log("Logs shared")
        if monitor.waitForAbort(RETRY):
            return


if __name__ == "__main__":
    run()
