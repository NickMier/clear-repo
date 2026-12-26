# -*- coding: utf-8 -*-
"""Runs the singing: announces the next singer, plays the song, keeps the QR code over it, tries another
version when a video won't play, and moves on."""
import json
import os
import random
import re
import threading
import time

import xbmc
import xbmcgui

from . import youtube as yt
from .crowd import LUCKY, together
from .evening import CLOSERS
from .party import PartyError
from .songs import christmas, christmas_time, years

FULLSCREEN = 12005
IDLE_AFTER = 60  # quiet seconds before the big QR code, when random songs are off
FILL_AFTER = 30  # quiet seconds before a random song
AFTER_SINGER = 12  # the same, straight after somebody has sung
TELL_AT = 25  # seconds before the end of a random song that its name comes up
TELL_FOR = 15
START_WAIT = 45  # seconds for a video to start before trying another
BACK = (9, 10, 92)
PLAY = (12, 68, 79, 229)  # pause, play and play/pause: remotes with one button send any of them


def log(message, level=xbmc.LOGINFO):
    xbmc.log("[ClearKaraoke] %s" % message, level)


def rpc(method, **params):
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}))).get("result")
    except ValueError:
        return None


def score_line(scores):
    return "[COLOR FFFF6B7A]Red  [B]%d[/B][/COLOR]        [COLOR FF6FB8FF]Blue  [B]%d[/B][/COLOR]" % (
        scores["red"], scores["blue"]) if scores else ""


ANSWER_WAIT = 20  # extra seconds for people asked to join in to say yes or no


