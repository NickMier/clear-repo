# -*- coding: utf-8 -*-
"""ClearTrivia on the TV: one window whose screens follow the game."""
import os
import re
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from . import music, qr, server, sounds
from .game import LENGTHS, MUSIC, QUESTIONS, SECONDS, Game, GameError
from .questions import CATEGORIES, LEVELS, Bank

ADDON_ID, TITLE = "script.cleartrivia", "ClearTrivia"
RUNNING = "cleartrivia.running"
BACK = (9, 10, 92, 110, 216)
PLAY = (12, 68, 79, 229)
MENU, END_MENU, NOWHERE = 100, 900, 30
START, LENGTH, TIME, TEAMS, SHUFFLE, SUBJECTS, PICTURES, PLAYERS, PIN, SOUNDS, CLOSE, AGAIN, LOBBY, EACH, TUNES = range(15)
LENGTH_NAMES = {"quick": "Quick", "normal": "Normal", "long": "Long", "all": "Every category"}
ON = {True: "On", False: "Off"}
COLOURS = ("FFD9434A", "FF2F74E0", "FFC7760A", "FF8A4FE0")
TEAM_COLOURS = {"red": "FF7A2A3A", "blue": "FF254C94", "": "FF1C2447"}
CARD, RIGHT = "FF1C2447", "FF16A34A"
SLOTS, ROWS, END_ROWS, LOBBY_SLOTS = 10, 8, 7, 12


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

    def _go(self, screen):
        if screen != self.screen:
            before, self.screen = self.screen, screen
            self.setProperty("screen", screen)
            if screen == "lobby" or screen == "end" or before in ("", "lobby", "end"):
                xbmc.sleep(60)  # a list takes the focus only once it can be seen
                self.setFocusId({"lobby": MENU, "end": END_MENU}.get(screen, NOWHERE))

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
            getattr(self, "_draw_" + {"reveal": "question"}.get(phase, phase))()
            self.setProperty("paused", "1" if g.paused else "")
        if phase in ("lobby", "round", "scores", "end"):
            self._go(phase)

    def _fill(self, control, rows, name):
        """A menu, keeping the row that was chosen."""
        old = getattr(self, name)
        if rows == old:
            return
        box = self.getControl(control)
        at = old[box.getSelectedPosition()][0] if old else None
        setattr(self, name, rows)
        box.reset()
        box.addItems([xbmcgui.ListItem(label, value, offscreen=True) for _what, label, value in rows])
        box.selectItem(next((i for i, r in enumerate(rows) if r[0] == at), 0))

    def _draw_lobby(self):
        g, o = self.game, self.game.options
        people = list(g.players.values())
        minutes = (g.rounds() + 1 + o["pictures"]) * (o["questions"] * (o["seconds"] * 0.5 + 8) + 14) / 60
        rows = [(START, "[B]Start the quiz[/B]", ""),
                (LENGTH, "Length", "%s, about %d min" % (LENGTH_NAMES[o["length"]], round(minutes))),
                (EACH, "Questions a round", str(o["questions"])),
                (TIME, "Time to answer", "%d seconds" % o["seconds"]),
                (TEAMS, "Teams", "Red against Blue" if o["teams"] else "Off")]
        if o["teams"]:
            rows.append((SHUFFLE, "Shuffle the teams", ""))
        rows += [(SUBJECTS, "Categories", "%d of %d" % (len(o["categories"]), len(CATEGORIES))),
                 (PICTURES, "Picture round", ON[o["pictures"]]), (PLAYERS, "Players", str(len(people))),
                 (PIN, "Host PIN for phones", ""), (TUNES, "Music", o["music"].title()),
                 (SOUNDS, "Sound effects", ON[o["sounds"]]), (CLOSE, "Close", "")]
        self._fill(MENU, rows, "menu")
        self._text(202, "%d player%s in" % (len(people), "" if len(people) == 1 else "s") if people else "Who's playing?")
        self._text(203, "Choose Start the quiz when everybody's here." if people else
                   "Scan the code with your phone to join.")
        for i in range(LOBBY_SLOTS):
            p = people[i] if i < len(people) else None
            for base in (2100, 2120, 2140, 2160):
                self._seen(base + i, bool(p))
            if p:
                self._tint(2100 + i, TEAM_COLOURS[p["team"] if o["teams"] else ""])
                self._image(2120 + i, self._face(p))
                self._text(2140 + i, p["name"])
                self._text(2160 + i, p["level"].title())
        more = len(people) - LOBBY_SLOTS
        self._text(204, "and %d more" % more if more > 0 else "")

    def _strip(self):
        g = self.game
        self._text(601, "Round %d of %d:  %s%s" % (g.round + 1, len(g.plan), g.round_name(),
                                                    ", double points" if g.double() else ""))
        team, o = g.scores(), g.options
        self._text(602, ("Question %d of %d" % (min(g.number + 1, o["questions"]), o["questions"]) if g.phase in ("question", "reveal") else "")
                   + ("     Red %d   Blue %d" % (team["red"], team["blue"]) if team else ""))

    def _draw_round(self):
        g = self.game
        self._strip()
        self._text(601, "")
        self._text(602, "")
        self._text(611, "Round %d of %d" % (g.round + 1, len(g.plan)))
        self._text(612, g.round_name())
        self._text(613, "Double points!" if g.double() else "%d questions" % g.options["questions"])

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
            for i, option in enumerate(q["options"]):
                right = over and i == q["right"]
                self._text(base + 20 + i, "[B]%s[/B]    %s" % ("ABCD"[i], option))
                self._tint(base + 10 + i, RIGHT if right else "50" + COLOURS[i][2:] if over else COLOURS[i])
                self._seen(base + 30 + i, right)
        people = g.ranking()
        for i in range(SLOTS):
            p = people[i] if i < len(people) else None
            for b in (2200, 2220, 2240, 2260, 2280):
                self._seen(b + i, bool(p))
            if not p:
                continue
            a = g.answers.get(p["id"])
            self._tint(2200 + i, TEAM_COLOURS[p["team"] if g.options["teams"] else ""])
            self._image(2220 + i, self._face(p))
            self._text(2240 + i, p["name"])
            self._text(2260 + i, ("+%d" % a["points"] if a and a["right"] else "0") if over else
                       "Answered" if a else str(p["points"]))
            self._image(2280 + i, os.path.join(self.media, "tick.png" if a and a["right"] else "cross.png") if over else "")
        self._clock()
        self._go("question%d" % n)

    def _rows(self, base, count, people):
        places = self.game.places()
        for i in range(count):
            p = people[i] if i < len(people) else None
            for b in range(base, base + 100, 20):
                self._seen(b + i, bool(p))
            if p:
                self._tint(base + i, TEAM_COLOURS[p["team"] if self.game.options["teams"] else ""])
                self._text(base + 20 + i, str(places[p["id"]]))
                self._image(base + 40 + i, self._face(p))
                self._text(base + 60 + i, p["name"])
                self._text(base + 80 + i, str(p["points"]))

    def _draw_scores(self):
        g = self.game
        self._strip()
        team, people = g.scores(), g.ranking()
        self._text(701, "Red %d   Blue %d   [COLOR FF9FB0CF](average a player)[/COLOR]" % (team["red"], team["blue"])
                   if team else "How it stands")
        self._rows(2300, ROWS, people)
        self._text(702, "and %d more" % (len(people) - ROWS) if len(people) > ROWS else "")

    def _draw_end(self):
        g = self.game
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
        left = g.left() if g.phase == "question" else 0
        width = max(1, int(1780 * left / g.options["seconds"]))
        if width != self.bar:
            self.bar = width
            self.getControl(620).setWidth(width)
        if g.phase == "question" and not g.paused and 0 < left <= 5 and int(left) != self.ticked:
            self.ticked = int(left)
            self._play("tick")
        elif left > 5:
            self.ticked = -1

    def _play(self, name):
        if self.game.options["sounds"]:
            xbmc.playSFX(os.path.join(self.path, "resources", "sounds", name + ".wav"), True)

    def _tunes(self):
        g = self.game
        return {"lobby": ("lobby",), "end": ("winner",)}.get(g.phase) or (("final",) if g.double() else music.QUIZ)

    def follow(self, monitor, mixing, tunes):
        """Moves the game along and shows it, until the window closes."""
        kept, awake = 0, 0
        while not self.stopping.wait(0.1):
            if monitor.abortRequested():
                self.leave()
                return
            try:
                self.game.tick()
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
                mixing.follow(self.game.options["sounds"])
                tunes.follow(self._tunes(), self.game.options["music"], self.game.paused)
                while self.game.events:
                    event = self.game.events.popleft()
                    self._play({"round": "fanfare", "end": "cheer"}.get(event, event))
                if time.time() - awake > 1:
                    awake = time.time()
                    # OK can only pause and carry on while the button for it has the focus
                    if self.game.phase not in ("lobby", "end") and not self.busy and self.getFocusId() != NOWHERE:
                        self.setFocusId(NOWHERE)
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
        elif what in (TEAMS, PICTURES, SOUNDS):
            name = {TEAMS: "teams", PICTURES: "pictures", SOUNDS: "sounds"}[what]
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
    game = Game(Bank(resources, folder), folder)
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
        follower = threading.Thread(target=table.follow, args=(monitor, mixing, tunes), daemon=True)
        follower.start()
        table.doModal()
        table.stopping.set()
        follower.join(3)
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
