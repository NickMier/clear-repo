# -*- coding: utf-8 -*-
"""The karaoke screen on the TV."""
import os
import random
import re
import threading
import time

import xbmc
import xbmcaddon
import xbmcgui
import xbmcvfs

from . import clear_search, qr, selfies, server, sharing, songs, sounds
from .conductor import BACK, PLAY, Conductor, log, score_line
from .crowd import MAX_GROUP, together
from .party import Party, PartyError
from .youtube import SearchError, YouTube, is_duet

ADDON_ID = "script.clearkaraoke"
RUNNING, QUIET, AGAIN = "clearkaraoke.running", "clearkaraoke.quiet", "clearkaraoke.again"
MENU, QUEUE = 100, 200
FIND, BROWSE, FAVOURITES, SUNG, SONG, CARRY_ON, SKIP, HOST, FINISH, SURPRISE, RECAP, VOTE, WALL = range(13)
CONTEXT = 117
NEW_SINGER, TOGETHER = "Someone else...", "Several people together..."
BACKGROUND = ["Lyric videos", "Music videos", "Karaoke versions"]
CHRISTMAS = ["Automatic (1 Dec to 6 Jan)", "On", "Off"]
WHEEL = ["Never", "Now and then", "Every song"]


def score(song):
    return "%g out of 5" % song["stars"] if song.get("votes") else ""


class Ending(xbmcgui.WindowXMLDialog):
    """Star of the night and who sang what."""

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, night=None, qr="", code="", faces=()):
        super().__init__(*args)
        self.faces = faces
        self.night, self.qr, self.code = night, qr, code

    def onInit(self):
        star, sung = self.night["star"], self.night["songs"]
        singers = len({s["singer"].casefold() for s in sung})
        self.getControl(15).setLabel("Star of the night" if star else "That's a wrap!")
        self.getControl(10).setLabel(star["singer"] if star else "%d song%s" % (len(sung), "" if len(sung) == 1 else "s"))
        self.getControl(11).setLabel(star["title"] if star else "")
        self.getControl(13).setLabel("%s from %d vote%s" % (score(star), star["votes"], "" if star["votes"] == 1 else "s")
                                     if star else "from %d singer%s" % (singers, "" if singers == 1 else "s"))
        self.getControl(20).setImage(self.qr)
        self.getControl(21).setLabel("Code  [B]%s[/B]" % self.code)
        for i, picture in enumerate(self.faces):
            self.getControl(41 + i).setImage(picture, False)
        scores = self.night.get("scores")
        if scores:
            first, second = sorted(scores, key=lambda t: -scores[t])
            self.getControl(14).setLabel("%s team wins, %d to %d!" % (first.title(), scores[first], scores[second])
                                         if scores[first] != scores[second] else "Red and Blue tie on %d!" % scores[first])
        self.getControl(200).addItems([xbmcgui.ListItem(
            "%s - %s" % (s["singer"], s["title"]), "%g out of 5" % s["stars"] if s["votes"] else "", offscreen=True) for s in sung])
        self.setFocusId(30)

    def onClick(self, control_id):
        if control_id == 30:
            self.close()

    def onAction(self, action):
        if action.getId() in BACK:
            self.close()


class Wall(xbmcgui.WindowXMLDialog):
    """Tonight's selfies."""

    PLACES = 14

    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, photos=None, qr="", code="", wanted=None):
        super().__init__(*args)
        self.photos, self.qr, self.code, self.wanted = photos, qr, code, wanted
        self.closed = threading.Event()

    def onInit(self):
        self.getControl(20).setImage(self.qr)
        self.getControl(21).setLabel("Code  [B]%s[/B]" % self.code)
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self):
        shown, first, turned = None, 0, time.time()
        while not self.closed.is_set() and self.wanted():
            photos = self.photos()
            if len(photos) > self.PLACES and time.time() - turned > 10:  # more than fit: the next lot
                first, turned = (first + self.PLACES) % len(photos), time.time()
            page = (photos + photos)[first:first + min(self.PLACES, len(photos))]
            if page != shown:
                shown = page
                for i in range(self.PLACES):
                    name, picture = page[i] if i < len(page) else ("", "")
                    self.getControl(101 + i).setImage(picture, False)
                    self.getControl(201 + i).setLabel(name)
            self.closed.wait(0.5)
        self.leave()

    def leave(self):
        if not self.closed.is_set():
            self.closed.set()
            self.close()

    def onAction(self, action):
        if action.getId() in BACK or action.getId() == 7:
            self.leave()


