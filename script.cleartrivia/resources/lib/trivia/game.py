# -*- coding: utf-8 -*-
"""The quiz: who is playing, what is asked, who scores. No Kodi in here, so it can be tested on its own.

The phases go lobby > show > meet > (round > questions > scores) x rounds > end, where a question is
question > (lock) > reveal > (steal > stolen), or bomb > boom in the hot tattie round. tick() moves them along."""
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
TIMES = {"reveal": 6, "scores": 9, "steal": 10, "stolen": 4.5, "boom": 5, "lock": 3}
KINDS = {"builder": "All In", "first": "Quick Draw", "steal": "Sticky Fingers", "bomb": "Hot Tattie",
         "order": "Line Them Up", "pictures": "Picture This", "final": "The Big Climb"}
COUNTS = {"order": {5: 3, 8: 5, 10: 6}, "bomb": {5: 3, 8: 4, 10: 5}, "final": {5: 5, 8: 6, 10: 7}}  # else what the host chose
LADDER = (500, 1000, 1500, 2000, 3000, 4000, 5000)
FIRST, STOLEN, STEALER, PLACED, PASSED, BOOM = 1000, 500, 300, 150, 200, 500
FUSE = (20, 38)
MORE_TIME = 15  # to put things in order
MARKED = ("reveal", "steal", "stolen", "boom", "scores")  # phases in which the question has been marked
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
    def __init__(self, bank, folder, clock=time.monotonic, script=None):
        self.bank, self.folder, self.clock, self.script = bank, folder, clock, script or {}
        self.told, self.last_said = set(), {}  # the rounds Morag has explained tonight; what she said last
        self.lock = threading.Condition(threading.RLock())
        self.version = 1
        self.events = collections.deque(maxlen=20)  # sounds for the TV to play
        self.players = {}
        self.photo_folder = os.path.join(folder, "cleartrivia-selfies")
        self.pin = "%04d" % secrets.randbelow(10000)
        self.options = {"length": "normal", "questions": 5, "seconds": 20, "music": "normal", "teams": False, "pictures": True, "sounds": True,
                        "show": True, "voice": True,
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
        self.thief = self.victim = self.took = self.bomb = None
        self.nudged = False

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
                      "points": 0, "right": 0, "photo": "", "seen": self.clock(), "half": True,
                      "colour": self._colour()}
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

    def _colour(self):
        used = [p.get("colour", 0) for p in self.players.values()]
        return min(range(8), key=lambda c: (used.count(c), c))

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
        elif name in ("teams", "pictures", "sounds", "show", "voice"):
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
            if name not in ("sounds", "music", "voice") and self.phase not in ("lobby", "end"):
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
            self.plan = self._make_plan()
            for p in self.players.values():
                p["half"] = True
            self._go("show")

    def _many(self):
        """Stealing and passing the tattie on need somebody else, on the other team if there are teams."""
        people = list(self.players.values())
        return len(people) > 1 and (not self.options["teams"] or len({p["team"] for p in people}) > 1)

    def _kinds(self):
        """What sort of rounds the ones with a category are."""
        subjects = self._subjects()
        count = LENGTHS[self.options["length"]] or len(subjects)
        extra = ["steal", "bomb", "builder"] if self.options["show"] and self._many() else ["builder"]
        return ["builder"] + [extra[i % len(extra)] for i in range(count - 1)]

    def _subjects(self):
        """Categories for those rounds. General knowledge has a round of its own in the show, the quick draw."""
        chosen = self.options["categories"]
        return [c for c in chosen if c != "general"] or chosen if self.options["show"] else chosen

    def _specials(self):
        return (["order"] if self.options["show"] else []) + (["pictures"] if self.options["pictures"] else [])

    def _make_plan(self):
        kinds = self._kinds()
        rounds = [{"kind": k, "category": c} for k, c in zip(kinds, self._categories(len(kinds)))]
        first, rest = rounds[:1], rounds[1:] + [{"kind": k, "category": ""} for k in self._specials()]
        for _ in range(60):  # not two of a sort after each other, if that can be helped
            random.shuffle(rest)
            if all(a["kind"] != b["kind"] for a, b in zip(rest, rest[1:])):
                break
        if self.options["show"]:
            general = "general" in self.options["categories"]
            first.append({"kind": "first", "category": "general" if general else ""})
        return first + rest + [{"kind": "final", "category": ""}]

    def count(self, kind=None):
        """Questions (or tatties) in a round."""
        n = self.options["questions"]
        return COUNTS.get(kind or self.kind(), {}).get(n, n)

    def minutes(self):
        """About how long a game with these options takes."""
        s, kinds = self.options["seconds"], self._kinds() + self._specials() + ["final"] + (["first"] if self.options["show"] else [])
        each = {"builder": s * .5 + 7, "pictures": s * .5 + 7, "first": s * .35 + 7, "steal": s * .5 + 16, "bomb": 35,
                "order": (s + MORE_TIME) * .6 + 10, "final": s * .6 + 11}
        return max(1, int(round((12 + sum(self.count(k) * each[k] + 18 for k in kinds)) / 60)))

    def kind(self):
        return self.plan[self.round]["kind"] if self.plan else ""

    def _categories(self, count):
        """The ones that haven't come up for longest, in any order. None twice before all have been."""
        names = []
        while len(names) < count:
            some = list(self._subjects())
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
            if self.phase in ("question", "lock", "bomb", "steal"):
                self.answers = {}
                self._after_question()
            else:
                self._next()

    def finish(self):
        """Ends the game early, with the scores as they are."""
        with self.lock:
            if self.phase not in ("lobby", "end"):
                if self.phase not in MARKED:
                    self.answers = {}
                self.paused = False
                self._go("end")

    def lobby(self):
        with self.lock:
            for p in self.players.values():
                p["points"] = p["right"] = 0
            self._clear()
            self._changed()

    # -- Morag -------------------------------------------------------------
    def say(self, key, after=0.0):
        """Something for the TV to say. Gives back how long that takes, with the wait before it."""
        lines = self.script.get(key)
        if not lines:
            return after
        choice = [l for l in lines if l[0] != self.last_said.get(key)] or lines
        name, seconds, text = random.choice(choice)
        self.last_said[key] = name
        self.events.append(("say", name, seconds, text, after))
        return after + seconds

    # -- playing -----------------------------------------------------------
    def tick(self):
        with self.lock:
            if self.paused or self.phase in ("lobby", "end"):
                return
            now = self.clock()
            if now >= self.until:
                self._next()
            elif self.phase == "question":
                self._watch_question(now)
            elif self.phase == "bomb":
                self._watch_bomb(now)
            elif self.phase == "steal" and self.thief not in self.players:
                self._after_question()

    def _watch_question(self, now):
        left = self.until - now
        if left <= 0.7:
            return
        waiting = [p for p in self.players.values() if self._asked(p) and p["id"] not in self.answers and self._here(p)]
        if self.answers and not waiting:  # everybody has answered: a moment to see the last one land
            self.until = now + 0.7
        elif not self.nudged and 5.5 < left < 8 and self.kind() != "final":
            self.nudged = True
            if random.random() < 0.35:
                self.say("nudge")

    def _go(self, phase, seconds=0):
        self.phase, wait = phase, seconds or TIMES.get(phase, 0)
        kind = self.kind()
        if phase == "show":
            self.events.append("applause")
            wait = self.say("welcome", 1.6) + 1
        elif phase == "meet":
            wait = max(self.say("players", 0.2) + 1.5, 2.5 + 0.5 * min(10, len(self.players)))
        elif phase == "round":
            self.events.append("slam")
            wait = self.say("again" if kind in self.told else kind, 1.5) + 1.6
            self.told.add(kind)
            wait = max(wait, 5)
        elif phase == "scores":
            self.events.append("whoosh")
            top = self.ranking()[:2]
            gap = top[0]["points"] - top[1]["points"] if len(top) > 1 else 0
            before_final = self.plan[self.round + 1]["kind"] == "final"
            self.say("beforefinal" if before_final else "close" if len(top) > 1 and top[0]["points"] and gap <= 300 else
                     "runaway" if gap > 4000 else "scores", 0.6)
        elif phase == "end":
            self.events.append("end")
            teams = self.scores()
            draw = teams["red"] == teams["blue"] if teams else sum(1 for v in self._places().values() if v == 1) > 1
            self.say("draw" if draw and len(self.players) > 1 else "winner", 1.2)
            self.bank.save()
        self.until = self.clock() + wait
        self._changed()

    def _next(self):
        phase, kind = self.phase, self.kind()
        if phase == "show":
            self._go("meet")
        elif phase == "meet":
            self._go("round")
        elif phase == "scores":
            self.round, self.number = self.round + 1, 0
            self._go("round")
        elif phase == "round":
            self._ask()
        elif phase == "question" and kind in ("final", "order") and self.answers:  # a moment to sweat
            self.events.append("heartbeat" if kind == "final" else "drumroll")
            if kind == "final" and random.random() < 0.6:
                self.say("tense", 0.3)
            self._go("lock", 3 if kind == "final" else 1.9)
        elif phase in ("question", "lock"):
            self._mark()
            self._go("reveal", 8 if kind == "order" else 5 if kind == "first" else 0)
        elif phase == "reveal" and kind == "steal" and self._start_steal():
            self.say("choose")
            self._go("steal")
        elif phase == "steal":  # nobody picked: from whoever has most
            self._take(max(self.victims(), key=lambda p: p["points"], default=None))
        elif phase == "bomb":
            self._explode()
        else:
            self._after_question()

    def _after_question(self):
        self.number += 1
        self.thief = self.victim = self.bomb = None
        if self.number < self.count():
            self._ask()
        elif self.round + 1 < len(self.plan):
            self._go("scores")
        else:
            self._go("end")

    def _ask(self):
        kind, category = self.kind(), self.plan[self.round]["category"]
        self.answers, self.nudged = {}, False
        if kind == "bomb":
            return self._light()
        if kind == "pictures":
            category = PICTURES
        category = category or random.choice(self.options["categories"])
        people = [p for p in self.players.values() if self._here(p)] or list(self.players.values())
        levels = [l for l in LEVELS if any(p["level"] == l for p in people)] or ["medium"]
        self.now = {l: self.bank.pick_order(l) if kind == "order" else self.bank.pick(category, l) for l in levels}
        for p in self.players.values():
            p["asked"] = p["level"] if p["level"] in self.now else levels[0]
        self.events.append("question")
        self._go("question", self.options["seconds"] + (MORE_TIME if kind == "order" else 0))
        return None

    def _asked(self, p):
        """The question this player has: by the level they had when it came up, also for somebody just in."""
        if self.bomb:
            return next(iter(self.now.values()), None) if p["id"] == self.bomb["holder"] else None
        return self.now.get(p.get("asked") or p["level"])

    def value(self):
        """What a right answer is worth in the final."""
        return LADDER[min(self.number, len(LADDER) - 1)]

    def _playing(self, device):
        me = self.player(device)
        if not me:
            raise GameError("Join the game first.")
        if self.paused:
            raise GameError("The game is paused.")
        return me

    def answer(self, device, question_id, choice):
        with self.lock:
            me = self._playing(device)
            q, left, kind = self._asked(me), self.until - self.clock(), self.kind()
            if self.phase not in ("question", "bomb") or not q or q["id"] != question_id or left <= 0:
                raise GameError("Too late, time's up!")
            if kind == "order":
                if not isinstance(choice, list) or any(type(c) is not int for c in choice) or sorted(choice) != [0, 1, 2, 3]:
                    raise GameError("Put all four in order first.")
            elif type(choice) is not int or not 0 <= choice < len(q["options"]):
                raise GameError("Tap one of the answers.")
            if self.phase == "bomb":
                return self._answer_bomb(me, q, choice)
            if me["id"] in self.answers:
                raise GameError("Your first answer counts.")
            me.setdefault("asked", me["level"])
            right = choice == (q["order"] if kind == "order" else q["right"])
            time_ = self.options["seconds"] + (MORE_TIME if kind == "order" else 0)
            speed = min(1.0, max(0.0, left / (time_ - HEAD_START[me["asked"]] - (MORE_TIME / 2 if kind == "order" else 0))))
            points = int(round((LEAST + (FULL - LEAST) * speed) / 10.0)) * 10 if right else 0
            answer = {"choice": choice, "right": right}
            if kind == "order" and not right:
                answer["placed"] = sum(1 for a, b in zip(choice, q["order"]) if a == b)
                points = PLACED * answer["placed"]
            elif kind == "first" and right:
                points = 0 if any(a["right"] for a in self.answers.values()) else FIRST
                if points:
                    self.until = min(self.until, self.clock() + 0.35)
                    self.events.append("buzz")
            elif kind == "steal" and right:
                points = STEALER
            elif kind == "final":
                points = self.value() if right else -self.value() // 2
            answer["points"] = points
            self.answers[me["id"]] = answer
            self._changed()
            return None

    def half(self, device):
        """The fifty-fifty, once each, in the final: two wrong answers go."""
        with self.lock:
            me = self._playing(device)
            q = self._asked(me)
            if self.kind() != "final" or self.phase != "question" or not q or me["id"] in self.answers:
                raise GameError("Not just now.")
            if not me.get("half"):
                raise GameError("You've used your fifty-fifty.")
            me["half"] = False
            me["gone"] = [q["id"]] + random.sample([i for i in range(len(q["options"])) if i != q["right"]], 2)
            self._changed()

    def winner(self):
        """Whose right answer came in first."""
        return next((i for i, a in self.answers.items() if a["right"] and i in self.players), None)

    def _mark(self):
        for player_id, a in self.answers.items():
            p = self.players.get(player_id)
            if p:
                before = p["points"]
                p["points"] = max(0, before + a["points"])
                a["points"] = p["points"] - before
                p["right"] += a["right"]
        right = sum(a["right"] for a in self.answers.values())
        self.events.append("right" if right else "wrong")
        if right and self.kind() == "first":
            self.say("quick", 0.7)
        elif right > 1 and right == len(self.players):
            self.say("allright", 0.7)
        elif not right or random.random() < 0.7:
            self.say("right" if right else "wrong", 0.7)

    # -- sticky fingers ------------------------------------------------------
    def victims(self):
        thief = self.players.get(self.thief)
        return [p for p in self.ranking() if thief and p is not thief and p["points"] > 0
                and not (self.options["teams"] and p["team"] == thief["team"])]

    def _start_steal(self):
        self.thief = self.winner()
        return bool(self.victims())

    def choose(self, device, player_id):
        with self.lock:
            me = self._playing(device)
            if self.phase != "steal" or me["id"] != self.thief:
                raise GameError("It's not your turn to steal.")
            victim = next((p for p in self.victims() if p["id"] == player_id), None)
            if not victim:
                raise GameError("Pick somebody else.")
            self._take(victim)

    def _take(self, victim):
        if not victim:
            return self._after_question()
        self.victim, self.took = victim["id"], min(STOLEN, victim["points"])
        victim["points"] -= self.took
        self.players[self.thief]["points"] += self.took
        self.events.append("coins")
        self.say("stolen", 0.6)
        return self._go("stolen")

    # -- the hot tattie --------------------------------------------------------
    def _light(self):
        line = [p["id"] for p in self.players.values() if self._here(p)] or list(self.players)
        random.shuffle(line)
        fuse = random.uniform(*FUSE)
        self.bomb = {"line": line, "holder": line[0], "stuck": 0, "last": None, "from": self.clock(), "fuse": fuse}
        self._bomb_question()
        self.events.append("pass")
        self._go("bomb", fuse)

    def _bomb_question(self):
        p = self.players[self.bomb["holder"]]
        category = self.plan[self.round]["category"] or random.choice(self.options["categories"])
        self.now = {p["level"]: self.bank.pick(category, p["level"])}
        p["asked"], self.bomb["last"], self.bomb["stuck"] = p["level"], None, 0

    def _pass_on(self):
        b = self.bomb
        at = b["line"].index(b["holder"])
        after = b["line"][at + 1:] + b["line"][:at + 1]
        there = [i for i in after if i in self.players and (self._here(self.players[i]) or i == b["holder"])]
        if not there:
            return self._after_question()
        b["holder"] = there[0]
        self._bomb_question()
        self.events.append("pass")
        self._changed()
        return None

    def _watch_bomb(self, now):
        b = self.bomb
        if b["holder"] not in self.players:
            self._pass_on()
        elif b["stuck"] and now >= b["stuck"]:
            self._bomb_question()
            self._changed()

    def _answer_bomb(self, me, q, choice):
        b = self.bomb
        if b["stuck"]:
            raise GameError("Wrong! Wait for the next one.")
        if choice == q["right"]:
            me["points"] += PASSED
            me["right"] += 1
            return self._pass_on()
        b["last"], b["stuck"] = choice, self.clock() + 1.4
        self.events.append("buzz")
        self._changed()
        return None

    def heat(self):
        """How far the fuse has burnt, 0 to 1. For the TV only: phones aren't told when it goes off."""
        return 1 - self.left() / self.bomb["fuse"] if self.bomb else 0

    def _explode(self):
        self.victim = self.bomb["holder"]
        p = self.players.get(self.victim)
        if not p:
            return self._after_question()
        self.took = min(BOOM, p["points"])
        p["points"] -= self.took
        self.events.append("boom")
        self.say("boom", 1.0)
        return self._go("boom")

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
        return KINDS[self.kind()] if self.plan else ""

    def subject(self):
        """The category of a round, for under its name."""
        return CATEGORIES.get(self.plan[self.round]["category"], "") if self.plan else ""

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
            number = self.number + (1 if self.phase in MARKED and self.phase != "scores" else 0)
            data = {"at": time.time(), "code": code, "hosts": sorted(hosts), "pin": self.pin, "plan": self.plan, "told": sorted(self.told),
                    "round": self.round, "number": number,
                    "options": self.options, "players": {i: {k: v for k, v in p.items() if k not in ("seen", "asked", "gone")}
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
                    and all(n["kind"] in KINDS and (not n["category"] or n["category"] in CATEGORIES) for n in was["plan"]))
            return was if fine else None
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def restore(self, was):
        """Comes back paused, so that everybody can get their phones out."""
        with self.lock:
            self._clear()
            self.options.update(was["options"])
            self.pin, self.told = was["pin"], set(was.get("told", ()))
            self.players = {i: dict(p, seen=self.clock(), photo=p["photo"] if os.path.exists(p["photo"]) else "")
                            for i, p in was["players"].items()}
            self.plan, self.round, self.number = was["plan"], was["round"], was["number"]
            if self.number >= self.count():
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