class NextUp(xbmcgui.WindowXMLDialog):
    """'Next up: Ava'. Closes itself when the countdown ends."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, entry=None, after="", qr="", seconds=10, wanted=None, last="", code="", score="",
                 waiting=None, faces=None):
        super().__init__(*args)
        self.entry, self.after, self.qr, self.seconds, self.wanted = entry, after, qr, seconds, wanted
        self.last, self.code, self.score, self.waiting = last, code, score, waiting
        self.faces, self.shown = faces, None
        self.answer = "play"
        self.closed = threading.Event()

    def onInit(self):
        self.getControl(10).setLabel(self.entry["singer"])
        self.getControl(11).setLabel(self.entry["title"])
        self.getControl(12).setLabel("After that: " + self.after if self.after else "")
        self.getControl(14).setLabel(self.last)
        self.getControl(16).setLabel(self.score)
        self.getControl(21).setLabel("Code  [B]%s[/B]" % self.code)
        self.getControl(15).setLabel("The last song of the night" if self.entry.get("final") else
                                 "It's a dare! Next up" if self.entry.get("dare") else "Next up")
        self.getControl(20).setImage(self.qr)
        self.setFocusId(30)
        threading.Thread(target=self._count, daemon=True).start()

    def _count(self):
        end = time.time() + self.seconds
        while not self.closed.is_set() and self.wanted():
            names, left = self.waiting(), int(end - time.time() + 0.99)
            if left <= -ANSWER_WAIT or left <= 0 and not names:
                break
            faces = self.faces()
            if faces != self.shown:
                self.shown = faces
                for control in range(4):
                    self.getControl(41 + control).setImage(faces[control] if control < len(faces) else "", False)
            self.getControl(10).setLabel(self.entry["singer"])
            self.getControl(13).setLabel("Starting in %d" % left if left > 0 else "Waiting for %s to say yes" % together(names))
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
        elif action.getId() in PLAY:
            self.start_now()

    def start_now(self):
        self.finish("play")


class Idle(xbmcgui.WindowXMLDialog):
    """Nobody is singing: a big QR code and song ideas until somebody does something."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, qr="", name="", code="", ideas=(), wanted=None, wall=None):
        super().__init__(*args)
        self.wall = wall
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
                wall = self.wall()
                selfies = bool(wall) and ticks % 32 == 0  # ideas and selfies take turns
                if selfies:
                    for control, (name, picture) in enumerate(random.sample(wall, min(6, len(wall)))):
                        self.getControl(51 + control).setImage(picture, False)
                        self.getControl(61 + control).setLabel(name)
                    for control in range(len(wall), 6):
                        self.getControl(51 + control).setImage("")
                        self.getControl(61 + control).setLabel("")
                self.setProperty("selfies", "1" if selfies else "")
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
    """What the crowd does, over the song: claps and hearts rising up the right-hand side, the crowd meter along
    the edge, and confetti."""

    LASTS = 3.2

    def __init__(self, media):
        self.media, self.window, self.up = media, None, []  # [(when it goes, control)]
        self.bar = None  # the crowd meter: (its background, its filling)
        self.banner, self.free_at = [], 0  # what is at the top now, and when the next can come

    def _k(self):
        self.window = self.window or xbmcgui.Window(FULLSCREEN)
        return (self.window.getWidth() or 1920) / 1920.0

    def _image(self, x, y, w, h, name, colour=""):
        k = self._k()
        return xbmcgui.ControlImage(int(x * k), int(y * k), int(w * k), int(h * k), os.path.join(self.media, name), 0,
                                    colour)

    def _add(self, controls, lasts):
        """controls: [(control, animations)]"""
        self._k()
        self.window.addControls([c for c, _a in controls])
        for control, moves in controls:
            if moves:
                control.setAnimations(moves)
            self.up.append((time.time() + lasts, control))

    def _big(self, what, text):
        k = self._k()
        fall = "effect=slide start=0,0 end=0,%d time=%d tween=linear condition=true"
        fade = ("conditional", "effect=fade start=100 end=0 time=700 delay=%d condition=true")
        shown = []
        if what in ("crowd", "gold"):
            name = "confetti" if what == "crowd" else "gold"
            if what == "gold":
                shown.append((self._image(0, 0, 1920, 1080, "clear_white.png", "B0FFC83D"),
                              [("conditional", "effect=fade start=100 end=0 time=1400 condition=true")]))
            for n, (top, ms) in enumerate(((-1080, 3600), (-1500, 4600))):
                shown.append((self._image(0, top, 1920, 1080, "%s-%d.png" % (name, n + 1)),
                              [("conditional", fall % (int(2700 * k), ms))]))
        long = 8 if what == "note" else 5
        out = (fade[0], fade[1] % (long * 1000 - 800))
        panel = self._image(260, 36, 1240, 110, "clear_white.png", "E00B1026")
        label = xbmcgui.ControlLabel(int(270 * k), int(36 * k), int(1220 * k), int(110 * k), text, "font13", "FFFFC83D",
                                     alignment=6)
        if shown:
            self._add(shown, long)
        self._put_up([(panel, [out]), (label, [out])], long)

    def _put_up(self, shown, lasts):
        """At the top of the picture, instead of what is there."""
        old = [c for _when, c in self.up if any(c is b for b in self.banner)]
        if old:
            self._take_away(old)
            self.up = [u for u in self.up if not any(u[1] is c for c in old)]
        self._add(shown, lasts)
        self.banner, self.free_at = [c for c, _moves in shown], time.time() + lasts + 0.3

    def _from_phone(self, kind, name, text, picture):
        """A shout-out or a new selfie slides in at the top."""
        k = self._k()
        lasts = 7 if kind == "shout" else 6
        moves = [("conditional", "effect=slide start=0,%d end=0,0 time=500 tween=back easing=out condition=true"
                  % int(-460 * k)), ("conditional", "effect=fade start=100 end=0 time=600 delay=%d condition=true"
                                     % (lasts * 1000 - 700))]
        if kind == "photo":
            shown = [self._image(60, 36, 330, 384, "clear_white.png", "F0FFFFFF"), self._image(75, 51, 300, 300, picture),
                     self._label(75, 348, 300, 62, name, "FF0B1026", 6)]
        else:
            left = 410 if picture else 290
            shown = [self._image(260, 36, 1240, 130, "clear_white.png", "E80B1026")]
            if picture:
                shown.append(self._image(268, 44, 114, 114, picture))
            shown += [self._label(left, 40, 1480 - left, 50, name, "FFFFC83D", 4, "font12"),
                      self._label(left, 88, 1480 - left, 70, text, "FFFFFFFF", 4)]
        self._put_up([(c, moves) for c in shown], lasts)

    def card(self, small, large, under, lasts):
        """Bottom left, like the music channels: what the random song is, or that it can be guessed."""
        k = self._k()
        moves = [("conditional", "effect=slide start=%d,0 end=0,0 time=600 tween=cubic easing=out condition=true"
                  % int(-1100 * k)), ("conditional", "effect=fade start=100 end=0 time=600 delay=%d condition=true"
                                      % (lasts * 1000 - 700))]
        high = 176 if under else 126
        top = 1000 - high
        shown = [self._image(60, top, 1000, high, "clear_white.png", "E00B1026"),
                 self._image(60, top, 8, high, "clear_white.png", "FFFFC83D"),
                 self._label(96, top + 12, 940, 44, small, "FFFFC83D", 4, "font12"),
                 self._label(96, top + 56, 940, 60, "[B]%s[/B]" % large, "FFFFFFFF", 4)]
        if under:
            shown.append(self._label(96, top + 116, 940, 48, under, "FFD0D6F0", 4, "font12"))
        self._add([(c, moves) for c in shown], lasts)

    def _label(self, x, y, w, h, text, colour, alignment, font="font13"):
        k = self._k()
        return xbmcgui.ControlLabel(int(x * k), int(y * k), int(w * k), int(h * k), text, font, colour,
                                    alignment=alignment)

    def _meter(self, level):
        k = self._k()
        if level < 0.02:
            if self.bar:
                self._take_away(self.bar)
                self.bar = None
            return
        if not self.bar:
            self.bar = [self._image(1898, 60, 14, 960, "clear_white.png", "800B1026"),
                        self._image(1898, 1010, 14, 10, "clear_white.png", "FFFFC83D")]
            self.window.addControls(self.bar)
        high = max(10, int(960 * level))
        self.bar[1].setHeight(int(high * k))
        self.bar[1].setPosition(int(1898 * k), int((1020 - high) * k))

    def show(self, party):
        if not xbmc.getCondVisibility("Window.IsActive(fullscreenvideo)"):
            party.reactions.clear()
            self.bar = None if not self.window else self.bar
            return
        now = time.time()
        gone = [c for when, c in self.up if when <= now]
        if gone:
            self._take_away(gone)
            self.up = [u for u in self.up if u[0] > now]
        while party.shows and (party.shows[0][0] != "note" or now >= self.free_at):
            self._big(*party.shows.popleft())
            now = time.time()
        if now >= self.free_at:
            item = party.next_shout()
            if item:
                self._from_phone(*item)
        with party.lock:
            self._meter(party.level() if party.options["meter"] and party.current else 0)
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
            self._add(new, self.LASTS)

    def _take_away(self, controls):
        try:
            self.window.removeControls(controls)
        except RuntimeError:
            pass

    def hide(self):
        if self.up:
            self._take_away([c for _when, c in self.up])
        if self.bar:
            self._take_away(self.bar)
        self.up, self.window, self.bar, self.banner, self.free_at = [], None, None, [], 0


