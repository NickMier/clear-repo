# -*- coding: utf-8 -*-
"""The quiz: who is playing, what is asked, who scores. No Kodi in here, so it can be tested on its own.

The phases go lobby > (round > (question > reveal) x 5 > scores) x rounds > end. tick() moves them along."""
import collections
import json
import os
import random
import secrets
import threading
import time
import unicodedata

from .questions import CATEGORIES, LEVELS, PICTURES, USUAL

FACES = ("star", "rock", "queen", "cool", "cat", "dog", "unicorn", "alien", "robot", "ghost", "fox", "santa")
TEAMS = ("red", "blue")
MAX_PLAYERS = 40
QUESTIONS = (5, 8, 10)  # a round
LENGTHS = {"quick": 1, "normal": 3, "long": 5, "all": 0}  # category rounds, before the picture round and the final.
# 0: every category that is ticked
MUSIC = ("off", "quiet", "normal", "loud")
SECONDS = (15, 20, 30)
HEAD_START = {"easy": 5, "medium": 3, "hard": 3}  # seconds to read before points start to drop
FULL, LEAST = 1000, 500  # points for a right answer: straight away, at the last moment
TIMES = {"round": 5, "reveal": 7, "scores": 9}
AWAY = 30  # a phone not heard from for this long isn't waited for
LARGEST_PHOTO = 400 * 1024
CARRY_ON_FOR = 12 * 3600


class GameError(Exception):
    """Something to tell the person, in words."""


def plain(text, length):
    """One tidy line without emojis: Kodi's fonts show those as empty boxes."""
    text = "".join(c for c in unicodedata.normalize("NFC", str(text or "")) if ord(c) < 0x2600
                   and unicodedata.category(c) not in ("So", "Cs", "Co", "Cn", "Cf", "Cc")
                   or 0x2C00 <= ord(c) < 0xFB00 and unicodedata.category(c)[0] == "L")
    return " ".join(text.replace("[", "(").replace("]", ")").split())[:length].strip()


def clean_jpeg(data):
    """The picture without its notes (where and when it was taken), or None when it isn't a sensible JPEG."""
    if len(data) > LARGEST_PHOTO or data[:3] != b"\xff\xd8\xff" or data[-2:] != b"\xff\xd9":
        return None
    out, at, sized = [b"\xff\xd8"], 2, False
    while at + 4 <= len(data):
        if data[at] != 0xFF:
            return None
        kind, length = data[at + 1], int.from_bytes(data[at + 2:at + 4], "big")
        part = data[at:at + 2 + length]
        if length < 2 or len(part) != 2 + length:
            return None
        if 0xC0 <= kind <= 0xCF and kind not in (0xC4, 0xC8, 0xCC):
            high, wide = int.from_bytes(part[5:7], "big"), int.from_bytes(part[7:9], "big")
            if not (32 <= high <= 1000 and 32 <= wide <= 1000):
                return None
            sized = True
        if kind == 0xDA:  # the picture itself, to the end
            return b"".join(out) + data[at:] if sized else None
        if not (0xE1 <= kind <= 0xEF or kind == 0xFE):
            out.append(part)
        at += 2 + length
    return None


