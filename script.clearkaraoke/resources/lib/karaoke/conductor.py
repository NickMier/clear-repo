# -*- coding: utf-8 -*-
"""Runs the singing: announces the next singer, plays the song, keeps the QR code over it, tries another
version when a video won't play, and moves on."""
import json
import random
import threading
import time

import xbmc
import xbmcgui

from . import youtube as yt

FULLSCREEN = 12005
FILL_AFTER = 30  # quiet seconds before a random song
START_WAIT = 45  # seconds for a video to start before trying another
BACK = (9, 10, 92)


def log(message, level=xbmc.LOGINFO):
    xbmc.log("[ClearKaraoke] %s" % message, level)


def rpc(method, **params):
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}))).get("result")
    except ValueError:
        return None


class NextUp(xbmcgui.WindowXMLDialog):
    """'Next up: Ava'. Closes itself when the countdown ends."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, entry=None, after="", qr="", seconds=10, wanted=None):
        super().__init__(*args)
        self.entry, self.after, self.qr, self.seconds, self.wanted = entry, after, qr, seconds, wanted
        self.answer = "play"
        self.closed = threading.Event()

    def onInit(self):
        self.getControl(10).setLabel(self.entry["singer"])
        self.getControl(11).setLabel(self.entry["title"])
        self.getControl(12).setLabel("After that: " + self.after if self.after else "")
        self.getControl(20).setImage(self.qr)
        self.setFocusId(30)
        threading.Thread(target=self._count, daemon=True).start()

    def _count(self):
        end = time.time() + self.seconds
        while not self.closed.is_set() and self.wanted() and time.time() < end:
            left = int(end - time.time() + 0.99)
            self.getControl(13).setLabel("Starting in %d" % left)
            self.closed.wait(0.25)
        self.finish()

    def finish(self, answer=None):
        if not self.closed.is_set():
            self.answer = answer or self.answer
            self.closed.set()
            self.close()

    def onClick(self, control_id):
        self.finish({30: "play", 31: "hold", 32: "skip"}.get(control_id))

    def onAction(self, action):
        if action.getId() in BACK:
            self.finish("hold")


class Overlay:
    """The QR code in the top right corner of the video."""

    def __init__(self, qr, white):
        self.qr, self.white = qr, white
        self.controls, self.label, self.text = [], None, None
        self.window = None  # kept: only the object that added the controls can take them away

    def show(self, text):
        if not xbmc.getCondVisibility("Window.IsActive(fullscreenvideo)"):
            return
        if not self.controls:
            self.window = window = xbmcgui.Window(FULLSCREEN)
            k = (window.getWidth() or 1920) / 1920.0  # the skin's own size, 1280 wide in some

            def box(x, y, w, h):
                return int(x * k), int(y * k), int(w * k), int(h * k)

            back = xbmcgui.ControlImage(*box(1602, 36, 282, 318), self.white, 0, "D00B1026")
            code = xbmcgui.ControlImage(*box(1618, 52, 250, 250), self.qr)
            self.label = xbmcgui.ControlLabel(*box(1606, 306, 274, 44), "", "font12", "FFFFFFFF", alignment=6)
            self.controls = [back, code, self.label]
            window.addControls(self.controls)
            self.text = None
        if text != self.text:
            self.text = text
            self.label.setLabel(text)

    def hide(self):
        if self.controls:
            try:
                self.window.removeControls(self.controls)
            except RuntimeError:
                pass
            self.controls, self.label, self.window = [], None, None


class Conductor(xbmc.Player):
    def __init__(self, party, youtube, addon_path, options, ideas=()):
        super().__init__()
        self.party, self.youtube, self.path, self.options = party, youtube, addon_path, options
        self.qr = self.white = ""
        self.ideas = list(ideas)  # searches for random songs
        self.bag = []  # shuffled ideas not used yet, so nothing repeats until all have had a go
        self.quiet_since = time.time()
        self.no_random = False  # Stop was pressed on a random song: none until someone has sung
        self.user_busy = lambda: False  # someone is choosing a song on the TV
        self.stopping = threading.Event()
        self.event = None  # started / ended / stopped / error
        self.playing = False  # our song is on
        self.skipping = False
        self.is_paused = False
        self.thread = None

    # -- Kodi tells us ----------------------------------------------------
    def onAVStarted(self):
        self.is_paused = False
        self.event = "started"

    def onPlayBackEnded(self):
        self.event = "ended"

    def onPlayBackStopped(self):
        self.event = "stopped"

    def onPlayBackError(self):
        self.event = "error"

    def onPlayBackPaused(self):
        self.is_paused = True

    def onPlayBackResumed(self):
        self.is_paused = False

    # -- the host asks ----------------------------------------------------
    def paused(self):
        return self.playing and self.is_paused

    def skip(self):
        if self.party.current or self.party.filler:
            self.skipping = True
            if self.playing:
                self.stop()

    def pause(self):
        if self.playing:
            super().pause()

    def restart(self):
        if self.playing:
            self.seekTime(0)

    def carry_on(self):
        self.party.hold(False)

    def random_on(self):
        self.no_random = False
        self.quiet_since = 0
        self.party.hold(False)

    def touched(self):
        """Someone is using the remote: not a quiet moment."""
        self.quiet_since = max(self.quiet_since, time.time())

    def louder(self):
        rpc("Application.SetVolume", volume="increment")

    def quieter(self):
        rpc("Application.SetVolume", volume="decrement")

    # -- the evening ------------------------------------------------------
    def begin(self, qr, white):
        self.qr, self.white = qr, white
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def end(self):
        self.stopping.set()
        if self.playing:
            self.stop()
        if self.thread:
            self.thread.join(8)

    def _run(self):
        overlay = Overlay(self.qr, self.white)
        while not self.stopping.wait(0.4):
            try:
                if self.user_busy() or self.isPlaying():
                    self.touched()
                    continue
                if self.party.queue:
                    if not self.party.held:
                        self._one(overlay)
                        self.no_random = False
                        self.quiet_since = time.time()
                elif (self.party.options["random"] and not self.no_random and not self.party.held and not self.party.pending
                      and time.time() - self.quiet_since > FILL_AFTER):
                    self._random(overlay)
            except Exception as exc:  # the party goes on
                log("song failed: %r" % exc, xbmc.LOGERROR)
                overlay.hide()
                self.playing = False
                self.party.finished(False)
                self.party.fill(None)
                self.quiet_since = time.time()

    def _random(self, overlay):
        if not self.bag:
            self.bag = self.ideas + ["" for _ in self.party.favourites[:10]]
            random.shuffle(self.bag)
        idea = self.bag.pop() if self.bag else ""
        song = None
        if idea:
            try:
                found = self.youtube.search(idea)
            except Exception as exc:
                log("no random song: %r" % exc)
                found = []
            song = next((s for s in found if len(yt.words(s["title"]) & yt.words(idea)) >= 2), None)
        elif self.party.favourites:
            song = random.choice(self.party.favourites)
        if not song:
            self.quiet_since = time.time() - FILL_AFTER / 2  # try another in a little while
            return
        if self.party.queue or self.user_busy() or self.stopping.is_set():
            return
        self.skipping = False
        self.party.fill({"id": "", "v": song["v"], "title": song["title"], "channel": song.get("channel", ""),
                         "singer": "Random song", "owner": ""})
        how = "failed"
        try:
            how = self._play(self.party.filler, overlay, give_way=True)
        finally:
            overlay.hide()
            self.playing = False
            self.party.fill(None)
        if how == "stopped" and not self.skipping:
            self.no_random = True
            self.party.fill(None)
        # after a finished or skipped one the next follows quickly
        self.quiet_since = time.time() - (FILL_AFTER - 4)

    def _one(self, overlay):
        entry = self.party.take_next()
        if not entry:
            return
        self.skipping = False
        answer = self._announce(entry)
        if self.stopping.is_set():
            return
        if answer == "hold":
            self.party.put_back()
            self.party.hold(True)
            return
        if answer == "skip" or self.skipping:
            self.party.finished(False)
            return
        try:
            how = self._play(entry, overlay)
        finally:
            overlay.hide()
            self.playing = False
        self.party.finished(how != "failed" and self.sang_enough)
        if how == "stopped" and not self.skipping and not self.stopping.is_set():
            self.party.hold(True)  # Stop on the remote: leave the TV alone until someone carries on

    def _announce(self, entry):
        with self.party.lock:
            after = self.party.queue[0] if self.party.queue else None
        window = NextUp("ClearKaraokeNext.xml", self.path, "Default", "1080i", entry=entry, qr=self.qr,
                        after="%s - %s" % (after["singer"], after["title"]) if after else "",
                        seconds=self.options["countdown"],
                        wanted=lambda: not self.skipping and not self.stopping.is_set())
        window.doModal()
        answer = window.answer
        window.closed.set()
        del window
        return answer

    def _at(self):
        """Seconds into the video, 0 when nothing is on."""
        try:
            return self.getTime() if self.isPlayingVideo() else 0
        except RuntimeError:
            return 0

    def _start(self, video_id):
        """True once the picture is up."""
        self.event = None
        xbmc.executebuiltin("PlayMedia(%s,noresume)" % yt.play_url(video_id))
        began, idle_since = time.time(), None
        while time.time() - began < START_WAIT and not self.stopping.is_set() and not self.skipping:
            if self.event == "started" or self._at() > 0.5:  # Kodi's news waits while a menu is open on the TV
                return True
            if self.event in ("error", "stopped", "ended"):
                return False
            # A video YouTube won't hand over never reaches the player: Kodi just goes quiet again
            waiting = self.isPlaying() or xbmc.getCondVisibility(
                "Window.IsActive(busydialog) | Window.IsActive(busydialognocancel)")
            idle_since = None if waiting else idle_since or time.time()
            if time.time() - began > 12 and idle_since and time.time() - idle_since > 6:
                return False
            xbmc.sleep(150)
        return False

    def _play(self, entry, overlay, give_way=False):
        """give_way: stop as soon as somebody wants to sing."""
        self.sang_enough = False
        tried, song = [], entry
        while True:
            tried.append(song["v"])
            if self._start(song["v"]):
                break
            if self.isPlaying():
                self.stop()
            if self.stopping.is_set() or self.skipping:
                return "stopped"
            xbmc.executebuiltin("Dialog.Close(okdialog,true)")
            other = None
            if len(tried) < 3:
                try:
                    other = self.youtube.another(entry, tried)
                except Exception as exc:
                    log("no other version: %r" % exc)
            if not other:
                log("couldn't play %s" % entry["title"], xbmc.LOGWARNING)
                xbmcgui.Dialog().notification("ClearKaraoke", "Couldn't play %s. Moving on." % entry["title"],
                                              xbmcgui.NOTIFICATION_WARNING, 5000)
                return "failed"
            song = other
            xbmcgui.Dialog().notification("ClearKaraoke", "Trying another version", xbmcgui.NOTIFICATION_INFO, 3000)
        # Remember the version that worked
        entry["v"], entry["channel"] = song["v"], song.get("channel", "")
        self.playing, self.event = True, None
        if not xbmc.getCondVisibility("Window.IsActive(fullscreenvideo)"):
            xbmc.executebuiltin("ActivateWindow(fullscreenvideo)")
        began, near_end, gone = time.time(), False, None
        while not self.stopping.is_set():
            if self.event in ("ended", "stopped", "error"):
                break
            if give_way and self.party.queue and not self.party.held and not self.user_busy():
                self.stop()
                return "gave way"
            if self.isPlaying():
                gone = None
                try:
                    total, at = self.getTotalTime(), self.getTime()
                    near_end = total > 20 and total - at < 6
                    if total > 20 and at > total + 3:  # Kodi can sit on the last picture for ever
                        self.stop()
                        self.event = "ended"
                        break
                except RuntimeError:
                    pass
            else:  # give Kodi a moment to say how it ended, then judge by how far it got
                gone = gone or time.time()
                if time.time() - gone > 2:
                    self.event = "ended" if near_end else "stopped"
                    break
            self.sang_enough = self.sang_enough or time.time() - began > 45
            if self.options["overlay"]:
                with self.party.lock:
                    after = self.party.queue[0]["singer"] if self.party.queue else ""
                overlay.show("Next: " + after if after else "Scan to sing")
            xbmc.sleep(300)
        self.sang_enough = self.sang_enough or self.event == "ended"
        return "ended" if self.event == "ended" else "stopped"