class Wheel(xbmcgui.WindowXMLDialog):
    """The wheel of doom picks how the next song is sung."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, singer="", place=0, challenge="", wanted=None, sound=None):
        super().__init__(*args)
        self.sound = sound
        self.singer, self.place, self.challenge, self.wanted = singer, place, challenge, wanted
        self.closed = threading.Event()

    def onInit(self):
        self.getControl(10).setLabel(self.singer)
        self.getControl(12).setLabel("Round and round it goes...")
        # Kodi turns pictures anticlockwise, which brings places further round the wheel to the top
        turn = 360 * 5 + self.place * 45 + random.randint(-15, 15)
        self.getControl(40).setAnimations([(
            "conditional", "effect=rotate start=0 end=%d center=560,560 time=4500 tween=cubic easing=out condition=true"
            % turn)])
        self.sound("wheel")
        threading.Thread(target=self._show, daemon=True).start()

    def _show(self):
        for wait in (4.7, 5):
            end = time.time() + wait
            while time.time() < end and not self.closed.is_set() and self.wanted():
                self.closed.wait(0.1)
            if not self.closed.is_set() and wait == 4.7:
                self.getControl(12).setLabel("Lucky you!" if self.place == LUCKY else "Your challenge")
                self.getControl(11).setText(self.challenge)
                self.sound("tada")
        self.leave()

    def leave(self):
        if not self.closed.is_set():
            self.closed.set()
            self.close()

    def onAction(self, action):
        if action.getId() in BACK + PLAY or action.getId() == 7:
            self.leave()

    def start_now(self):
        self.leave()


class Ballot(xbmcgui.WindowXMLDialog):
    """The crowd picks a song: four to choose from, with the votes coming in."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, ballot=None, party=None, qr="", code="", wanted=None):
        super().__init__(*args)
        self.ballot, self.party, self.qr, self.code, self.wanted = ballot, party, qr, code, wanted
        self.closed = threading.Event()

    def onInit(self):
        self.getControl(20).setImage(self.qr)
        self.getControl(21).setLabel("Code  [B]%s[/B]" % self.code)
        if self.ballot["final"]:
            self.getControl(9).setLabel("Last song of the night!")
        for i, (song, artist) in enumerate(self.ballot["songs"]):
            self.getControl(11 + i).setLabel(song)
            self.getControl(31 + i).setLabel(artist)
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        b, end = self.ballot, None
        while not self.closed.is_set() and self.wanted() and (end is None or time.time() < end):
            with self.party.lock:
                counts, winner, done = self.party.count(b), b["winner"], b["done"]
            for i, n in enumerate(counts):
                self.getControl(41 + i).setWidth(max(8, int(1000 * n / max(1, sum(counts)))))
                self.getControl(71 + i).setLabel(str(n) if n else "")
            left = int(b["ends"] - time.time() + 0.99)
            if winner is None:
                self.getControl(10).setLabel("%d second%s left to vote" % (left, "" if left == 1 else "s") if left > 0 else "")
            elif winner < 0:
                self.getControl(10).setLabel("Nobody voted this time")
            else:
                self.getControl(11 + winner).setLabel("[COLOR FFFFC83D][B]%s[/B][/COLOR]" % b["songs"][winner][0])
                self.getControl(10).setLabel(b.get("said") or "The crowd has spoken! Finding it...")
            if done and end is None:
                end = time.time() + 3.5
                if winner is not None and winner >= 0:
                    self.party.sound("tada")
            self.closed.wait(0.25)
        self.leave()

    def leave(self):
        if not self.closed.is_set():
            self.closed.set()
            self.close()

    def onAction(self, action):
        if action.getId() in BACK:
            self.ballot["hidden"] = True
            self.leave()


