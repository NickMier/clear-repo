# -*- coding: utf-8 -*-
"""ClearTrivia on the TV: one window whose screens follow the game, and Chuck Dazzle, who presents it."""
import collections
import json
import os
import re
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from . import music, qr, server, sounds
from .game import LADDER, LENGTHS, MORE_TIME, MUSIC, QUESTIONS, SECONDS, Game, GameError
from .questions import CATEGORIES, LEVELS, Bank

ADDON_ID, TITLE = "script.cleartrivia", "ClearTrivia"
RUNNING = "cleartrivia.running"
BACK = (9, 10, 92, 110, 216)
PLAY = (12, 68, 79, 229)
MENU, END_MENU, NOWHERE = 100, 900, 30
START, LENGTH, TIME, TEAMS, SHUFFLE, SUBJECTS, PICTURES, PLAYERS, PIN, SOUNDS, CLOSE, AGAIN, LOBBY, EACH, TUNES, SHOW, VOICE = range(17)
LENGTH_NAMES = {"quick": "Quick", "normal": "Normal", "long": "Long", "all": "Every category"}
ON = {True: "On", False: "Off"}
COLOURS = ("FFE23B4E", "FF2C7BF2", "FFE08A00", "FF8B45EE")
TEAM_COLOURS = {"red": "FFC22B45", "blue": "FF2A5FD0"}
PLAYER_COLOURS = ("FFD6336C", "FF2B8AF0", "FFE67700", "FF2F9E44", "FF9C36E8", "FF0CA0A0", "FFC9A400", "FF7A5AF0")
KIND_COLOURS = {"builder": "8076FF5A", "first": "80FFC03A", "steal": "80FF6AE0", "bomb": "80FF6A3A", "order": "805AD8FF",
                "pictures": "809A7AFF", "final": "80FFE27A"}
RIGHT = "FF16A34A"
SLOTS, PODIUMS, END_ROWS, LOBBY_SLOTS, CARDS = 8, 8, 7, 12, 10
SMALL = ("question1", "question2", "question3", "bomb")  # screens on which Chuck stands beside the podiums


def log(text, level=xbmc.LOGINFO):
    xbmc.log("[ClearTrivia] " + text, level)


def ordinal(n):
    return "%d%s" % (n, "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th"))


def together(names):
    names = list(names)
    return " & ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


