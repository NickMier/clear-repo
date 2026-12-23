# -*- coding: utf-8 -*-
"""Who is here and what they get up to: joining, groups, teams, the crowd meter, the golden buzzer and the wheel.
Mixed into Party; no Kodi in here."""
import collections
import random
import secrets
import time

FACES = ("mic", "star", "rock", "queen", "cool", "cat", "dog", "unicorn", "alien", "robot", "ghost", "santa")
TEAMS = ("red", "blue")
MAX_PLAYERS = 60
MAX_GROUP = 8
WHEEL_OFF, WHEEL_SOMETIMES, WHEEL_ALWAYS = range(3)

# In the order of the wheel picture, clockwise from the top. The last is a free pass.
CHALLENGES = (
    ("Sing it like an opera star", "Sing it like a newsreader", "Sing it as a cowboy", "Sing it as royalty"),
    ("Swap singers at the chorus", "Pass the mic along at every line", "Hand the last verse to someone else"),
    ("Dance the whole way through", "Moonwalk in every gap", "Do the robot in the chorus"),
    ("Arms by your sides, all the way", "Don't smile, not even once", "Stand on one leg for each chorus"),
    ("Pick two backing dancers", "Pick a backing singer", "Everybody joins in the chorus"),
    ("Swap one line for animal noises", "Finish with your best howl", "Sing one line as a cat"),
    ("Sing into a spoon", "Balance a spoon while you sing", "Sing it lovingly to a spoon"),
    ("Free pass! Sing it your way",),
)
LUCKY = len(CHALLENGES) - 1


def together(names):
    """'Ava', 'Ava & Tom', 'Ava, Tom & Sue'"""
    names = list(names)
    return " & ".join([", ".join(names[:-1]), names[-1]]) if len(names) > 1 else "".join(names)