FADE, SMALL, SOLID = range(3)  # the setting: shrink and turn see-through, only shrink, stay big
SHAPES = {  # panel, code picture, party code, who is next; and how strong
    True: ((1602, 36, 282, 362), (1618, 52, 250, 250), (1606, 304, 274, 44), (1606, 346, 274, 44), "FF", "D0"),
    False: ((1752, 14, 140, 178), (1757, 19, 130, 130), (1752, 150, 140, 40), (0, 0, 1, 1), "70", "50"),
}


class Overlay:
    """The QR code in the top right corner of the video. Small and see-through while a song plays, full size when paused."""

    def __init__(self, qr, white, code, style=0):
        self.qr, self.white, self.code, self.style = qr, white, code, style
        self.controls, self.label, self.text, self.big = [], None, None, None
        self.window = None  # kept: only the object that added the controls can take them away

    def show(self, text, big=True):
        if not xbmc.getCondVisibility("Window.IsActive(fullscreenvideo)"):
            return
        big = big or self.style == SOLID
        if self.controls and big != self.big:
            self.hide()
        if not self.controls:
            self.window = window = xbmcgui.Window(FULLSCREEN)
            k = (window.getWidth() or 1920) / 1920.0  # the skin's own size, 1280 wide in some
            panel, picture, code, follows, strong, behind = SHAPES[big]
            if not big and self.style == SMALL:
                strong, behind = "FF", "D0"

            def box(place):
                return [int(n * k) for n in place]

            self.label = xbmcgui.ControlLabel(*box(follows), "", "font12", "FFFFFFFF", alignment=6)
            self.controls = [
                xbmcgui.ControlImage(*box(panel), self.white, 0, behind + "0B1026"),
                xbmcgui.ControlImage(*box(picture), self.qr, 0, strong + "FFFFFF"),
                xbmcgui.ControlLabel(*box(code), ("Code  [B]%s[/B]" if big else "[B]%s[/B]") % self.code, "font12",
                                     ("FF" if strong == "FF" else "C0") + "FFC83D", alignment=6)]
            if big:
                self.controls.append(self.label)
            window.addControls(self.controls)
            self.text, self.big = None, big
        if big and text != self.text:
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
    def __init__(self, party, youtube, addon_path, options, ideas=(), names=None):
        super().__init__()
        self.party, self.youtube, self.path, self.options = party, youtube, addon_path, options
        self.qr = self.white = self.code = ""
        self.ideas = list(ideas)  # searches for random songs
        self.names = dict(names or {})  # {search: (song, artist)}
        festive = {"%s %s" % s: s for s in christmas()}
        self.names.update(festive)
        self.years = years()
        self.lists = {"any": self.ideas, "christmas": list(festive), "rest": [i for i in self.ideas if i not in festive]}
        self.bags = {}  # shuffled ideas not used yet, so nothing repeats until all have had a go
        self.quiet_since = time.time()
        self.floating = None
        self.idle_details = {}  # name, code and ideas for the idle screen
        self.ready = None  # the next random song, looked up in the background: a singer must never wait for it
        self.looking = False
        self.look_after = 0
        self.wants = self._wants()  # the host's choice of random songs, to notice when it changes
        self.soon = False  # the next random song needn't wait for a quiet spell
        self.broke = False  # a video ended without anybody stopping it
        self.user_busy = lambda: False  # someone is choosing a song on the TV
        self.stopping = threading.Event()
        self.event = None  # started / ended / stopped / error
        self.playing = False  # our song is on
        self.redo = False  # the video was crossed off while it was on
        self.silent = threading.Event()
        self.window = None  # the countdown or the wheel, while one is up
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
    def counting(self):
        """A song is about to start."""
        return bool(self.window)

    def paused(self):
        return self.playing and self.is_paused

    def skip(self):
        if self.party.current or self.party.filler:
            self.skipping = True
            if self.playing:
                self.stop()

    def pause(self):
        window = self.window
        if self.playing:
            super().pause()
        elif window:
            window.start_now()

    def restart(self):
        if self.playing:
            self.seekTime(0)

    def carry_on(self):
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
        threading.Thread(target=self._make_sounds, daemon=True).start()

    def _make_sounds(self):
        folder = os.path.join(self.path, "resources", "sounds")
        while not self.silent.wait(0.1):
            while self.party.sounds:
                xbmc.playSFX(os.path.join(folder, self.party.sounds.popleft() + ".wav"), False)

    def end(self):
        self.stopping.set()
        if self.playing:
            self.stop()
        if self.thread:
            self.thread.join(8)
        self.silent.set()

    def _wants(self):
        return self.party.options["random"], self.party.options["background"], self.christmas()

    def christmas(self):
        """Should random songs be Christmas songs just now?"""
        choice = self.party.options["christmas"]
        return choice == 1 or choice == 0 and christmas_time(time.localtime())

    def _changed_mind(self):
        """True when the host has just changed something about the random songs: they start afresh, whatever had
        stopped them."""
        now = self._wants()
        if now == self.wants:
            return False
        self.wants, self.soon, self.look_after = now, now[0], 0
        if now[0] and self.party.final == "done":
            self.party.set_last("")
        return True

    def _run(self):
        overlay = Overlay(self.qr, self.white, self.code, self.options["qr_style"])
        self.floating = Floating(os.path.dirname(self.white))
        while not self.stopping.wait(0.4):
            try:
                self._changed_mind()
                self._votes()
                if self.party.held and not self.party.queue:
                    self.party.hold(False)  # nothing left to carry on with, so there is no button for it either
                ballot = self.party.ballot
                if ballot and not ballot["hidden"] and not self.user_busy() and not self.isPlaying():
                    self._ballot(ballot)
                    continue
                if self.user_busy() or self.isPlaying():
                    self.touched()
                    continue
                if self.party.queue and not self.party.held:
                    self._one(overlay)
                    self.quiet_since = time.time() - max(0, FILL_AFTER - AFTER_SINGER)
                elif self.party.options["random"] and self.party.final != "done":  # also while the singing is on hold
                    if self.ready and (self.ready["kind"], self.ready["christmas"]) != self._wants()[1:]:
                        self.ready = None  # the host has changed it since
                    if not self.ready:
                        self._look_up()
                    elif not self.party.pending and (self.soon or time.time() - self.quiet_since > FILL_AFTER):
                        self._random(overlay)
                elif self.idle_details and not self.party.queue and not self.party.pending and time.time() - self.quiet_since > IDLE_AFTER:
                    self._idle()
            except Exception as exc:  # the party goes on
                log("song failed: %r" % exc, xbmc.LOGERROR)
                overlay.hide()
                self.floating.hide()
                self.playing = False
                self.party.finished(False)
                self.party.fill(None)
                self.quiet_since = time.time()

    def surprise(self, which="any"):
        """A karaoke version of a song nobody asked for, or None."""
        idea = self._idea(which)
        if not idea:
            return random.choice(self.party.favourites) if self.party.favourites else None
        return self._version_of(idea)

    def _idea(self, which="any"):
        """The next 'song artist' to surprise people with, or '' for one of the favourites. which: any, christmas, or
        rest (no Christmas songs)."""
        if not self.bags.get(which):
            bag = self.lists[which] + ["" for _ in self.party.favourites[:10] if which != "christmas"]
            random.shuffle(bag)
            self.bags[which] = bag
        return self.bags[which].pop() if self.bags[which] else ""

    def _version_of(self, idea):
        """The first karaoke version YouTube has of 'song artist', or None."""
        try:
            found = self.youtube.search(idea)
        except Exception as exc:
            log("no song for %s: %r" % (idea, exc))
            return None
        return next((s for s in found if len(yt.words(s["title"]) & yt.words(idea)) >= 2
                     and not yt.is_part(s["title"])), None)

    # -- the crowd picks ---------------------------------------------------
    def crowd_vote(self):
        return self.party.open_ballot(self.idle_details.get("ideas") or [])

    def _votes(self):
        """When a crowd vote is over, its song is fetched in the background."""
        if self.party.tick(self.playing):
            self.party.open_ballot(CLOSERS, final=True)
        final = bool(self.party.ballot and self.party.ballot["final"])
        order = self.party.close_ballot()
        if order:
            threading.Thread(target=self._fetch, args=(order, final), daemon=True).start()

    def _fetch(self, order, final=False):
        text = "Couldn't find that one on YouTube. Try another vote."
        try:
            for title, artist in order:
                song = self._version_of("%s %s" % (title, artist))
                if song:
                    self.party.add_everyone(song, final)
                    text = ("Last song of the night: %s. Everybody sings!" if final else
                            "The crowd picked %s. Everybody sings!") % title
                    return
        finally:
            if final and self.party.final == "vote":  # nothing found: YouTube isn't answering
                self.party.final = "done"
            self.party.end_ballot(text)

    # -- videos not to use again -------------------------------------------
    def _other_video(self, song):
        try:
            return self.youtube.another(song, [song["v"]])
        except Exception as exc:
            log("no other version: %r" % exc)
            return None

    def never(self, entry_id=""):
        """Crosses a video off: the one that is on, or that of a waiting song. Returns what happened."""
        on = self.party.current or self.party.filler
        if not entry_id or on and on["id"] == entry_id:
            if not on or not self.playing:
                raise PartyError("Nothing is playing just now.")
            self.party.ban(on)
            self.redo = on is self.party.current
            self.skip()
            return "Crossed off. Looking for another version" if self.redo else "Crossed off"
        entry = next((e for e in self.party.queue if e["id"] == entry_id), None)
        if not entry:
            raise PartyError("That song has already gone from the queue.")
        self.party.ban(entry)
        other = self._other_video(entry)
        self.party.swap(entry_id, other)
        return "Crossed off. Using another version" if other else "Crossed off. There's no other version, so it's out of the queue"

    def _ballot(self, ballot):
        window = Ballot("ClearKaraokeVote.xml", self.path, "Default", "1080i", ballot=ballot, party=self.party, qr=self.qr,
                        code=self.code, wanted=lambda: not self.stopping.is_set())
        self.party.shows.clear()
        votes = threading.Thread(target=self._keep_counting, args=(ballot,), daemon=True)
        votes.start()
        window.doModal()
        window.closed.set()
        del window
        if not ballot["hidden"]:
            self.party.shows.clear()

    def _keep_counting(self, ballot):
        while not ballot["done"] and not ballot["hidden"] and not self.stopping.wait(0.3):
            self._votes()

    def dare(self):
        """Somebody here gets a song they didn't choose. Returns what was added."""
        person = self.party.to_dare()
        singer = self.party.players[person]["name"]
        song = self.surprise() or self.surprise()
        if not song:
            raise PartyError("Couldn't find a song for the dare. Try again.")
        self.party.add(song, None, "tv", host=True, dare=True, people=[person])
        return singer, song

    def background(self, kind):
        """A song for while nobody sings: its music video or the real thing with its lyrics. Karaoke versions
        only when the host has chosen them: without anybody singing they are just a backing track."""
        festive = self.christmas()
        which = "christmas" if festive else "rest"
        if kind < 2:
            idea = self._idea(which)
            if not idea and self.party.favourites:
                idea = random.choice(self.party.favourites)["title"]
            title = idea
            name = self.names.get(idea)
            try:
                idea = re.sub(r"[^\w\s'&]", " ", idea)
                artist = name[1] if name else ""
                found = self.youtube.originals(idea, kind == 1, artist) if idea else []
                if kind == 1 and idea:  # record companies block some videos outside YouTube: then the words will do
                    found[1:1] = self.youtube.originals(idea, artist=artist)[:1]
            except Exception as exc:
                log("no background song for %s: %r" % (idea, exc))
                self.look_after = time.time() + 30  # YouTube is holding searches back: asking again at once makes it worse
                return None
            if not found:
                return None
            found = [f for f in found if f["by"]] or found
            if not found[0]["by"]:
                name = (found[0]["title"], "")  # somebody else's version: don't give the wrong answer
            return dict(found[0], spares=found[1:4], kind=kind, christmas=festive, name=name or (title, ""))
        song = self.surprise(which)
        return song and dict(song, kind=kind, christmas=festive)

    def _look_up(self):
        if self.looking or time.time() < self.look_after:
            return

        def look():
            try:
                self.ready = self.background(self.party.options["background"])
                if not self.ready:
                    self.look_after = max(self.look_after, time.time() + 5)  # with the next idea
            finally:
                self.looking = False

        self.looking = True
        threading.Thread(target=look, daemon=True).start()

    def _random(self, overlay):
        song, self.ready = self.ready, None
        if self.party.queue and not self.party.held or self.user_busy() or self.stopping.is_set():
            return
        self.skipping = self.soon = False
        name = song.get("name") or (song["title"], "")
        log("random song: %s (%s)" % (song["title"], song["v"]))
        self.party.fill({"id": "", "v": song["v"], "title": song["title"], "channel": song.get("channel", ""),
                         "singer": "Random song", "owner": "", "singers": [], "asking": [],
                         "spares": song.get("spares", []), "kind": song["kind"],
                         "song": name[0], "artist": name[1], "year": self.years.get(tuple(name), "")})
        how = "failed"
        try:
            self._look_up()  # the one after this
            how = self._play(self.party.filler, overlay, give_way=True)
        finally:
            overlay.hide()
            self.floating.hide()
            self.playing = False
            self.party.fill(None)
        # After a finished or skipped one the next follows quickly. Stop leaves a moment to use the menu; only the
        # switch in Host controls ends them
        stopped = how == "stopped" and not self.skipping and not self.broke
        self.quiet_since = time.time() - max(0, FILL_AFTER - (AFTER_SINGER if stopped else 4))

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
        if answer == "skip" or self.skipping or not self.party.settle():
            self.party.finished(False)
            return
        self._wheel(entry)
        if self.stopping.is_set():
            return
        if self.skipping:
            self.party.finished(False)
            return
        try:
            how = self._play(entry, overlay)
        finally:
            overlay.hide()
            self.floating.hide()
            self.playing = False
        if self.redo:
            self.redo = False
            self.party.finished(False, again=True)
            other = self._other_video(entry)
            if other:
                self.party.again(entry, other)
            elif entry.get("final"):
                self.party.final = "done"
            return
        self.party.finished(how != "failed" and self.sang_enough)
        if how == "stopped" and not self.skipping and not self.broke and self.party.queue and not self.stopping.is_set():
            self.party.hold(True)  # Stop on the remote: the next singer waits until someone carries on

    def _wheel(self, entry):
        entry.pop("challenge", None)
        spun = self.party.spin()
        if not spun:
            return
        window = Wheel("ClearKaraokeWheel.xml", self.path, "Default", "1080i", singer=entry["singer"], place=spun[0],
                       challenge=spun[1], sound=self.party.sound, wanted=lambda: not self.skipping and not self.stopping.is_set())
        self.window = window
        window.doModal()
        self.window = None
        window.closed.set()
        del window
        if spun[0] != LUCKY:
            with self.party.lock:
                entry["challenge"] = spun[1]
                self.party.shows.append(("note", spun[1]))
                self.party._changed()

    def _idle(self):
        window = Idle("ClearKaraokeIdle.xml", self.path, "Default", "1080i", qr=self.qr, wanted=lambda: not (
            self.stopping.is_set() or self.party.queue or self.party.pending or self.party.ballot or self.isPlaying()),
                      wall=self.party.wall, **self.idle_details)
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
        window = NextUp("ClearKaraokeNext.xml", self.path, "Default", "1080i", entry=entry, qr=self.qr, last=last,
                        code=self.code, score="     ".join(
                            t for t in (score_line(self.party.scores()), self.party.last_line()) if t),
                        waiting=lambda: self.party.waiting_for(entry), faces=lambda: self.party.faces_of(entry),
                        after="%s - %s" % (after["singer"], after["title"]) if after else "",
                        seconds=self.options["countdown"],
                        wanted=lambda: not self.skipping and not self.stopping.is_set())
        self.window = window
        window.doModal()
        self.window = None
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
        self.sang_enough = self.broke = False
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
                    other = next((s for s in entry.get("spares", ()) if s["v"] not in tried), None)
                    if not other and entry.get("kind", 2) == 2:  # these are karaoke versions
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
        began, near_end, gone, nudged = time.time(), False, None, False
        asked = told = False
        if give_way:
            self.party.shows.clear()
            if self.party.held and self.party.queue:
                xbmcgui.Dialog().notification("ClearKaraoke", "%s is waiting. Press Back, then Carry on singing."
                                              % self.party.queue[0]["singer"], time=7000, sound=False)
        while not self.stopping.is_set():
            if self.event in ("ended", "stopped", "error"):
                break
            self._votes()
            if give_way and self._changed_mind():
                self.stop()
                return "gave way"
            if give_way and (self.party.queue and not self.party.held or self.party.ballot) and not self.user_busy():
                self.stop()
                return "gave way"
            if self.isPlaying():
                gone = None
                # Play pressed just as the video opened pauses it on its first picture
                if not nudged and time.time() - began < 3 and xbmc.getCondVisibility("Player.Paused"):
                    nudged = True
                    super().pause()
                try:
                    total, at = self.getTotalTime(), self.getTime()
                    near_end = total > 20 and total - at < 6
                    if give_way and self.party.options["guess"] and xbmc.getCondVisibility("Window.IsActive(fullscreenvideo)"):
                        if not told and total > 20 and total - at < min(TELL_AT, total / 2):
                            told = asked = True
                            self.party.tell()
                            self.floating.card("That was", entry["song"],
                                               "  ·  ".join(x for x in (entry["artist"], entry["year"]) if x), TELL_FOR)
                        elif not asked and time.time() - began > 3:
                            asked = True
                            self.floating.card("Guess the song!", "The name comes up at the end", "", 7)
                    if total > 20 and at > total + 3:  # Kodi can sit on the last picture for ever
                        self.stop()
                        self.event = "ended"
                        break
                except RuntimeError:
                    pass
            else:  # give Kodi a moment to say how it ended, then judge by how far it got
                gone = gone or time.time()
                if time.time() - gone > 2:
                    self.broke = not near_end
                    if self.broke:
                        log("%s broke off" % entry["title"], xbmc.LOGWARNING)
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
                overlay.show("Next: " + after if after else "Scan to sing", self.is_paused)  # some words start straight away
            xbmc.sleep(200)
        if self.event == "error":
            self.broke = True
        elif self.event == "stopped" and near_end:  # over anyway, whatever Kodi calls it
            self.event = "ended"
        self.sang_enough = self.sang_enough or self.event == "ended"
        return "ended" if self.event == "ended" else "stopped"