class Table(xbmcgui.WindowXML):
    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, game=None, phones=None, picture="", address="", path="", note=None):
        super().__init__(*args)
        self.game, self.phones, self.picture, self.address, self.path = game, phones, picture, address, path
        self.note = note
        self.media = os.path.join(path, "resources", "skins", "Default", "media")
        self.busy, self.ready, self.stopping = False, False, threading.Event()
        self.menu, self.end_menu = [], []
        self.drawn, self.screen, self.ticked, self.bar = 0, "", 0, -1
        self.noises = collections.deque(maxlen=8)  # sound files for listen() to play
        self.wanted = "idle"
        self.saying, self.mood, self.quiet_at = [], "", 0  # what Chuck has still to say; when he stops talking
        self.shown = {}  # what is on each control, so that only changes are sent to Kodi

    # -- small helpers ------------------------------------------------------
    def _text(self, control, text):
        if self.shown.get(control) != text:
            self.shown[control] = text
            self.getControl(control).setLabel(text)

    def _image(self, control, path):
        if self.shown.get(control) != path:
            self.shown[control] = path
            self.getControl(control).setImage(path, False)

    def _tint(self, control, colour):
        if self.shown.get(("tint", control)) != colour:
            self.shown[("tint", control)] = colour
            self.getControl(control).setColorDiffuse("0x" + colour)

    def _seen(self, control, yes):
        if self.shown.get(("seen", control)) != yes:
            self.shown[("seen", control)] = yes
            self.getControl(control).setVisible(yes)

    def _face(self, p):
        return p["photo"] or os.path.join(self.media, "face-%s.png" % p["face"])

    def _colour(self, p):
        return TEAM_COLOURS.get(p["team"]) if self.game.options["teams"] and p["team"] else PLAYER_COLOURS[p.get("colour", 0) % 8]

    def _prop(self, name, value):
        if self.shown.get(("prop", name)) != value:
            self.shown[("prop", name)] = value
            self.setProperty(name, value)

    def _look(self, mood):
        """Chuck's face: idle, happy or shock. The wink waits until he has stopped talking."""
        self.wanted = mood
        if self.quiet_at and mood == "happy":
            mood = "idle"
        if mood != self.mood:
            self.mood = mood
            for control in (6100, 6101, 6102):
                self._image(control, os.path.join(self.media, "host-%s.png" % mood))

    def _go(self, screen):
        if screen != self.screen:
            self.screen = screen
            self.setProperty("screen", screen)

    def _focus(self):
        """Keeps the remote on what it's for. A menu only takes the focus once Kodi has drawn it, and how long that
        takes depends on the box, so this is looked after all the time."""
        wanted = {"lobby": MENU, "end": END_MENU}.get(self.screen, NOWHERE)
        try:
            if self.getFocusId() == wanted:
                return
        except RuntimeError:  # nothing has it
            pass
        self.setFocusId(wanted)

    # -- drawing ------------------------------------------------------------
    def onInit(self):
        self._image(300, self.picture)
        self._image(604, self.picture)
        self._text(302, self.address)
        self._text(303, "Game code  [B]%s[/B]" % self.phones.code)
        self._text(605, "Join in: " + self.address)
        self._text(606, "Code  [B]%s[/B]" % self.phones.code)
        if not self.ready:
            self.ready = True
            self.draw()

    def draw(self):
        g = self.game
        with g.lock:
            if g.version == self.drawn:
                return
            self.drawn = g.version
            phase = g.phase
            getattr(self, "_draw_" + {"reveal": "question", "lock": "question"}.get(phase, phase))()
            self._prop("kind", g.kind() if phase != "end" else "")
            self.setProperty("paused", "1" if g.paused else "")
        if phase not in ("question", "lock", "reveal"):
            self._go(phase)

    def _fill(self, control, rows, name):
        """A menu, keeping the row that was chosen."""
        old = getattr(self, name)
        if rows == old:
            return
        box = self.getControl(control)
        if [r[0] for r in old] == [r[0] for r in rows]:
            # Changed in place: emptying the list, even for a moment, loses an OK pressed just then
            setattr(self, name, rows)
            for i, (before, now) in enumerate(zip(old, rows)):
                if before != now:
                    item = box.getListItem(i)
                    item.setLabel(now[1])
                    item.setLabel2(now[2])
            return
        at = old[box.getSelectedPosition()][0] if old else None
        setattr(self, name, rows)
        box.reset()
        box.addItems([xbmcgui.ListItem(label, value, offscreen=True) for _what, label, value in rows])
        box.selectItem(next((i for i, r in enumerate(rows) if r[0] == at), 0))

    def _draw_lobby(self):
        g, o = self.game, self.game.options
        people = list(g.players.values())
        rows = [(START, "[B]Start the quiz[/B]", ""),
                (LENGTH, "Length", "%s, about %d min" % (LENGTH_NAMES[o["length"]], g.minutes())),
                (EACH, "Questions a round", str(o["questions"])),
                (SHOW, "Game-show rounds", ON[o["show"]]),
                (TIME, "Time to answer", "%d seconds" % o["seconds"]),
                (TEAMS, "Teams", "Red against Blue" if o["teams"] else "Off")]
        if o["teams"]:
            rows.append((SHUFFLE, "Shuffle the teams", ""))
        rows += [(SUBJECTS, "Categories", "%d of %d" % (len(o["categories"]), len(CATEGORIES))),
                 (PICTURES, "Picture round", ON[o["pictures"]]), (PLAYERS, "Players", str(len(people))),
                 (PIN, "Host PIN for phones", ""), (TUNES, "Music", o["music"].title()),
                 (SOUNDS, "Sound effects", ON[o["sounds"]]), (VOICE, "Chuck's voice", ON[o["voice"]]), (CLOSE, "Close", "")]
        self._fill(MENU, rows, "menu")
        self._text(202, "%d player%s in" % (len(people), "" if len(people) == 1 else "s") if people else "Who's playing?")
        self._text(203, "Choose Start the quiz when everybody's here." if people else
                   "Scan the code with your phone to join.")
        for i in range(LOBBY_SLOTS):
            p = people[i] if i < len(people) else None
            for base in (2100, 2120, 2140, 2160):
                self._seen(base + i, bool(p))
            if p:
                self._tint(2100 + i, self._colour(p))
                self._image(2120 + i, self._face(p))
                self._text(2140 + i, p["name"])
                self._text(2160 + i, p["level"].title())
        more = len(people) - LOBBY_SLOTS
        self._text(204, "and %d more" % more if more > 0 else "")

    def _strip(self):
        g = self.game
        self._text(601, "Round %d of %d:  [B]%s[/B]%s" % (g.round + 1, len(g.plan), g.round_name(),
                                                           "   " + g.subject() if g.subject() else ""))
        team, final = g.scores(), g.kind() == "final" and g.phase in ("question", "lock", "reveal")
        what = {"bomb": "Potato"}.get(g.kind(), "Question")
        self._text(602, "" if final else (
            "%s %d of %d" % (what, min(g.number + 1, g.count()), g.count()) if g.phase != "scores" else "")
            + ("     Red %d   Blue %d" % (team["red"], team["blue"]) if team else ""))
        if final:
            for i in range(7):
                on = i < g.count()
                self._seen(6500 + i, on)
                self._seen(6520 + i, on)
                if on:
                    self._tint(6500 + i, "FFFFB300" if i == g.number else "FF16A34A" if i < g.number else "FF1D3A8C")
                    self._text(6520 + i, str(LADDER[i]))

    def _draw_show(self):
        self._look("happy")

    def _draw_meet(self):
        people = list(self.game.players.values())
        for i in range(CARDS):
            row = min(5, len(people[:CARDS]) - i // 5 * 5)  # each row in the middle
            self.getControl(5100 + i).setPosition(960 - row * 162 + 22 + i % 5 * 325, 220 + i // 5 * 400)
            p = people[i] if i < len(people) else None
            for b in (5000, 5020, 5040, 5060):
                self._seen(b + i, bool(p))
            if p:
                self._tint(5000 + i, self._colour(p))
                self._image(5020 + i, self._face(p))
                self._text(5040 + i, "[B]%s[/B]" % p["name"])
                self._text(5060 + i, p["level"].title())

    def _draw_round(self):
        g = self.game
        self._look("idle")
        self._prop("banner", "")
        self._text(611, "Round %d of %d" % (g.round + 1, len(g.plan)))
        self._image(612, os.path.join(self.media, "title-%s.png" % g.kind()))
        self._image(613, os.path.join(self.media, "icon-%s.png" % g.kind()))
        self._tint(6000, KIND_COLOURS[g.kind()])
        self._text(614, g.subject())
        self._prop("subject", "1" if g.subject() else "")

    def _draw_question(self):
        g, over = self.game, self.game.phase == "reveal"
        self._strip()
        levels = [l for l in LEVELS if l in g.now]
        n = len(levels)
        for c, level in enumerate(levels):
            q, base = g.now[level], n * 10000 + c * 100
            who = [p["name"] for p in g.players.values() if p.get("asked") == level]
            self._text(base + 1, "" if n == 1 else "[B]%s[/B]   %s" % (level.upper(), together(who)))
            picture = os.path.join(self.path, "resources", "pictures", *q["picture"].split("/")) if q["picture"] else ""
            self._image(base + 2, picture)
            self._text(base + 3, "" if picture else q["ask"])
            self._text(base + 4, q["ask"] if picture else "")
            for i in range(4):
                if "order" in q and over:  # the tiles in their right places
                    j = q["order"][i]
                    note = "   [COLOR FFFFF3B0]%s[/COLOR]" % q["notes"][j] if q["notes"][j] else ""
                    text, right = "[B]%d[/B]    %s%s" % (i + 1, q["options"][j], note), True
                else:
                    text, right = "[B]%s[/B]    %s" % ("ABCD"[i], q["options"][i]), over and i == q["right"]
                self._text(base + 20 + i, text)
                self._tint(base + 10 + i, RIGHT if right else "46" + COLOURS[i][2:] if over else COLOURS[i])
                self._seen(base + 30 + i, right and "order" not in q)
        self._podiums()
        first = g.players.get(g.winner()) if over and g.kind() == "first" else None
        if first:
            self._text(640, "%s was first!  +%d" % (first["name"], g.answers[first["id"]]["points"]))
        elif over and g.kind() == "steal" and g.players.get(g.winner()):
            self._text(640, "%s was quickest!" % g.players[g.winner()]["name"])
        self._prop("banner", "1" if over and g.kind() in ("first", "steal") and g.winner() else "")
        if over:
            self._look("happy" if any(a["right"] for a in g.answers.values()) else "shock")
        else:
            self._look("idle")
        self._clock()
        self._go("question%d" % n)

    def _podiums(self):
        g, over = self.game, self.game.phase == "reveal"
        people = list(g.players.values())  # everybody keeps their own place
        if len(people) > SLOTS:
            people = g.ranking()
        for i in range(SLOTS):
            p = people[i] if i < len(people) else None
            for b in (2200, 2220, 2240, 2260, 2280, 2290):
                self._seen(b + i, bool(p))
            if not p:
                continue
            a, holds = g.answers.get(p["id"]), g.bomb and g.bomb["holder"] == p["id"]
            self._tint(2200 + i, "FFFFB300" if holds else self._colour(p))
            self._image(2220 + i, self._face(p))
            self._text(2240 + i, "[B]%s[/B]" % p["name"])
            self._text(2260 + i, ("%+d" % a["points"] if a and a["points"] else "0") if over else str(p["points"]))
            self._image(2280 + i, os.path.join(self.media, "tick.png" if a and a["right"] else "cross.png") if over else "")
            self._seen(2290 + i, bool(a) and not over)  # a light when they have answered

    def _draw_bomb(self):
        g = self.game
        self._strip()
        q = next(iter(g.now.values()))
        holder = g.players.get(g.bomb["holder"])
        self._text(641, "%s has it!" % holder["name"] if holder else "")
        self._image(642, self._face(holder) if holder else "")
        self._text(40003, q["ask"])
        for i, option in enumerate(q["options"]):
            self._text(40020 + i, "[B]%s[/B]    %s" % ("ABCD"[i], option))
            wrong = g.bomb["last"] == i
            self._tint(40010 + i, "FF55586A" if wrong else COLOURS[i])
            self._seen(40030 + i, False)
        self._look("shock" if g.bomb["last"] is not None else "idle")
        self._podiums()

    def _draw_boom(self):
        g = self.game
        p = g.players.get(g.victim)
        self._look("shock")
        self._image(660, self._face(p) if p else "")
        self._text(661, "%s loses %d!" % (p["name"], g.took) if p and g.took else
                   "%s has nothing to lose!" % p["name"] if p else "")

    def _draw_steal(self):
        g = self.game
        self._strip()
        self._look("happy")
        thief, victims = g.players.get(g.thief), g.victims()
        self._text(650, "%s, who are you going to rob?" % thief["name"] if thief else "")
        for i in range(8):
            p = victims[i] if i < len(victims) else None
            for b in (6600, 6620, 6640, 6660):
                self._seen(b + i, bool(p))
            if p:
                self._tint(6600 + i, self._colour(p))
                self._image(6620 + i, self._face(p))
                self._text(6640 + i, "[B]%s[/B]" % p["name"])
                self._text(6660 + i, str(p["points"]))

    def _draw_stolen(self):
        g = self.game
        self._strip()
        thief, victim = g.players.get(g.thief), g.players.get(g.victim)
        if thief and victim:
            self._text(651, "%s robs %s!" % (thief["name"], victim["name"]))
            for k, (p, sign) in enumerate(((victim, "-"), (thief, "+"))):
                self._image(652 + k, self._face(p))
                self._text(654 + k, p["name"])
                self._text(656 + k, "%s%d" % (sign, g.took))

    def _rows(self, base, count, people):
        places = self.game.places()
        for i in range(count):
            p = people[i] if i < len(people) else None
            for b in range(base, base + 100, 20):
                self._seen(b + i, bool(p))
            if p:
                self._tint(base + i, self._colour(p))
                self._text(base + 20 + i, str(places[p["id"]]))
                self._image(base + 40 + i, self._face(p))
                self._text(base + 60 + i, p["name"])
                self._text(base + 80 + i, str(p["points"]))

    def _draw_scores(self):
        """Podiums as high as the points."""
        g = self.game
        self._strip()
        self._look("idle")
        team, people, places = g.scores(), g.ranking(), g.places()
        self._text(701, "Red %d   Blue %d   (average a player)" % (team["red"], team["blue"]) if team else "How it stands")
        most = max([p["points"] for p in people] + [1])
        shown, floor = people[:PODIUMS], 990
        left = (1560 if len(shown) > 6 else 1920) // 2 - len(shown) * 98
        for i in range(PODIUMS):
            p = shown[i] if i < len(shown) else None
            self._seen(7100 + i, bool(p))
            if not p:
                continue
            x, high = left + i * 196 + 8, 225 + int(290 * p["points"] / float(most))
            for base, dx, y, h in ((7000, 0, floor - high, high), (7020, 25, floor - high - 128, 0), (7040, 0, floor - high + 34, 0),
                                   (7060, 0, floor - 124, 0), (7080, 0, floor - 84, 0)):
                self.getControl(base + i).setPosition(x + dx, y)
                if h:
                    self.getControl(base + i).setHeight(h)
            self._tint(7000 + i, self._colour(p))
            self._image(7020 + i, self._face(p))
            self._text(7040 + i, ordinal(places[p["id"]]))
            self._text(7060 + i, "[B]%s[/B]" % p["name"])
            self._text(7080 + i, str(p["points"]))
        self._text(702, "and %d more" % (len(people) - PODIUMS) if len(people) > PODIUMS else "")

    def _draw_end(self):
        g = self.game
        self._look("happy")
        people, team, places = g.ranking(), g.scores(), g.places()
        first = [p for p in people if places[p["id"]] == 1]
        if team:
            best = max(team.values())
            won = [t for t in team if team[t] == best]
            self._text(801, "The winners!" if len(won) == 1 else "It's a draw!")
            self._text(803, "%s team" % won[0].title() if len(won) == 1 else "Red & Blue")
            self._text(804, "Red %d   Blue %d   (average a player)" % (team["red"], team["blue"]))
        else:
            self._text(801, "The winner!" if len(first) == 1 else "It's a draw!")
            self._text(803, together(p["name"] for p in first) if len(first) < 3 else "%d winners" % len(first))
            self._text(804, "%d points, %d right" % (first[0]["points"], first[0]["right"]) if first else "")
        top = first[0] if first and not team else next((p for p in people if team and p["team"] == won[0]), None)
        self._image(802, self._face(top) if top else "")
        self._rows(2400, END_ROWS, people)
        self._fill(END_MENU, [(AGAIN, "[B]Play again[/B]", ""), (LOBBY, "Change something first", ""),
                              (CLOSE, "Close", "")], "end_menu")

    def _clock(self):
        g = self.game
        long = g.options["seconds"] + (MORE_TIME if g.kind() == "order" else 0)
        left = g.left() if g.phase == "question" else 0
        width = max(1, int(1780 * left / long))
        if width != self.bar:
            self.bar = width
            self.getControl(620).setWidth(width)
        if g.phase == "question" and not g.paused and 0 < left <= 5 and int(left) != self.ticked:
            self.ticked = int(left)
            self._play("tick")
        elif left > 5:
            self.ticked = -1

    def _burn(self):
        """The potato jumps and ticks faster and faster."""
        g = self.game
        if g.phase != "bomb" or g.paused:
            return
        heat = g.heat()
        self._prop("heat", "3" if heat > 0.75 else "2" if heat > 0.45 else "1")
        if time.time() - self.ticked > (0.2 if heat > 0.85 else 0.4 if heat > 0.6 else 0.7 if heat > 0.3 else 1):
            self.ticked = time.time()
            self._play("tick")

    def _play(self, name):
        if self.game.options["sounds"]:
            self.noises.append(os.path.join(self.path, "resources", "sounds", name + ".wav"))

    def _event(self, event):
        if isinstance(event, tuple):  # ("say", file, seconds, words, wait)
            self.saying.append((time.time() + event[4],) + event[1:4])
        elif event == "end":
            self._play("cheer")
            self._play("applause")
        else:
            self._play(event)

    def _talk(self):
        """Chuck speaks when it's his time, one thing after the other. Late remarks are left out."""
        now = time.time()
        if self.game.paused:
            self.saying = []
        if now >= self.quiet_at and self.quiet_at:
            self.quiet_at = 0
            self._prop("talk", "")
            self._prop("say", "")
            self._look(self.wanted)
        if self.saying and now >= self.saying[0][0] and not self.quiet_at:
            due, name, seconds, words = self.saying.pop(0)
            if now - due > 2.5:
                return
            if self.game.options["voice"]:
                self.noises.append(os.path.join(self.path, "resources", "voice", name + ".wav"))
            self._text(615, words)
            self._text(616, words)
            crowded = self.screen in SMALL and len(self.game.players) > 5 or self.screen in ("scores", "meet", "end")
            self._prop("room", "" if crowded else "1")
            self._prop("say", "1")
            self._prop("talk", "1")
            self.quiet_at = now + seconds + 0.15
            self._look(self.wanted)

    def _tunes(self):
        g = self.game
        return {"lobby": ("lobby",), "end": ("winner",), "show": ("show",), "meet": ("show",)}.get(g.phase) or {
            "final": ("final",), "bomb": ("potato",)}.get(g.kind(), music.QUIZ)

    def keep_time(self):
        """Moves the game along. By itself, so that neither drawing nor sound can hold it up."""
        while not self.stopping.wait(0.1):
            try:
                self.game.tick()
            except Exception as exc:  # the quiz must go on
                log("problem in the game: %r" % exc, xbmc.LOGERROR)
                xbmc.sleep(500)

    def listen(self, mixing, tunes):
        """All the sound. Kodi can take its time over it, or get stuck, when the TV's sound isn't ready."""
        while not self.stopping.wait(0.05):
            try:
                o = self.game.options
                mixing.follow(o["sounds"] or o["voice"])
                while self.noises:
                    xbmc.playSFX(self.noises.popleft(), True)
                tunes.follow(self._tunes(), o["music"], self.game.paused)
            except Exception as exc:
                log("problem with the sound: %r" % exc, xbmc.LOGERROR)
                xbmc.sleep(500)

    def follow(self, monitor):
        """Shows the game, until the window closes."""
        kept, awake = 0, 0
        while not self.stopping.wait(0.1):
            if monitor.abortRequested():
                self.leave()
                return
            try:
                if not self.ready:
                    continue
                if self.game.version != kept:
                    if self.game.phase != getattr(self, "noted", ""):
                        self.noted = self.game.phase
                        self.note()
                    kept = self.game.version
                self.draw()
                if self.screen.startswith("question"):
                    self._clock()
                self._burn()
                while self.game.events:
                    self._event(self.game.events.popleft())
                self._talk()
                if self.screen and not self.busy:
                    self._focus()
                if time.time() - awake > 1:
                    awake = time.time()
                    xbmcgui.Window(10000).setProperty(RUNNING, str(awake))
            except RuntimeError as exc:
                log("while drawing: %r" % exc, xbmc.LOGDEBUG)
            except Exception as exc:  # the quiz must go on
                log("problem: %r" % exc, xbmc.LOGERROR)
                xbmc.sleep(500)

    def leave(self):
        self.stopping.set()
        self.close()

    # -- the remote ---------------------------------------------------------
    def onAction(self, action):
        if self.busy:
            return
        what, phase = action.getId(), self.game.phase
        if what in BACK:
            self._guard(self._back)
        elif phase not in ("lobby", "end") and what in PLAY:
            self.game.pause()

    def onClick(self, control):
        if self.busy:
            return
        if self.game.phase not in ("lobby", "end"):  # OK during a game. Not in onAction, where the OK for Start arrives too
            self.game.pause()
            return
        if control not in (MENU, END_MENU):
            return
        rows = self.menu if control == MENU else self.end_menu
        at = self.getControl(control).getSelectedPosition()
        if 0 <= at < len(rows):
            self._guard(lambda: self._do(rows[at][0]))

    def _guard(self, what):
        self.busy = True
        try:
            what()
        except GameError as exc:
            xbmcgui.Dialog().ok(TITLE, str(exc))
        finally:
            self.busy = False

    def _back(self):
        g = self.game
        if g.phase in ("lobby", "end"):
            if xbmcgui.Dialog().yesno(TITLE, "Close ClearTrivia?", nolabel="Keep playing", yeslabel="Close"):
                self.leave()
            return
        g.pause(True)
        choice = xbmcgui.Dialog().contextmenu(["Carry on", "Skip this", "Finish this quiz now", "Close, and carry on later"])
        if choice == 1:
            g.skip()
            self.saying = []
        elif choice == 2:
            g.finish()
        elif choice == 3:
            self.leave()
        elif choice == 0:
            g.pause(False)

    def _do(self, what):
        g, o, dialog = self.game, self.game.options, xbmcgui.Dialog()
        if what in (START, AGAIN):
            g.start()
        elif what == LOBBY:
            g.lobby()
        elif what == LENGTH:
            names = list(LENGTHS)
            g.set_option("length", names[(names.index(o["length"]) + 1) % len(names)])
        elif what == EACH:
            g.set_option("questions", QUESTIONS[(QUESTIONS.index(o["questions"]) + 1) % len(QUESTIONS)])
        elif what == TUNES:
            g.set_option("music", MUSIC[(MUSIC.index(o["music"]) + 1) % len(MUSIC)])
        elif what == TIME:
            g.set_option("seconds", SECONDS[(SECONDS.index(o["seconds"]) + 1) % len(SECONDS)])
        elif what in (TEAMS, PICTURES, SOUNDS, SHOW, VOICE):
            name = {TEAMS: "teams", PICTURES: "pictures", SOUNDS: "sounds", SHOW: "show", VOICE: "voice"}[what]
            g.set_option(name, not o[name])
        elif what == SHUFFLE:
            g.shuffle_teams()
        elif what == SUBJECTS:
            ids = list(CATEGORIES)
            chosen = dialog.multiselect("Categories", list(CATEGORIES.values()),
                                        preselect=[ids.index(c) for c in o["categories"]])
            if chosen is not None:
                g.set_option("categories", [ids[i] for i in chosen])
        elif what == PLAYERS:
            self._players(dialog)
        elif what == PIN:
            dialog.ok("Host PIN for phones", "On your phone, choose Host and type [B]%s[/B][CR]"
                                             "Then you can start, pause and skip from there." % g.pin)
        elif what == CLOSE:
            self.leave()

    def _players(self, dialog):
        people = list(self.game.players.values())
        if not people:
            raise GameError("Nobody has joined yet. Scan the code on the TV with a phone.")
        at = dialog.select("Players: choose one to remove", ["%s, %s" % (p["name"], p["level"]) for p in people])
        if at >= 0 and dialog.yesno(TITLE, "Remove %s from the game?" % people[at]["name"]):
            self.game.send_away(people[at]["id"])


def run():
    addon, desktop = xbmcaddon.Addon(ADDON_ID), xbmcgui.Window(10000)
    if time.time() - float(desktop.getProperty(RUNNING) or 0) < 4:
        xbmcgui.Dialog().notification(TITLE, "ClearTrivia is already open.")
        return
    desktop.setProperty(RUNNING, str(time.time()))
    path = addon.getAddonInfo("path")
    folder = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
    os.makedirs(folder, exist_ok=True)
    resources = os.path.join(path, "resources")
    with open(os.path.join(resources, "voice", "lines.json"), encoding="utf-8") as f:
        script = json.load(f)
    game = Game(Bank(resources, folder), folder, script=script)
    was = game.unfinished()
    if was:
        names = [p["name"] for p in was["players"].values()]
        if xbmcgui.Dialog().yesno("Carry on with the last quiz?", "%s, round %d of %d." % (
                together(names[:4] + (["others"] if len(names) > 4 else [])), was["round"] + 1, len(was["plan"])),
                nolabel="Start a new one", yeslabel="Carry on", defaultbutton=xbmcgui.DLG_YESNO_YES_BTN):
            game.restore(was)
        else:
            was = None
    if not was:
        game.forget()
    with open(os.path.join(resources, "web", "index.html"), "rb") as f:
        page = f.read()
    with open(os.path.join(resources, "cleartrivia-icon.png"), "rb") as f:
        icon = f.read()
    try:
        phones = server.Server(game, page, icon, os.path.join(resources, "pictures"), addon.getSettingInt("port"),
                               code=was["code"] if was else "", hosts=was["hosts"] if was else ())
    except OSError as exc:
        log("phone page not started: %r" % exc, xbmc.LOGERROR)
        desktop.clearProperty(RUNNING)
        xbmcgui.Dialog().ok(TITLE, "The page for phones couldn't start. Try another port in the settings.")
        return
    monitor, mixing = xbmc.Monitor(), sounds.Mixing(folder)
    tunes = music.Music(os.path.join(resources, "music"), folder)
    xbmc.executebuiltin("InhibitScreensaver(true)")  # nobody touches the remote during a quiz
    xbmc.executebuiltin("InhibitIdleShutdown(true)")
    try:
        # The QR code holds the IP address, not the name: that works on phones that use their own DNS as well
        ip = server.local_ip()
        picture = qr.image("http://%s/#%s" % (phones.address(ip), phones.code), folder)
        name = re.sub(r"[^A-Za-z0-9.-]", "", addon.getSetting("name"))[:40]
        table = Table("ClearTrivia.xml", path, "Default", "1080i", game=game, phones=phones, picture=picture,
                      address=phones.address(name or ip), path=path, note=lambda: game.note_down(phones.code, phones.hosts))
        log("open for phones on port %d" % phones.port)
        threads = [threading.Thread(target=what, args=args, daemon=True) for what, args in (
            (table.follow, (monitor,)), (table.keep_time, ()), (table.listen, (mixing, tunes)))]
        for t in threads:
            t.start()
        table.doModal()
        table.stopping.set()
        for t in threads:
            t.join(3)
    finally:
        tunes.stop()
        phones.close()
        game.note_down(phones.code, phones.hosts)
        mixing.put_back(monitor.abortRequested())
        xbmc.executebuiltin("InhibitScreensaver(false)")
        xbmc.executebuiltin("InhibitIdleShutdown(false)")
        if game.phase in ("lobby", "end"):
            game.forget()
        sounds.forget_pictures(game.photo_folder)
        desktop.clearProperty(RUNNING)
        log("closed")
