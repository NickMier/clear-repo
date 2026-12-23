# -*- coding: utf-8 -*-
"""Runs the singing: announces the next singer, plays the song, keeps the QR code over it, tries another
version when a video won't play, and moves on."""
import json
import os
import random
import threading
import time

import xbmc
import xbmcgui

from . import youtube as yt
from .party import PartyError

FULLSCREEN = 12005
IDLE_AFTER = 60  # quiet seconds before the big QR code, when random songs are off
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

    def __init__(self, *args, entry=None, after="", qr="", seconds=10, wanted=None, last="", code=""):
        super().__init__(*args)
        self.entry, self.after, self.qr, self.seconds, self.wanted = entry, after, qr, seconds, wanted
        self.last, self.code = last, code
        self.answer = "play"
        self.closed = threading.Event()

    def onInit(self):
        self.getControl(10).setLabel(self.entry["singer"])
        self.getControl(11).setLabel(self.entry["title"])
        self.getControl(12).setLabel("After that: " + self.after if self.after else "")
        self.getControl(14).setLabel(self.last)
        self.getControl(21).setLabel("Code  [B]%s[/B]" % self.code)
        self.getControl(15).setLabel("It's a dare! Next up" if self.entry.get("dare") else "Next up")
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


class Idle(xbmcgui.WindowXMLDialog):
    """Nobody is singing: a big QR code and song ideas until somebody does something."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, qr="", name="", code="", ideas=(), wanted=None):
        super().__init__(*args)
        self.qr, self.name, self.code, self.ideas, self.wanted = qr, name, code, ideas, wanted
        self.closed = threading.Event()

    def onInit(self):
        self.getControl(20).setImage(self.qr)
        self.getControl(21).setLabel(self.name)
        self.getControl(22).setLabel("Party code  [B]%s[/B]" % self.code)
        threading.Thread(target=self._turn, daemon=True).start()

    def _turn(self):
        ticks = 0
        while not self.closed.is_set() and self.wanted():
            if ticks % 16 == 0:
                for control, (song, artist) in zip((31, 33, 35), random.sample(self.ideas, 3)):
                    self.getControl(control).setLabel(song)
                    self.getControl(control + 1).setLabel(artist)
            ticks += 1
            self.closed.wait(0.5)
        self.leave()

    def leave(self):
        if not self.closed.is_set():
            self.closed.set()
            self.close()

    def onAction(self, action):
        if action.getId() not in (0, 107):  # 107: the mouse moved
            self.leave()


class Floating:
    """Claps and hearts from the phones, rising up the right-hand side of the song."""

    LASTS = 3.2

    def __init__(self, media):
        self.media, self.window, self.up = media, None, []  # [(when it goes, control)]

    def show(self, party):
        if not xbmc.getCondVisibility("Window.IsActive(fullscreenvideo)"):
            party.reactions.clear()
            return
        now = time.time()
        gone = [c for when, c in self.up if when <= now]
        if gone:
            self._take_away(gone)
            self.up = [u for u in self.up if u[0] > now]
        new = []
        while party.reactions and len(self.up) + len(new) < 14:
            what = party.reactions.popleft()
            window = self.window = self.window or xbmcgui.Window(FULLSCREEN)
            k = (window.getWidth() or 1920) / 1920.0
            size = random.choice((84, 100, 116))
            image = xbmcgui.ControlImage(int(random.randint(1560, 1890 - size) * k), int(980 * k), int(size * k),
                                         int(size * k), os.path.join(self.media, "react-%s.png" % what))
            rise, sway = int(-random.randint(500, 580) * k), int(random.randint(-50, 30) * k)
            new.append((image, [
                ("conditional", "effect=slide start=0,0 end=%d,%d time=3000 tween=sine easing=out condition=true"
                 % (sway, rise)),
                ("conditional", "effect=fade start=100 end=0 time=900 delay=2100 condition=true")]))
        if new:
            self.window.addControls([c for c, _a in new])
            for control, moves in new:
                control.setAnimations(moves)
                self.up.append((now + self.LASTS, control))

    def _take_away(self, controls):
        try:
            self.window.removeControls(controls)
        except RuntimeError:
            pass

    def hide(self):
        if self.up:
            self._take_away([c for _when, c in self.up])
        self.up, self.window = [], None


class Overlay:
    """The QR code in the top right corner of the video."""

    def __init__(self, qr, white, code):
        self.qr, self.white, self.code = qr, white, code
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

            back = xbmcgui.ControlImage(*box(1602, 36, 282, 362), self.white, 0, "D00B1026")
            code = xbmcgui.ControlImage(*box(1618, 52, 250, 250), self.qr)
            under = xbmcgui.ControlLabel(*box(1606, 304, 274, 44), "Code  [B]%s[/B]" % self.code, "font12", "FFFFC83D",
                                         alignment=6)
            self.label = xbmcgui.ControlLabel(*box(1606, 346, 274, 44), "", "font12", "FFFFFFFF", alignment=6)
            self.controls = [back, code, under, self.label]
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
        self.qr = self.white = self.code = ""
        self.ideas = list(ideas)  # searches for random songs
        self.bag = []  # shuffled ideas not used yet, so nothing repeats until all have had a go
        self.quiet_since = time.time()
        self.floating = None
        self.idle_details = {}  # name, code and ideas for the idle screen
        self.ready = None  # the next random song, looked up in the background: a singer must never wait for it
        self.looking = False
        self.look_after = 0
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
    def begin(self, qr, white, code):
        self.qr, self.white, self.code = qr, white, code
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def end(self):
        self.stopping.set()
        if self.playing:
            self.stop()
        if self.thread:
            self.thread.join(8)

    def _run(self):
        overlay = Overlay(self.qr, self.white, self.code)
        self.floating = Floating(os.path.dirname(self.white))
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
                elif self.party.options["random"] and not self.no_random and not self.party.held:
                    if not self.ready:
                        self._look_up()
                    elif not self.party.pending and time.time() - self.quiet_since > FILL_AFTER:
                        self._random(overlay)
                elif self.idle_details and not self.party.pending and time.time() - self.quiet_since > IDLE_AFTER:
                    self._idle()
            except Exception as exc:  # the party goes on
                log("song failed: %r" % exc, xbmc.LOGERROR)
                overlay.hide()
                self.floating.hide()
                self.playing = False
                self.party.finished(False)
                self.party.fill(None)
                self.quiet_since = time.time()

    def surprise(self):
        """A karaoke version of a song nobody asked for, or None."""
        if not self.bag:
            bag = self.ideas + ["" for _ in self.party.favourites[:10]]
            random.shuffle(bag)
            self.bag = bag
        idea = self.bag.pop() if self.bag else ""
        if not idea:
            return random.choice(self.party.favourites) if self.party.favourites else None
        try:
            found = self.youtube.search(idea)
        except Exception as exc:
            log("no random song: %r" % exc)
            return None
        return next((s for s in found if len(yt.words(s["title"]) & yt.words(idea)) >= 2), None)

    def dare(self):
        """Somebody here gets a song they didn't choose. Returns what was added."""
        singer = self.party.to_dare()
        song = self.surprise() or self.surprise()
        if not song:
            raise PartyError("Couldn't find a song for the dare. Try again.")
        self.party.add(song, singer, "tv", host=True, dare=True)
        return singer, song

    def _look_up(self):
        if self.looking or time.time() < self.look_after:
            return

        def look():
            try:
                self.ready = self.surprise()
                if not self.ready:
                    self.look_after = time.time() + 15
            finally:
                self.looking = False

        self.looking = True
        threading.Thread(target=look, daemon=True).start()

    def _random(self, overlay):
        song, self.ready = self.ready, None
        if self.party.queue or self.user_busy() or self.stopping.is_set():
            return
        self.skipping = False
        self.party.fill({"id": "", "v": song["v"], "title": song["title"], "channel": song.get("channel", ""),
                         "singer": "Random song", "owner": ""})
        how = "failed"
        try:
            self._look_up()  # the one after this
            how = self._play(self.party.filler, overlay, give_way=True)
        finally:
            overlay.hide()
            self.floating.hide()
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
            self.floating.hide()
            self.playing = False
        self.party.finished(how != "failed" and self.sang_enough)
        if how == "stopped" and not self.skipping and not self.stopping.is_set():
            self.party.hold(True)  # Stop on the remote: leave the TV alone until someone carries on

    def _idle(self):
        window = Idle("ClearKaraokeIdle.xml", self.path, "Default", "1080i", qr=self.qr, wanted=lambda: not (
            self.stopping.is_set() or self.party.queue or self.party.pending or self.isPlaying()), **self.idle_details)
        window.doModal()
        window.closed.set()
        del window
        self.quiet_since = time.time()

    def _announce(self, entry):
        last = ""
        with self.party.lock:
            after = self.party.queue[0] if self.party.queue else None
            on = self.party.vote_on
            if on and self.party.options["votes"]:
                stars, votes = self.party.result(on["id"])
                if votes:
                    last = "%s scored %g out of 5 from %d vote%s" % (on["singer"], stars, votes, "" if votes == 1 else "s")
        window = NextUp("ClearKaraokeNext.xml", self.path, "Default", "1080i", entry=entry, qr=self.qr, last=last, code=self.code,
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
            if not self.sang_enough and time.time() - began > 45:
                self.sang_enough = True
                if not give_way:
                    self.party.open_vote(entry)
            self.floating.show(self.party)
            if self.options["overlay"]:
                with self.party.lock:
                    after = self.party.queue[0]["singer"] if self.party.queue else ""
                overlay.show("Next: " + after if after else "Scan to sing")
            xbmc.sleep(200)
        self.sang_enough = self.sang_enough or self.event == "ended"
        return "ended" if self.event == "ended" else "stopped"