class Home(xbmcgui.WindowXML):
    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, party=None, youtube=None, conductor=None, host=None, picture=""):
        super().__init__(*args)
        self.party, self.youtube, self.conductor, self.server, self.picture = party, youtube, conductor, host, picture
        self.busy = False
        self.drawn = self.joined = None
        self.menu = []
        self.rows = []
        self.last_singer = ""
        self.path = ""
        self.ideas = []
        self.top = ""
        self.waiting_selfies = ""
        self.name = ""  # what to type on a phone that can't scan; made on the home network's DNS
        self.sharing = None

    # -- drawing ----------------------------------------------------------
    def onInit(self):
        self.getControl(300).setImage(self.picture)
        self.getControl(301).setLabel("Scan to add a song")
        self.getControl(302).setLabel(self.server.address(self.name) if self.name else "")
        self.getControl(303).setLabel("Party code  [B]%s[/B]" % self.server.code)
        self.drawn = None
        self.draw()
        self.setFocusId(MENU)

    def draw(self):
        p = self.party
        with p.lock:
            now, queue, pending, held = p.current or p.filler, list(p.queue), list(p.pending), p.held
            key = (p.version, self.conductor.playing)
            if key == self.drawn:
                return
            self.drawn = key
        menu = [(FIND, "Find a song"), (BROWSE, "Browse songs"), (SURPRISE, "Surprise me"),
                (FAVOURITES, "Favourites"), (SUNG, "Sung before")]
        if not p.ballot and any(q["device"] for q in p.players.values()):
            menu.append((VOTE, "Crowd picks a song"))
        if self.conductor.playing:
            menu.append((SONG, "Back to the song"))
        if held and queue:
            menu.append((CARRY_ON, "Carry on singing"))
        if now:
            menu.append((SKIP, "Skip this song"))
        if p.photos:
            menu.append((WALL, "Selfie wall"))
        waiting = len(pending) + len(p.to_check())
        menu += [(HOST, "Host controls" + (" (%d to approve)" % waiting if waiting else "")),
                 (RECAP, "Party recap"), (FINISH, "Finish karaoke")]
        self.top = self._top()
        self.getControl(202).setLabel(self.top)
        if menu != self.menu:
            control = self.getControl(MENU)
            at = self.menu[control.getSelectedPosition()][0] if self.menu else FIND
            self.menu = menu
            control.reset()
            control.addItems([xbmcgui.ListItem(label, offscreen=True) for _what, label in menu])
            control.selectItem(next((i for i, m in enumerate(menu) if m[0] == at), 0))
        control = self.getControl(QUEUE)
        chosen = control.getSelectedPosition()
        chosen_id = self.rows[chosen]["id"] if 0 <= chosen < len(self.rows) else None
        if self.getFocusId() == QUEUE and not queue:
            self.setFocusId(MENU)
        self.rows = queue
        control.reset()
        control.addItems([xbmcgui.ListItem(e["title"], e["singer"] + (" (+%d asked)" % len(e["asking"]) if e["singers"] and e["asking"]
                                                                      else ""), offscreen=True) for e in queue])
        if chosen_id:
            control.selectItem(next((i for i, e in enumerate(queue) if e["id"] == chosen_id), 0))
        self.getControl(201).setLabel("Paused. Choose Carry on singing when you're ready." if held and queue else
                                      "Random song: %s" % ("can you guess it?" if p.secret() else
                                                          now["title"] + (" (%s)" % now["year"] if now.get("year") else ""))
                                      if now and now is p.filler else
                                      "Singing now: %s - %s" % (now["singer"], now["title"]) if now else
                                      "Up next" if queue else "Choose Finish karaoke to see the star of the night."
                                      if p.final == "done" else "No songs yet. Scan the code or find a song.")

    def welcome(self):
        """'Ava just joined!', everybody who came in the last moment together."""
        names = []
        while self.party.arrivals:
            names.append(self.party.arrivals.popleft())
        if names:
            text = "%s just joined!" % together(names) if len(names) < 4 else "%d people just joined!" % len(names)
            if xbmc.getCondVisibility("Window.IsActive(fullscreenvideo)"):
                xbmcgui.Dialog().notification("ClearKaraoke", text, time=2500, sound=False)
            self.joined = (text, time.time() + 5)
        elif self.joined and time.time() > self.joined[1]:
            self.joined = None
        top = self._top()
        if top != self.top:
            self.top = top
            self.getControl(202).setLabel(top)

    def _top(self):
        """The line above the queue: who just joined, else the scores and last orders."""
        if self.joined:
            return self.joined[0]
        return "     ".join(t for t in (score_line(self.party.scores()), self.party.last_line()) if t)

    def suggest(self):
        """Something to look at while the queue is empty."""
        empty = not self.rows and not self.party.current
        for control, (song, artist) in zip((502, 504, 506), random.sample(self.ideas, 3) if empty else [("", "")] * 3):
            self.getControl(control).setLabel(song)
            self.getControl(control + 1).setLabel(artist)
        self.getControl(501).setLabel("How about one of these?" if empty else "")

    # -- choosing ---------------------------------------------------------
    def onClick(self, control_id):
        if self.busy:
            return
        self.busy = True
        try:
            if control_id == MENU:
                self._menu(self.menu[self.getControl(MENU).getSelectedPosition()][0])
            elif control_id == QUEUE:
                self._entry()
        except (PartyError, SearchError) as exc:
            xbmcgui.Dialog().ok("ClearKaraoke", str(exc))
        finally:
            self.busy = False
        if not self.conductor.stopping.is_set():
            self.draw()

    def onAction(self, action):
        self.conductor.touched()
        if action.getId() in BACK and not self.busy:
            self._finish()
        elif action.getId() in PLAY and self.party.held and self.party.queue:
            self.conductor.carry_on()
        elif action.getId() == CONTEXT and self.getFocusId() == QUEUE:
            self.onClick(QUEUE)

    def _menu(self, what):
        if what == FIND:
            text = clear_search.ask("Find a song or artist", suggest=self.youtube.suggest, addon_id=ADDON_ID)
            if text:
                self._versions(text)
        elif what == BROWSE:
            self._browse()
        elif what == FAVOURITES:
            self._known("Favourites", self.party.favourites, "Nothing here yet. Tap the star beside a song on a phone.")
        elif what == SUNG:
            self._known("Sung before", self.party.allowed(self.party.sung), "Songs you've sung will be listed here.")
        elif what == SONG:
            xbmc.executebuiltin("ActivateWindow(fullscreenvideo)")
        elif what == CARRY_ON:
            self.conductor.carry_on()
        elif what == SURPRISE:
            self._surprise()
        elif what == RECAP:
            self._recap()
        elif what == SKIP:
            self.conductor.skip()
        elif what == VOTE:
            self.conductor.crowd_vote()
            if self.conductor.playing:
                xbmcgui.Dialog().notification("ClearKaraoke", "Phones can vote for the next song now")
        elif what == WALL:
            p, c = self.party, self.conductor
            window = Wall("ClearKaraokeWall.xml", self.path, "Default", "1080i", photos=p.wall, qr=self.picture,
                          code=self.server.code, wanted=lambda: not c.stopping.is_set() and not p.ballot and (
                              c.playing or p.held or not p.queue))
            window.doModal()
            window.closed.set()
        elif what == HOST:
            self._host()
        elif what == FINISH:
            self._finish()

    @staticmethod
    def _pick(heading, songs_, detail):
        rows = []
        for s in songs_:
            row = xbmcgui.ListItem(s["title"], detail(s), offscreen=True)
            if s["v"]:
                row.setArt({"icon": "https://i.ytimg.com/vi/%s/mqdefault.jpg" % s["v"]})
            rows.append(row)
        at = xbmcgui.Dialog().select(heading, rows, useDetails=True, preselect=0 if songs_[0]["v"] else 1)
        return songs_[at] if at >= 0 else None

    def _versions(self, text, duet=False):
        xbmc.executebuiltin("ActivateWindow(busydialognocancel)")
        try:
            found = self.youtube.search(text, duet)
        finally:
            xbmc.executebuiltin("Dialog.Close(busydialognocancel,true)")
        if not found:
            raise SearchError("No karaoke versions found for %s." % text)
        if not duet and not is_duet(text):
            found = [{"v": "", "title": "Look for duets", "channel": "Versions for two singers first"}] + found
        song = self._pick(text, found, lambda s: s["channel"])
        if song and not song["v"]:
            self._versions(text, True)
        elif song:
            self._add(song)

    def _busy(self, what):
        xbmc.executebuiltin("ActivateWindow(busydialognocancel)")
        try:
            return what()
        finally:
            xbmc.executebuiltin("Dialog.Close(busydialognocancel,true)")

    def _surprise(self):
        choice = xbmcgui.Dialog().select("Surprise me", ["Pick a song for me", "Dare someone"])
        if choice == 1:
            singer, song = self._busy(self.conductor.dare)
            xbmcgui.Dialog().notification("ClearKaraoke", "%s has to sing %s!" % (singer, song["title"]), time=5000)
        while choice == 0:
            song = self._busy(lambda: self.conductor.surprise() or self.conductor.surprise())
            if not song:
                raise PartyError("Couldn't find one just now. Try again.")
            answer = xbmcgui.Dialog().yesnocustom("How about this?", song["title"], customlabel="Cancel",
                                                  nolabel="Another", yeslabel="Sing it")
            if answer == 1:
                return self._add(song)
            if answer != 0:
                return None

    def _recap(self):
        nights = [n for n in self.party.parties if n.get("songs")]
        if not nights:
            raise PartyError("Who sang what will be listed here once somebody has sung.")
        names = ["%s: %d song%s%s" % (time.strftime("%d %b %Y", time.localtime(n["at"])), len(n["songs"]),
                                      "" if len(n["songs"]) == 1 else "s",
                                      ". Star of the night: %s, %s" % (n["star"]["singer"], score(n["star"]))
                                      if n.get("star") else "") for n in nights]
        at = xbmcgui.Dialog().select("Party recap", names)
        if at >= 0:
            xbmcgui.Dialog().select(names[at], [xbmcgui.ListItem(
                "%s: %s" % (s["singer"], score(s)) if s.get("votes") else s["singer"], s["title"], offscreen=True) for s in nights[at]["songs"]], useDetails=True)

    def _browse(self):
        lists = songs.lists(time.localtime().tm_mon)
        while True:
            at = xbmcgui.Dialog().select("Browse songs", [l["name"] for l in lists])
            if at < 0:
                return
            names = lists[at]["songs"]
            which = xbmcgui.Dialog().select(lists[at]["name"], ["%s - %s" % (s, a) for s, a in names])
            if which >= 0:
                return self._versions("%s %s" % tuple(names[which]), lists[at]["name"] == "Duets")

    def _known(self, heading, listed, nothing):
        if not listed:
            raise PartyError(nothing)
        song = self._pick(heading, list(listed), lambda s: s.get("singer") or s.get("channel", ""))
        if song:
            self._add(song)

    def _singer(self):
        """Names of everybody singing the next song, picked with the remote; empty when cancelled."""
        names = self.party.singers()
        if names:
            if self.last_singer in names:
                names.insert(0, names.pop(names.index(self.last_singer)))
            extra = [NEW_SINGER, TOGETHER] if len(names) > 1 else [NEW_SINGER]
            at = xbmcgui.Dialog().select("Who's singing?", extra + names, preselect=len(extra))
            if at < 0:
                return []
            if at >= len(extra):
                return [names[at - len(extra)]]
            if extra[at] == TOGETHER:
                several = xbmcgui.Dialog().multiselect("Who's singing? Up to %d" % MAX_GROUP, names) or []
                return [names[i] for i in several]
        name = clear_search.ask("Who's singing?", history=names, addon_id=ADDON_ID, button="Enter", recent="Singers")
        return [name.title() if name.islower() else name] if name else []

    def _add(self, song):
        names = self._singer()
        if not names:
            return
        if len(names) > 1 and not is_duet(song["title"]):
            try:
                duet = self._busy(lambda: self.youtube.duet_of(song))
            except SearchError:
                duet = None
            if duet and xbmcgui.Dialog().yesno("There's a duet version", duet["title"], nolabel="Keep mine",
                                               yeslabel="Use the duet"):
                song = duet
        self.party.add(song, None, "tv", host=True, people=[self.party.person(n) for n in names])
        self.last_singer = names[0]
        singer = together(names)
        xbmcgui.Dialog().notification("ClearKaraoke", "%s: %s" % (singer, song["title"]), time=3000, sound=False)

    def _entry(self):
        at = self.getControl(QUEUE).getSelectedPosition()
        if not 0 <= at < len(self.rows):
            return
        entry = self.rows[at]
        choice = xbmcgui.Dialog().contextmenu(["Sing this next", "Move up", "Move down", "Remove",
                                                "Don't use this video again"])
        if choice in (0, 1, 2):
            self.party.move(entry["id"], ("top", "up", "down")[choice])
        elif choice == 3:
            self.party.remove(entry["id"], host=True)
        elif choice == 4:
            self._never(entry["id"])

    def _never(self, entry_id=""):
        if not xbmcgui.Dialog().yesno("Don't use this video again?", "It won't come up in searches any more. Another version "
                                      "is used instead if there is one.", nolabel="Keep it", yeslabel="Cross it off"):
            return
        said = self._busy(lambda: self.conductor.never(entry_id))
        xbmcgui.Dialog().notification("ClearKaraoke", said, time=4000, sound=False)

    # -- host -------------------------------------------------------------
    def _host(self):
        at = 0
        while True:
            p, o = self.party, self.party.options
            rows = []
            for e in list(p.pending):
                rows.append(("Approve: %s - %s" % (e["singer"], e["title"]), lambda e=e: self._decide(e)))
            for c in p.to_check():
                rows.append(("Check: %s, %s" % (c["name"], c["text"] or "selfie"), lambda c=c: self._check(c)))
            if self.conductor.playing:
                rows.append(("Don't use this video again", self._never))
            on = {True: "On", False: "Off"}
            rows += [
                ("Host PIN for phones: hidden", self._pin),
                ("Take turns fairly: %s" % on[o["turns"]], lambda: p.set_option("turns", not o["turns"])),
                ("Approve requests first: %s" % on[o["approve"]], lambda: p.set_option("approve", not o["approve"])),
                ("Stop new requests: %s" % on[o["locked"]], lambda: p.set_option("locked", not o["locked"])),
                ("Last orders: %s" % (p.last_clock() or "Off"), self._last_orders),
                ("Songs waiting per phone: %s" % (o["limit"] or "No limit"), self._limit),
                ("Players: %d" % len(p.players), self._players),
                ("Selfies: %d" % len(p.photos), self._selfies),
                ("Party games", self._games),
                ("Random songs when nobody's singing: %s" % on[o["random"]],
                 lambda: p.set_option("random", not o["random"])),
                ("Random songs are: %s" % BACKGROUND[o["background"]],
                 lambda: p.set_option("background", (o["background"] + 1) % 3)),
                ("Christmas songs only, for random songs: %s" % CHRISTMAS[o["christmas"]],
                 lambda: p.set_option("christmas", (o["christmas"] + 1) % 3)),
                ("Guess the random song, name at the end: %s" % on[o["guess"]],
                 lambda: p.set_option("guess", not o["guess"])),
                ("Videos not to use: %d" % len(p.banned), self._banned),
                ("Clear the queue", self._clear),
                ("Share lists between TVs: %s" % self._share_state(), self._share),
                ("Settings", lambda: xbmcaddon.Addon(ADDON_ID).openSettings()),
            ]
            at = xbmcgui.Dialog().select("Host controls", [r[0] for r in rows], preselect=min(at, len(rows) - 1))
            if at < 0:
                return
            rows[at][1]()

    def _games(self):
        at = 0
        while True:
            p, o, on = self.party, self.party.options, {True: "On", False: "Off"}

            def turn(name):
                return lambda: p.set_option(name, not o[name])

            rows = [("Red against Blue: %s" % on[o["teams"]], turn("teams")),
                    ("Wheel of doom: %s" % WHEEL[o["wheel"]], lambda: p.set_option("wheel", (o["wheel"] + 1) % 3)),
                    ("Crowd meter: %s" % on[o["meter"]], turn("meter")),
                    ("Golden buzzer: %s" % on[o["buzzer"]], turn("buzzer")),
                    ("Golden buzzers each: %s" % (o["buzzers"] or "No limit"), self._buzzers),
                    ("Sound effects: %s" % on[o["effects"]], turn("effects")),
                    ("Shout-outs: %s" % on[o["shouts"]], turn("shouts")),
                    ("Selfies: %s" % on[o["selfies"]], turn("selfies")),
                    ("Check shout-outs and selfies first: %s" % on[o["check"]], turn("check")),
                    ("Star votes: %s" % on[o["votes"]], turn("votes")),
                    ("Reactions: %s" % on[o["reactions"]], turn("reactions"))]
            if o["teams"]:
                rows.append(("Shuffle the teams", p.shuffle_teams))
            at = xbmcgui.Dialog().select("Party games", [r[0] for r in rows], preselect=min(max(at, 0), len(rows) - 1))
            if at < 0:
                return
            rows[at][1]()

    def _last_orders(self):
        first = (int(time.time()) // 900 + 2) * 900  # quarter hours, from at least 15 minutes ahead
        times = [time.strftime("%H:%M", time.localtime(first + 900 * i)) for i in range(28)]
        at = xbmcgui.Dialog().select("When should the last song start?", ["No last orders"] + times)
        if at >= 0:
            self.party.set_last(times[at - 1] if at else "")

    def _banned(self):
        while self.party.banned:
            listed = list(self.party.banned.items())[::-1]
            at = xbmcgui.Dialog().select("Videos not to use", [t for _v, t in listed])
            if at < 0:
                return
            if xbmcgui.Dialog().yesno("ClearKaraoke", "Allow this video again?[CR]%s" % listed[at][1]):
                self.party.unban(listed[at][0])
        xbmcgui.Dialog().ok("Videos not to use", "None. While a song is on, or from a song in the queue, choose Don't use "
                                                 "this video again.")

    def _buzzers(self):
        choices = [1, 2, 3, 5, 10, 0]
        at = xbmcgui.Dialog().select("Golden buzzers each, a night", [str(c or "No limit") for c in choices],
                                     preselect=choices.index(self.party.options["buzzers"])
                                     if self.party.options["buzzers"] in choices else 0)
        if at >= 0:
            self.party.set_option("buzzers", choices[at])

    def _check(self, item):
        photo = next((q for q in self.party.photos if q["id"] == item["id"]), None)
        if photo:
            row = xbmcgui.ListItem("Show it", "Choose this to put it on the TV", offscreen=True)
            row.setArt({"icon": photo["path"]})
            choice = xbmcgui.Dialog().select("%s's selfie" % item["name"], [row, xbmcgui.ListItem("Say no")], useDetails=True)
        else:
            choice = xbmcgui.Dialog().select("%s: %s" % (item["name"], item["text"]), ["Show it", "Say no"])
        if choice >= 0:
            self.party.decide(item["id"], choice == 0)

    def _selfies(self):
        while True:
            photos = [q for q in reversed(self.party.photos) if q["ok"]]
            if not photos:
                raise PartyError("No selfies yet. People take them on their phones.")
            rows = []
            for q in photos:
                row = xbmcgui.ListItem(q["name"], "Choose to take it off the wall", offscreen=True)
                row.setArt({"icon": q["path"]})
                rows.append(row)
            at = xbmcgui.Dialog().select("Selfies", rows, useDetails=True)
            if at < 0:
                return
            if xbmcgui.Dialog().yesno("ClearKaraoke", "Take %s's selfie off the wall?" % photos[at]["name"]):
                self.party.decide(photos[at]["id"], False)

    def _players(self):
        while True:
            people = list(self.party.players.values())
            if not people:
                raise PartyError("Nobody has joined yet. People join from their phones, or when you add a song for them.")
            at = xbmcgui.Dialog().select("Players", ["%s%s%s" % (
                q["name"], "" if q["device"] else " (no phone)",
                ", %s team" % q["team"].title() if self.party.options["teams"] and q["team"] else "") for q in people])
            if at < 0:
                return
            who = people[at]
            choice = xbmcgui.Dialog().select(who["name"], ["Change the name", "Remove from the party"])
            if choice == 0:
                name = clear_search.ask("New name", text=who["name"], addon_id=ADDON_ID, button="Enter")
                if name:
                    self.party.rename(who["id"], name)
            elif choice == 1 and xbmcgui.Dialog().yesno("ClearKaraoke", "Remove %s, and their songs?" % who["name"]):
                self.party.send_away(who["id"])

    def _decide(self, entry):
        choice = xbmcgui.Dialog().select("%s - %s" % (entry["singer"], entry["title"]), ["Approve", "Say no"])
        if choice == 0:
            self.party.approve(entry["id"])
        elif choice == 1:
            self.party.remove(entry["id"], host=True)

    def _pin(self):
        choice = xbmcgui.Dialog().select("Host PIN for phones", ["Show the PIN", "Change the PIN"])
        if choice == 0:
            xbmcgui.Dialog().ok("Host PIN for phones", "[B]%s[/B]" % self.party.pin)
        if choice != 1:
            return
        pin = xbmcgui.Dialog().input("New host PIN (4 to 8 numbers)", type=xbmcgui.INPUT_NUMERIC)
        if pin:
            self.party.set_pin(pin)
            self.server.hosts.clear()  # phones need the new PIN

    def _share_state(self):
        now = sharing.way()
        return sharing.SHORT[now] + (" (%s)" % self.sharing.note if now and self.sharing.note else "")

    def _share(self):
        dialog, addon = xbmcgui.Dialog(), xbmcaddon.Addon(ADDON_ID)
        choice = dialog.select("Share favourites and sung before", sharing.WAYS + ["Change the folder"],
                               preselect=sharing.way())
        if choice < 0:
            return
        if choice == sharing.OFF:
            addon.setSettingInt("share_way", sharing.OFF)
            return
        place = sharing.folder()
        if not place or choice == len(sharing.WAYS):
            known = sharing.found_folder()
            if known and dialog.yesno("Shared folder", "Use the ClearSync folder already set up on this TV?[CR]%s" %
                                      re.sub(r"//[^/@]*@", "//", known), nolabel="Choose another", yeslabel="Use it",
                                      defaultbutton=xbmcgui.DLG_YESNO_YES_BTN):
                place = known
            else:
                place = dialog.browseSingle(3, "Choose the ClearSync folder", "files")
            if not place:
                return
            addon.setSetting("share_folder", place)
        if choice < len(sharing.WAYS):
            addon.setSettingInt("share_way", choice)
        if sharing.way() == sharing.OFF:
            return
        self.sharing.sent, self.sharing.stamps = None, {}
        xbmc.executebuiltin("ActivateWindow(busydialognocancel)")
        try:
            worked = self.sharing.sync()
        finally:
            xbmc.executebuiltin("Dialog.Close(busydialognocancel,true)")
        if worked:
            dialog.notification("ClearKaraoke", "Lists shared")
        else:
            dialog.ok("ClearKaraoke", "That folder can't be used just now. Check the NAS is on and that Kodi can "
                                      "write to the folder. ClearKaraoke will keep trying.")

    def _limit(self):
        choices = [1, 2, 3, 5, 10, 0]
        at = xbmcgui.Dialog().select("Songs waiting per phone", [str(c or "No limit") for c in choices])
        if at >= 0:
            self.party.set_option("limit", choices[at])

    def _clear(self):
        if self.party.queue and xbmcgui.Dialog().yesno("ClearKaraoke", "Remove every song from the queue?"):
            self.party.clear()

    def _finish(self):
        was, self.busy = self.busy, True
        waiting = len(self.party.queue)
        text = "Finish karaoke?" + (" %d song%s still waiting." % (waiting, " is" if waiting == 1 else "s are")
                                    if waiting else "")
        choice = xbmcgui.Dialog().yesnocustom("ClearKaraoke", text, customlabel="Close for now", nolabel="Keep singing",
                                              yeslabel="Finish")
        if choice == 2:  # everything stays, to carry on with the next time karaoke opens
            on = self.party.current
            self.conductor.stopping.set()
            if self.conductor.playing:
                self.conductor.stop()
            if self.conductor.thread:
                self.conductor.thread.join(6)
            if on and all(s["id"] != on["id"] for s in self.party.night["songs"]) and on not in self.party.queue:
                self.party.queue.insert(0, on)
            self.party.current = None
            self.close()
        elif choice == 1:
            self.conductor.stopping.set()
            if self.conductor.playing:
                self.conductor.stop()
            if self.conductor.thread:
                self.conductor.thread.join(6)  # it notes the last song down
            night = self.party.finish()
            self.party.sound("fanfare")
            star = night["star"]
            faces = [self.party.photo_of(self.party.named(n)) for n in star["names"]] if star else []
            if night["songs"]:
                ending = Ending("ClearKaraokeEnd.xml", self.path, "Default", "1080i", night=night, qr=self.picture,
                                code=self.server.code, faces=[f for f in faces if f][:2])
                ending.doModal()
                del ending
            selfies.offer(self.party, self.waiting_selfies)
            self.close()
        else:
            self.busy = was


def run():
    """Opened from the menu. An earlier karaoke may still be settling out of sight (see below): then that one opens
    again, rather than a second one starting just as it ends."""
    desktop = xbmcgui.Window(10000)
    if time.time() - float(desktop.getProperty(QUIET) or 0) < 3:
        desktop.setProperty(AGAIN, "1")
        return
    while karaoke():
        pass


def karaoke():
    """One opening. True when it should open again."""
    addon = xbmcaddon.Addon(ADDON_ID)
    desktop = xbmcgui.Window(10000)
    if time.time() - float(desktop.getProperty(RUNNING) or 0) < 5:  # open already, perhaps behind the song
        xbmcgui.Dialog().notification("ClearKaraoke", "Karaoke is already open. Press Back to return to it.")
        return
    if not xbmc.getCondVisibility("System.HasAddon(plugin.video.clearyoutube)"):
        xbmcgui.Dialog().ok("ClearKaraoke", "ClearKaraoke plays its songs through ClearYouTube.[CR]"
                                            "Install ClearYouTube from ClearRepo first.")
        return
    path = addon.getAddonInfo("path")
    folder = xbmcvfs.translatePath(addon.getAddonInfo("profile"))
    party, youtube = Party(folder), YouTube()
    mixing = sounds.Mixing(folder)
    aside = os.path.join(folder, "keep-selfies")
    was = party.unfinished()
    if was:
        people = [q["name"] for q in was["players"].values()]
        sung, waiting = len(was["night"]["songs"]), len(was["queue"])
        said = "%d song%s sung, %d waiting." % (sung, "" if sung == 1 else "s", waiting)
        if people:
            said = "%s. %s" % (together(people[:4] + (["others"] if len(people) > 4 else [])), said)
        if xbmcgui.Dialog().yesno("Carry on with the party?", said, nolabel="Start a new one", yeslabel="Carry on",
                                  defaultbutton=xbmcgui.DLG_YESNO_YES_BTN):
            party.restore(was)
        else:
            party.photos = [q for q in was["photos"] if os.path.exists(q["path"])]
            selfies.offer(party, aside)
            party.photos, was = [], None
    if not was:
        party.forget()
    youtube.allowed = party.allowed
    options = {"countdown": addon.getSettingInt("countdown"), "overlay": addon.getSettingBool("overlay"),
               "qr_style": addon.getSettingInt("qr_style")}
    ideas = [tuple(s) for one in songs.lists(time.localtime().tm_mon) for s in one["songs"]]
    conductor = Conductor(party, youtube, path, options, ideas=["%s %s" % i for i in ideas],
                          names={"%s %s" % i: i for i in ideas})
    with open(os.path.join(path, "resources", "web", "index.html"), "rb") as f:
        page = f.read()
    with open(os.path.join(path, "resources", "clearkaraoke-icon-2.png"), "rb") as f:
        icon = f.read()
    try:
        phones = server.Server(party, youtube, conductor, songs.lists(time.localtime().tm_mon), page,
                               addon.getSettingInt("port"), icon, code=was["code"] if was else "",
                               hosts=was["hosts"] if was else ())
    except OSError as exc:
        log("phone page not started: %r" % exc, xbmc.LOGERROR)
        xbmcgui.Dialog().ok("ClearKaraoke", "The page for phones couldn't start. Try another port in the settings.")
        return
    monitor, share = xbmc.Monitor(), sharing.Sharing(party)
    try:
        # The QR code holds the IP address, not the name: it works before the name exists, and on phones that
        # use their own DNS
        address = "http://%s/#%s" % (phones.address(server.local_ip()), phones.code)
        picture = qr.image(address, folder)
        home = Home("ClearKaraoke.xml", path, "Default", "1080i", party=party, youtube=youtube, conductor=conductor,
                    host=phones, picture=picture)
        conductor.user_busy = lambda: home.busy
        home.sharing, home.waiting_selfies = share, aside
        threading.Thread(target=selfies.send, args=(aside,), daemon=True).start()  # any the NAS missed last time
        home.name = re.sub(r"[^A-Za-z0-9.-]", "", addon.getSetting("name"))[:40]
        share.begin()
        home.path, home.ideas = path, ideas
        conductor.idle_details = {"name": phones.address(home.name) if home.name else "", "code": phones.code,
                                  "ideas": ideas}
        desktop.setProperty(RUNNING, str(time.time()))
        conductor.begin(picture, os.path.join(path, "resources", "skins", "Default", "media", "clear_white.png"),
                        phones.code)
        log("open for phones on port %d" % phones.port)

        def keep_fresh():
            ticks = 0
            while not conductor.stopping.wait(1):
                if monitor.abortRequested():
                    conductor.stopping.set()
                    home.close()
                    return
                desktop.setProperty(RUNNING, str(time.time()))
                try:
                    mixing.follow(party.options["effects"])
                    party.note_down(phones.code, phones.hosts)
                    if home.drawn is not None:
                        home.welcome()
                        home.draw()
                        if ticks % 10 == 0 or home.rows or party.current:
                            home.suggest()
                        ticks += 1
                except RuntimeError:
                    pass  # the window is changing

        fresh = threading.Thread(target=keep_fresh, daemon=True)
        fresh.start()
        home.doModal()
        conductor.stopping.set()
        fresh.join(3)
    finally:
        conductor.stopping.set()
        conductor.end()
        phones.close()
        mixing.put_back(monitor.abortRequested())
        if party.over:
            party.forget()
        else:
            party.note_down(phones.code, phones.hosts)
        sounds.forget_pictures(party.photo_folder)
        desktop.clearProperty(RUNNING)
        # Everything is closed by now. Ending at the same moment as Kodi starts or ends ClearYouTube's Python can
        # crash Kodi on Python 3.12 (python/cpython issue 116510), so let that settle out of sight first.
        quiet = time.time() + 12
        if share.thread.is_alive():
            share.end()
        again = ""
        while not again and time.time() < quiet and not monitor.waitForAbort(0.5):
            desktop.setProperty(QUIET, str(time.time()))
            again = desktop.getProperty(AGAIN)
        desktop.clearProperty(QUIET)
        desktop.clearProperty(AGAIN)
    return bool(again)