class Game:
    def __init__(self, bank, folder, clock=time.monotonic):
        self.bank, self.folder, self.clock = bank, folder, clock
        self.lock = threading.Condition(threading.RLock())
        self.version = 1
        self.events = collections.deque(maxlen=10)  # sounds for the TV to play
        self.players = {}
        self.photo_folder = os.path.join(folder, "cleartrivia-selfies")
        self.pin = "%04d" % secrets.randbelow(10000)
        self.options = {"length": "normal", "questions": 5, "seconds": 20, "music": "normal", "teams": False, "pictures": True, "sounds": True,
                        "categories": list(USUAL)}
        try:
            with open(os.path.join(folder, "options.json"), encoding="utf-8") as f:
                for name, value in json.load(f).items():
                    self._option(name, value)
        except (OSError, ValueError, AttributeError, GameError):
            pass
        self.closed = False
        try:  # the categories as they came up, over all evenings, so that the ones that didn't come first next time
            with open(os.path.join(folder, "played.json"), encoding="utf-8") as f:
                self.played = [c for c in json.load(f) if c in CATEGORIES]
        except (OSError, ValueError, TypeError):
            self.played = []
        self._clear()

    def _clear(self):
        self.phase, self.paused, self.plan, self.round, self.number = "lobby", False, [], 0, 0
        self.now, self.answers, self.until, self.left_over = {}, {}, 0, 0

    def _changed(self):
        self.version += 1
        self.lock.notify_all()

    def wait(self, version, seconds):
        """Until something has changed since that version, or the time is up."""
        with self.lock:
            self.lock.wait_for(lambda: self.version != version or self.closed, seconds)

    def close(self):
        with self.lock:
            self.closed = True
            self.lock.notify_all()

    # -- people ------------------------------------------------------------
    def player(self, device):
        return next((p for p in self.players.values() if device and p["device"] == device), None)

    def seen(self, device):
        me = self.player(device)
        if me:
            me["seen"] = self.clock()

    def _here(self, p):
        return self.clock() - p["seen"] < AWAY

    def join(self, device, name, face="", level="", team=""):
        """A phone joins, or changes its name, picture, level or team."""
        name = plain(name, 14)
        if not name:
            raise GameError("Type your name first.")
        with self.lock:
            me = self.player(device)
            same = next((p for p in self.players.values() if p["name"].casefold() == name.casefold()), None)
            if same and same is not me:
                raise GameError("There's already a %s here. Add an initial?" % same["name"])
            if not me:
                if len(self.players) >= MAX_PLAYERS:
                    raise GameError("The game is full.")
                me = {"id": secrets.token_hex(4), "device": device, "face": "star", "level": "medium", "team": "",
                      "points": 0, "right": 0, "photo": "", "seen": self.clock()}
                self.players[me["id"]] = me
                self.events.append("join")
            me["name"] = name
            if face in FACES:
                me["face"] = face
            if level in LEVELS:
                me["level"] = level
            if team in TEAMS:
                me["team"] = team
            if self.options["teams"] and not me["team"]:
                me["team"] = self._smaller_team()
            self._changed()
            return me

    def _smaller_team(self):
        sizes = {t: sum(1 for p in self.players.values() if p["team"] == t) for t in TEAMS}
        return min(TEAMS, key=lambda t: sizes[t])

    def shuffle_teams(self):
        with self.lock:
            people = list(self.players.values())
            random.shuffle(people)
            for i, p in enumerate(people):
                p["team"] = TEAMS[i % 2]
            self._changed()

    def send_away(self, player_id):
        with self.lock:
            p = self.players.pop(player_id, None)
            if p:
                self._drop_photo(p)
                self.answers.pop(player_id, None)
                self._changed()

    def add_photo(self, device, data):
        data = clean_jpeg(data)
        with self.lock:
            me = self.player(device)
            if not me:
                raise GameError("Join the game first.")
            if not data:
                raise GameError("That picture didn't work. Try another one.")
            self._drop_photo(me)
            os.makedirs(self.photo_folder, exist_ok=True)
            # A new name each time, as Kodi remembers pictures by name
            path = os.path.join(self.photo_folder, secrets.token_hex(8) + ".jpg")
            with open(path, "wb") as f:
                f.write(data)
            me["photo"] = path
            self._changed()

    @staticmethod
    def _drop_photo(p):
        if p["photo"]:
            try:
                os.remove(p["photo"])
            except OSError:
                pass
            p["photo"] = ""

    def clear_photos(self):
        with self.lock:
            for p in self.players.values():
                self._drop_photo(p)

    # -- options -----------------------------------------------------------
    def _option(self, name, value):
        if name == "length" and value in LENGTHS or name == "seconds" and value in SECONDS or (
                name == "questions" and value in QUESTIONS) or name == "music" and value in MUSIC:
            pass
        elif name in ("teams", "pictures", "sounds"):
            value = value is True
        elif name == "categories" and isinstance(value, list):
            value = [c for c in CATEGORIES if c in value]
            if not value:
                raise GameError("Keep at least one category.")
        else:
            raise GameError("Unknown option.")
        self.options[name] = value

    def set_option(self, name, value):
        with self.lock:
            if name not in ("sounds", "music") and self.phase not in ("lobby", "end"):
                raise GameError("Finish this game first, then change that.")
            self._option(name, value)
            if name == "teams" and self.options["teams"]:
                for p in self.players.values():
                    if not p["team"]:
                        p["team"] = self._smaller_team()
            self._changed()
            try:
                with open(os.path.join(self.folder, "options.json"), "w", encoding="utf-8") as f:
                    json.dump(self.options, f)
            except OSError:
                pass

    # -- the host ----------------------------------------------------------
    def start(self):
        with self.lock:
            if self.phase not in ("lobby", "end"):
                raise GameError("A game is on already.")
            if not self.players:
                raise GameError("Nobody has joined yet. Scan the code on the TV with a phone.")
            for p in self.players.values():
                p["points"] = p["right"] = 0
            self._clear()
            self.plan = self._categories(self.rounds()) + ([PICTURES] if self.options["pictures"] else []) + ["final"]
            self._go("round")

    def rounds(self):
        """How many category rounds a game has."""
        count = LENGTHS[self.options["length"]]
        return count + (0 if self.options["pictures"] else 1) if count else len(self.options["categories"])

    def _categories(self, count):
        """The ones that haven't come up for longest, in any order. None twice before all have been."""
        names = []
        while len(names) < count:
            some = list(self.options["categories"])
            random.shuffle(some)
            some.sort(key=lambda c: self.played.index(c) if c in self.played else -1)
            some = some[:count - len(names)]
            self.played = [c for c in self.played if c not in some] + some
            random.shuffle(some)
            if len(some) > 1 and names and some[0] == names[-1]:
                some.append(some.pop(0))
            names += some
        try:
            with open(os.path.join(self.folder, "played.json"), "w", encoding="utf-8") as f:
                json.dump(self.played, f)
        except OSError:
            pass
        return names

    def pause(self, on=None):
        with self.lock:
            on = not self.paused if on is None else on
            if self.phase in ("lobby", "end") or on == self.paused:
                return
            if on:
                self.left_over = max(0.0, self.until - self.clock())
            else:
                self.until = self.clock() + self.left_over
            self.paused = on
            self._changed()

    def skip(self):
        """On to the next thing. A question that is skipped scores nothing."""
        with self.lock:
            if self.phase in ("lobby", "end"):
                return
            self.pause(False)
            if self.phase == "question":
                self.answers = {}
                self._after_question()
            else:
                self._next()

    def finish(self):
        """Ends the game early, with the scores as they are."""
        with self.lock:
            if self.phase not in ("lobby", "end"):
                if self.phase == "question":
                    self.answers = {}
                self.paused = False
                self._go("end")

    def lobby(self):
        with self.lock:
            for p in self.players.values():
                p["points"] = p["right"] = 0
            self._clear()
            self._changed()

    # -- playing -----------------------------------------------------------
    def tick(self):
        with self.lock:
            if self.paused or self.phase in ("lobby", "end"):
                return
            if self.clock() >= self.until:
                self._next()
            elif self.phase == "question" and self.until - self.clock() > 0.7:
                waiting = [p for p in self.players.values() if self._asked(p) and p["id"] not in self.answers and self._here(p)]
                if self.answers and not waiting:  # everybody has answered: a moment to see the last one land
                    self.until = self.clock() + 0.7

    def _go(self, phase, seconds=0):
        self.phase, self.until = phase, self.clock() + (seconds or TIMES.get(phase, 0))
        if phase == "round":
            self.events.append("round")
        if phase == "end":
            self.events.append("end")
            self.bank.save()
        self._changed()

    def _next(self):
        if self.phase == "scores":
            self.round, self.number = self.round + 1, 0
            self._go("round")
        elif self.phase == "round":
            self._ask()
        elif self.phase == "question":
            self._mark()
            self._go("reveal")
        elif self.phase == "reveal":
            self._after_question()

    def _after_question(self):
        self.number += 1
        if self.number < self.options["questions"]:
            self._ask()
        elif self.round + 1 < len(self.plan):
            self._go("scores")
        else:
            self._go("end")

    def _ask(self):
        name = self.plan[self.round]
        if name == "final":
            name = random.choice(self.options["categories"])
        people = [p for p in self.players.values() if self._here(p)] or list(self.players.values())
        levels = [l for l in LEVELS if any(p["level"] == l for p in people)] or ["medium"]
        self.now = {l: self.bank.pick(name, l) for l in levels}
        self.answers = {}
        for p in self.players.values():
            p["asked"] = p["level"] if p["level"] in self.now else levels[0]
        self.events.append("question")
        self._go("question", self.options["seconds"])

    def _asked(self, p):
        """The question this player has: by the level they had when it came up, also for somebody just in."""
        return self.now.get(p.get("asked") or p["level"])

    def answer(self, device, question_id, choice):
        with self.lock:
            me = self.player(device)
            if not me:
                raise GameError("Join the game first.")
            q = self._asked(me)
            left = self.until - self.clock()
            if self.phase != "question" or not q or q["id"] != question_id or left <= 0:
                raise GameError("Too late, time's up!")
            if self.paused:
                raise GameError("The game is paused.")
            if type(choice) is not int or not 0 <= choice < len(q["options"]):
                raise GameError("Tap one of the answers.")
            if me["id"] in self.answers:
                raise GameError("Your first answer counts.")
            me.setdefault("asked", me["level"])
            seconds = self.options["seconds"]
            for_speed = min(1.0, max(0.0, left / (seconds - HEAD_START[me["asked"]])))
            points = int(round((LEAST + (FULL - LEAST) * for_speed) / 10.0)) * 10 * (2 if self.double() else 1)
            self.answers[me["id"]] = {"choice": choice, "right": choice == q["right"],
                                      "points": points if choice == q["right"] else 0}
            self._changed()

    def _mark(self):
        for player_id, a in self.answers.items():
            p = self.players.get(player_id)
            if p:
                p["points"] += a["points"]
                p["right"] += a["right"]
        self.events.append("right" if any(a["right"] for a in self.answers.values()) else "wrong")

    def double(self):
        return bool(self.plan) and self.plan[self.round] == "final"

    # -- how it stands -----------------------------------------------------
    def left(self):
        return self.left_over if self.paused else max(0.0, self.until - self.clock())

    def ranking(self):
        return sorted(self.players.values(), key=lambda p: (-p["points"], p["name"].casefold()))

    def _places(self):
        """{player: place}; the same points share a place."""
        ranked = self.ranking()
        return {p["id"]: 1 + sum(1 for o in ranked if o["points"] > p["points"]) for p in ranked}

    def places(self):
        with self.lock:
            return self._places()

    def scores(self):
        """Average points of the players in each team, so that a team with more people has no advantage."""
        if not self.options["teams"]:
            return None
        out = {}
        for t in TEAMS:
            team = [p["points"] for p in self.players.values() if p["team"] == t]
            out[t] = int(round(sum(team) / float(len(team)))) if team else 0
        return out

    def round_name(self):
        if not self.plan:
            return ""
        name = self.plan[self.round]
        return {"final": "The final", PICTURES: "Picture round"}.get(name) or CATEGORIES[name]

    # -- carrying on after a restart ----------------------------------------
    def note_down(self, code, hosts):
        """For carrying on later. Called after every question and when the quiz closes."""
        with self.lock:
            path = os.path.join(self.folder, "tonight.json")
            if self.phase in ("lobby", "end"):
                try:
                    os.remove(path)
                except OSError:
                    pass
                return
            # A question that wasn't marked yet is asked anew. At "scores" the number is past the last already.
            number = self.number + (1 if self.phase == "reveal" else 0)
            data = {"at": time.time(), "code": code, "hosts": sorted(hosts), "pin": self.pin, "plan": self.plan,
                    "round": self.round, "number": number,
                    "options": self.options, "players": {i: {k: v for k, v in p.items() if k not in ("seen", "asked")}
                                                         for i, p in self.players.items()}}
            try:
                with open(path + ".new", "w", encoding="utf-8") as f:
                    json.dump(data, f)
                os.replace(path + ".new", path)
            except OSError:
                pass
        self.bank.save()

    def unfinished(self):
        try:
            with open(os.path.join(self.folder, "tonight.json"), encoding="utf-8") as f:
                was = json.load(f)
            fine = (time.time() - was["at"] < CARRY_ON_FOR and was["players"] and 0 <= was["round"] < len(was["plan"])
                    and all(n in CATEGORIES or n in (PICTURES, "final") for n in was["plan"]))
            return was if fine else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def restore(self, was):
        """Comes back paused, so that everybody can get their phones out."""
        with self.lock:
            self._clear()
            self.options.update(was["options"])
            self.pin = was["pin"]
            self.players = {i: dict(p, seen=self.clock(), photo=p["photo"] if os.path.exists(p["photo"]) else "")
                            for i, p in was["players"].items()}
            self.plan, self.round, self.number = was["plan"], was["round"], was["number"]
            if self.number >= self.options["questions"]:
                if self.round + 1 >= len(self.plan):
                    return self._go("end")
                self.round, self.number = self.round + 1, 0
            self._go("round")
            self.pause(True)
            return None

    def forget(self):
        for name in ("tonight.json",):
            try:
                os.remove(os.path.join(self.folder, name))
            except OSError:
                pass
        try:
            for name in os.listdir(self.photo_folder):
                if name.endswith(".jpg"):
                    os.remove(os.path.join(self.photo_folder, name))
        except OSError:
            pass