class Crowd:
    def _crowd_begins(self):
        self.players = {}  # {id: player}; the id is public, the phone's own secret stays in "device"
        self.arrivals = collections.deque(maxlen=20)  # names for the TV to welcome
        self.shows = collections.deque(maxlen=10)  # (what, text) for the TV: crowd, gold, note
        self.wheel_next = False
        self._energy, self._energy_at, self._rest_until, self._taps = 0.0, time.time(), 0, {}

    # -- people ------------------------------------------------------------
    def player(self, device):
        if device:
            for p in self.players.values():
                if p["device"] == device:
                    return p
        return None

    def _named(self, name):
        return next((p for p in self.players.values() if p["name"].casefold() == name.casefold()), None)

    def named(self, name):
        """The id for a name, or None."""
        return (self._named(name) or {}).get("id")

    def _new_player(self, name, device="", face="mic"):
        if len(self.players) >= MAX_PLAYERS:
            raise self.Error("The party is full.")
        p = {"id": secrets.token_hex(4), "name": name, "face": face, "device": device, "team": "", "buzzers": 0}
        self.players[p["id"]] = p
        if self.options["teams"]:
            p["team"] = self._smaller_team()
        return p

    def join(self, device, name, face="", team=""):
        """A phone joins, or changes its name, picture or team."""
        name = self.clean(name, 20)
        if not name:
            raise self.Error("Type your name first.")
        with self.lock:
            me, same = self.player(device), self._named(name)
            if same and same is not me and same["device"]:
                raise self.Error("There's already a %s here. Add an initial?" % same["name"])
            if not me:
                me = same or self._new_player(name)  # somebody added by name earlier now has a phone
                me["device"] = device
                self.arrivals.append(name)
            elif same and same is not me:
                raise self.Error("%s is taken. Try another name." % name)
            me["name"] = name
            if face in FACES:
                me["face"] = face
            if self.options["teams"] and team in TEAMS:
                me["team"] = team
            self._relabel()
            self._changed()
            return me

    def person(self, name):
        """The id for a name; somebody without a phone is added."""
        name = self.clean(name, 30)
        if not name:
            raise self.Error("Type who's singing first.")
        with self.lock:
            return (self._named(name) or self._new_player(name))["id"]

    def rename(self, player_id, name):
        name = self.clean(name, 20)
        with self.lock:
            p, same = self.players.get(player_id), self._named(name)
            if not p or not name:
                raise self.Error("That person has gone.")
            if same and same is not p:
                raise self.Error("There's already a %s here." % name)
            p["name"] = name
            self._relabel()
            self._changed()

    def send_away(self, player_id):
        """The host removes someone, and their songs with them."""
        with self.lock:
            if self.players.pop(player_id, None):
                self._fun_goodbye(player_id)
                for where in (self.queue, self.pending):
                    for e in list(where):
                        self._drop_out(where, e, player_id)
                self._changed()

    # -- groups ------------------------------------------------------------
    def _label(self, entry):
        ids = entry["singers"] or entry["asking"]
        names = [self.players[i]["name"] for i in ids if i in self.players]
        if names:
            entry["singer"] = together(names)

    def _relabel(self):
        for e in self.queue + self.pending + ([self.current] if self.current else []):
            self._label(e)

    def _drop_out(self, where, entry, player_id):
        if player_id not in entry["singers"] + entry["asking"]:
            return
        for key in ("singers", "asking"):
            entry[key] = [i for i in entry[key] if i != player_id]
        if entry["singers"] or entry["asking"]:
            self._label(entry)
        elif entry in where:
            where.remove(entry)

    def answer(self, entry_id, device, yes):
        """Yes or no to 'Tom wants you to sing Wonderwall'; no later on means dropping out."""
        with self.lock:
            me = self.player(device)
            announced = [self.current] if self.current and self.current["asking"] else []
            for where in (self.queue, self.pending, announced):
                for e in where:
                    if e["id"] == entry_id and me and me["id"] in e["singers"] + e["asking"]:
                        if not yes:
                            self._drop_out(where, e, me["id"])
                        elif me["id"] in e["asking"]:
                            e["asking"].remove(me["id"])
                            e["singers"].append(me["id"])
                            self._label(e)
                        self._changed()
                        return
            raise self.Error("That song has already gone from the queue.")

    def settle(self):
        """Singing starts: whoever hasn't answered is left out, unless that leaves nobody. False when everybody
        said no."""
        with self.lock:
            entry = self.current
            if not entry:
                return False
            entry["singers"] = entry["singers"] or entry["asking"]
            entry["asking"] = []
            self._label(entry)
            self._changed()
            return bool(entry["singers"]) or bool(entry.get("all"))

    def waiting_for(self, entry):
        """Names of those who haven't answered yet."""
        with self.lock:
            return [self.players[i]["name"] for i in entry["asking"] if i in self.players]

    # -- teams -------------------------------------------------------------
    def _smaller_team(self):
        sizes = {t: sum(1 for p in self.players.values() if p["team"] == t) for t in TEAMS}
        return min(TEAMS, key=lambda t: (sizes[t], random.random()))

    def shuffle_teams(self):
        with self.lock:
            everyone = list(self.players.values())
            random.shuffle(everyone)
            first = random.randrange(2)
            for i, p in enumerate(everyone):
                p["team"] = TEAMS[(i + first) % 2]
            self._changed()

    def teams_of(self, entry):
        return sorted({self.players[i]["team"] for i in entry["singers"] if i in self.players} - {""})

    def scores(self):
        """{'red': 120, 'blue': 90}, or None when teams are off. Stars give up to 100 points a song, a full crowd
        meter 50 and a golden buzzer 100, shared when both teams sang."""
        if not self.options["teams"]:
            return None
        points = dict.fromkeys(TEAMS, 0)
        songs = list(self.night["songs"])
        if self.current:
            songs.append(dict(self.current, teams=self.teams_of(self.current)))
        for s in songs:
            stars, votes = self.result(s["id"])
            won = (stars * 20 if votes else 0) + 50 * s.get("meter", 0) + 100 * len(s.get("buzzers", ()))
            for team in s.get("teams", ()):
                points[team] += won / len(s["teams"])
        return {t: int(round(n)) for t, n in points.items()}

    # -- noise -------------------------------------------------------------
    def level(self):
        """The crowd meter, 0 to 1. It drains by itself."""
        now = time.time()
        self._energy *= 0.9 ** max(0, now - self._energy_at)
        self._energy_at = now
        need = max(80, 25 * sum(1 for p in self.players.values() if p["device"]))
        return min(1.0, self._energy / need)

    def noise(self, device, taps):
        """Taps from one phone. Returns the meter from 0 to 100."""
        with self.lock:
            now = time.time()
            if not self.options["meter"] or not self.current or now < self._rest_until:
                return 0
            last = self._taps.get(device, now - 1)
            self._taps[device] = now
            self.level()
            self._energy += max(0, min(int(taps), 1 + int((now - last) * 12), 14))  # nobody taps faster than that
            level = self.level()
            if level >= 1:
                self._energy, self._rest_until = 0.0, now + 15
                self.current["meter"] = self.current.get("meter", 0) + 1
                self.shows.append(("crowd", "The crowd goes wild!"))
                self.sound("cheer")
                self._changed()
                return 100
            return int(level * 100)

    def buzz(self, device):
        """The golden buzzer: a few a night each, one a song."""
        with self.lock:
            me = self.player(device)
            if not self.options["buzzer"] or not me or not self.current:
                raise self.Error("Save it for a song!")
            if me["id"] in self.current["singers"]:
                raise self.Error("Not for your own song!")
            if not self.buzzers_left(me):
                raise self.Error("You've used all your golden buzzers tonight.")
            if self.buzzed(me):
                raise self.Error("One golden buzzer a song!")
            me["buzzers"] += 1
            self.current.setdefault("buzzers", []).append(me["name"])
            self.current.setdefault("buzzed", []).append(me["id"])
            self.shows.append(("gold", "%s hit the golden buzzer!" % me["name"]))
            self.sound("fanfare")
            self._changed()

    def buzzers_left(self, player):
        """How many golden buzzers someone still has tonight; the host sets how many everybody gets."""
        most = self.options["buzzers"]
        return max(0, most - player["buzzers"]) if most else 99

    def buzzed(self, player):
        """Has this person hit it for the song that is on?"""
        return bool(self.current) and player["id"] in self.current.get("buzzed", ())

    # -- wheel of doom -----------------------------------------------------
    def spin(self):
        """None, or (place on the wheel, challenge) for the next song."""
        with self.lock:
            want = self.options["wheel"]
            due = self.wheel_next or want == WHEEL_ALWAYS or (want == WHEEL_SOMETIMES and random.random() < 1 / 3)
            self.wheel_next = False
            if not due:
                return None
            place = random.randrange(len(CHALLENGES))
            return place, random.choice(CHALLENGES[place])
