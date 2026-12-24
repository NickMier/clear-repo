# -*- coding: utf-8 -*-
"""The party: who sings what and when. No Kodi in here, so it can be tested on its own."""
import collections
import json
import os
import re
import secrets
import threading
import time

from .crowd import MAX_GROUP, Crowd
from .evening import Evening
from .fun import Fun

OPTIONS = {
    "locked": False,  # no new songs from phones
    "approve": False,  # the host says yes to each phone request first
    "turns": True,  # share the singing out instead of first come, first served
    "random": True,  # a random song while nobody is waiting to sing
    "background": 1,  # which version of it: 0 with lyrics, 1 the music video, 2 karaoke
    "christmas": 0,  # random songs are Christmas songs: 0 from 1 December to 6 January, 1 always, 2 never
    "guess": True,  # its name stays secret until the end, so people can guess
    "votes": True,  # phones give each song 1 to 5 stars
    "reactions": True,  # claps and hearts from phones float up the TV
    "meter": True,  # everybody taps to fill the crowd meter
    "buzzer": True,  # golden buzzers
    "buzzers": 5,  # how many each a night (0 = no limit)
    "teams": False,  # red against blue
    "shouts": True,  # messages from phones on the TV
    "selfies": True,  # pictures from phones on the TV
    "check": False,  # the host sees messages and pictures first
    "effects": True,  # sound effects over the song
    "wheel": 1,  # wheel of doom before a song: 0 never, 1 now and then, 2 always
    "limit": 3,  # songs waiting per phone (0 = no limit)
}
MAX_QUEUE = 200
KEEP_SUNG = 300
KEEP_PARTIES = 30
REACTIONS = ("clap", "heart", "fire", "laugh", "party")
VIDEO = re.compile(r"[\w-]{11}", re.A)


class PartyError(Exception):
    """Something the person asking should be told."""


def tidy(text, longest=80):
    """Text safe to show in Kodi (square brackets are formatting codes there) and on one line."""
    text = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u202a-\u202e\u2066-\u2069]", " ", str(text or ""))
    return " ".join(text.replace("[", "(").replace("]", ")").split())[:longest].strip()


class Party(Crowd, Fun, Evening):
    Error, clean = PartyError, staticmethod(tidy)

    def __init__(self, folder):
        self.lock = threading.RLock()
        self.folder = folder
        saved = self._read("party.json", {})
        self.options = {k: type(v)(saved.get("options", {}).get(k, v)) for k, v in OPTIONS.items()}
        if saved and not saved.get("music"):  # before 1.5.3 lyric videos were the default, and saved as if chosen
            self.options["background"] = OPTIONS["background"]
        self.pin = str(saved.get("pin") or "")
        if not re.fullmatch(r"\d{4,8}", self.pin):
            self.pin = "%04d" % secrets.randbelow(10000)
            self._save_options()
        self.sung = self._read("sung.json", [])
        self.favourites = self._read("favourites.json", [])
        for song in self.favourites:
            song.setdefault("at", 1)  # starred before 1.1
        self.unstarred = self._read("unstarred.json", {})  # {video: when}, so other TVs drop the star too
        self.box = str(saved.get("box") or "")  # this TV's name for its file in the shared folder
        if not re.fullmatch(r"[0-9a-f]{16}", self.box):
            self.box = secrets.token_hex(8)
            self._save_options()
        if not saved.get("music"):
            self._save_options()
        self.parties = self._read("parties.json", [])  # past nights, newest first
        self.night = {"at": int(time.time()), "songs": []}
        self.votes = {}  # {song's id: {phone: stars}}
        self.vote_on = None  # the song phones can vote for
        self.over = False
        self.reactions = collections.deque(maxlen=40)  # waiting to float up the TV
        self._reacted = {}
        self.queue = []
        self.pending = []
        self.current = None
        self.filler = None  # the random song that is on while nobody sings
        self.held = False  # nothing starts by itself until someone carries on
        self.version = 0
        self._crowd_begins()
        self._fun_begins()
        self._evening_begins()

    # -- files ------------------------------------------------------------
    def _read(self, name, default):
        try:
            with open(os.path.join(self.folder, name), encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, type(default)) else default
        except (OSError, ValueError):
            return default

    def _write(self, name, data):
        path = os.path.join(self.folder, name)
        os.makedirs(self.folder, exist_ok=True)
        with open(path + ".part", "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(path + ".part", path)

    def _save_options(self):
        self._write("party.json", {"options": self.options, "pin": self.pin, "box": getattr(self, "box", ""),
                                   "music": True})

    def _changed(self):
        self.version += 1

    # -- queue ------------------------------------------------------------
    @staticmethod
    def _who(entry):
        """Everybody in the song, asked or already in."""
        return set(entry["singers"] + entry["asking"])

    def _insert(self, entry):
        """At the end, or with turns on: after everyone who has had as many goes, before anyone's extra go."""
        if not self.options["turns"]:
            self.queue.append(entry)
            return
        # A group counts as a go for everybody in it, and waits its turn behind whoever has had the most
        seen = collections.Counter(self._who(self.current) if self.current else ())
        rounds = []
        for waiting in self.queue:
            rounds.append(max((seen[p] for p in self._who(waiting)), default=0))
            seen.update(self._who(waiting))
        mine = max((seen[p] for p in self._who(entry)), default=0)
        own_last = max((i for i, w in enumerate(self.queue) if self._who(w) & self._who(entry)), default=-1)
        for i in range(own_last + 1, len(self.queue)):
            if rounds[i] > mine:
                self.queue.insert(i, entry)
                return
        self.queue.append(entry)

    def add(self, song, singer, owner, host=False, dare=False, people=None):
        """singer: a name, or people: the ids of everybody in the song. People with a phone of their own are asked
        first, unless they are standing at the TV (owner "tv"). Returns 'queued' or 'pending'."""
        with self.lock:
            if people is None:
                people = [self.person(singer)]
            people = [p for p in dict.fromkeys(people) if p in self.players]
            if not people:
                raise PartyError("Pick who's singing first.")
            if len(people) > MAX_GROUP:
                raise PartyError("That's too many for one song. Up to %d can sing together." % MAX_GROUP)
            me = self.player(owner)
            asking = [p for p in people if owner != "tv" and self.players[p]["device"] and self.players[p] is not me]
            waiting = self.queue + self.pending
            if not host:
                if self.options["locked"]:
                    raise PartyError("The host isn't taking any more songs just now.")
                if self.full_up():
                    raise PartyError("Last orders! There isn't time for another song before %s." % self.last_clock())
                limit = self.options["limit"]
                if limit and sum(1 for e in waiting if e["owner"] == owner) >= limit:
                    raise PartyError(f"You already have {limit} song{'s' if limit != 1 else ''} waiting. Sing one first!")
            if len(waiting) >= MAX_QUEUE:
                raise PartyError("The queue is full.")
            if any(e["v"] == song["v"] and self._who(e) == set(people) for e in waiting):
                raise PartyError("That song is in the queue already.")
            entry = {"id": secrets.token_hex(4), "v": song["v"], "title": song["title"],
                     "channel": song.get("channel", ""), "singer": "", "owner": owner, "dare": dare,
                     "singers": [p for p in people if p not in asking], "asking": asking,
                     "by": me["name"] if me else "The host"}
            self._label(entry)
            self._changed()
            if self.options["approve"] and not host:
                self.pending.append(entry)
                return "pending"
            self._insert(entry)
            return "queued"

    def add_everyone(self, song, final=False):
        """The song the crowd picked goes next, for the whole room."""
        with self.lock:
            self.queue.insert(0, {
                "id": secrets.token_hex(4), "v": song["v"], "title": song["title"], "channel": song.get("channel", ""),
                "singer": "Everybody", "owner": "tv", "dare": False, "singers": [], "asking": [], "by": "The crowd",
                "all": True, "final": final})
            self.final = "song" if final else self.final
            self._changed()

    def _find(self, where, entry_id):
        for i, entry in enumerate(where):
            if entry["id"] == entry_id:
                return i
        raise PartyError("That song has already gone from the queue.")

    def remove(self, entry_id, owner=None, host=False):
        with self.lock:
            for where in (self.queue, self.pending):
                for i, entry in enumerate(where):
                    if entry["id"] == entry_id:
                        if not host and entry["owner"] != owner:
                            raise PartyError("Only the host can remove someone else's song.")
                        del where[i]
                        self._changed()
                        return
            raise PartyError("That song has already gone from the queue.")

    def move(self, entry_id, where):
        with self.lock:
            i = self._find(self.queue, entry_id)
            to = {"up": i - 1, "down": i + 1, "top": 0}[where]
            self.queue.insert(max(0, to), self.queue.pop(i))
            self._changed()

    def approve(self, entry_id):
        with self.lock:
            entry = self.pending.pop(self._find(self.pending, entry_id))
            self._insert(entry)
            self._changed()

    def clear(self):
        with self.lock:
            self.queue, self.pending = [], []
            self._changed()

    def set_option(self, name, value):
        if name not in OPTIONS:
            raise PartyError("No such option.")
        with self.lock:
            was = self.options[name]
            most = {"limit": 20, "wheel": 2, "buzzers": 20, "background": 2, "christmas": 2}.get(name)
            self.options[name] = max(0, min(most, int(value))) if most else bool(value)
            if name == "teams" and value and not was:
                self.shuffle_teams()
            self._save_options()
            self._changed()

    def set_pin(self, pin):
        if not re.fullmatch(r"\d{4,8}", pin or ""):
            raise PartyError("The PIN needs 4 to 8 numbers.")
        with self.lock:
            self.pin = pin
            self._save_options()

    def hold(self, on):
        with self.lock:
            self.held = bool(on)
            self._changed()

    def fill(self, song):
        """A random song starts (or, with None, has gone)."""
        with self.lock:
            self.filler = song
            self._changed()

    def secret(self):
        """The random song that is on hasn't been named yet."""
        return bool(self.filler) and self.options["guess"] and not self.filler.get("told")

    def tell(self):
        """Everybody may know what the random song is now."""
        with self.lock:
            if self.filler and not self.filler.get("told"):
                self.filler["told"] = True
                self._changed()

    # -- singing ----------------------------------------------------------
    def take_next(self):
        with self.lock:
            self.current = self.queue.pop(0) if self.queue else None
            if self.current:
                self._energy = 0.0
            self._changed()
            return self.current

    def put_back(self):
        """The song being announced goes back to the front."""
        with self.lock:
            if self.current:
                self.queue.insert(0, self.current)
                self.current = None
                self._changed()

    def finished(self, sung, again=False):
        with self.lock:
            if self.current and self.current.get("final") and not again:
                self.final = "done"
            if self.current and sung:
                e = self.current
                if not e.get("all"):  # nobody scores themselves
                    self.vote_on = e
                self.night["songs"].append(dict(
                    {k: e[k] for k in ("id", "v", "title", "singer")}, teams=self.teams_of(e),
                    names=[self.players[i]["name"] for i in e["singers"] if i in self.players],
                    meter=e.get("meter", 0), buzzers=e.get("buzzers", [])))
                self._save_night()
                if not e.get("all"):
                    self.sung = [{"v": e["v"], "title": e["title"], "channel": e["channel"], "singer": e["singer"],
                                  "at": int(time.time())}] + [
                        s for s in self.sung
                        if not (s["v"] == e["v"] and s["singer"].casefold() == e["singer"].casefold())]
                    del self.sung[KEEP_SUNG:]
                    self._write("sung.json", self.sung)
            self.current = None
            self._changed()

    # -- the crowd ---------------------------------------------------------
    def open_vote(self, entry):
        with self.lock:
            if self.vote_on is not entry and not entry.get("all"):
                self.vote_on = entry
                self._changed()

    def vote(self, entry_id, device, stars):
        with self.lock:
            if not self.options["votes"] or not self.vote_on or self.vote_on["id"] != entry_id:
                raise PartyError("Voting for that song has closed.")
            me = self.player(device)
            if me["id"] in self.vote_on["singers"] if me else self.vote_on["owner"] == device:
                raise PartyError("You can't vote for your own song!")
            if stars not in (1, 2, 3, 4, 5):
                raise PartyError("Give it 1 to 5 stars.")
            self.votes.setdefault(entry_id, {})[device] = stars
            self._save_night()

    def result(self, entry_id):
        """(average stars, how many votes)"""
        given = list(self.votes.get(entry_id, {}).values())
        return (round(sum(given) / len(given), 1), len(given)) if given else (0, 0)

    def react(self, what, device):
        if what not in REACTIONS:
            raise PartyError("Unknown reaction.")
        with self.lock:
            now = time.time()
            if not self.options["reactions"] or now - self._reacted.get(device, 0) < 0.2:
                return
            if len(self._reacted) > 500:
                self._reacted.clear()
            self._reacted[device] = now
            self.reactions.append(what)

    def tonight(self):
        """Tonight's songs with their stars, and the star of the night (None without votes)."""
        with self.lock:
            songs, best = [], None
            for s in self.night["songs"]:
                average, count = self.result(s["id"])
                song = dict(s, stars=average, votes=count)
                songs.append(song)
                # One lone 5 shouldn't beat a room full of 4s and 5s, so each song starts with one 3-star vote
                score = (average * count + 3) / (count + 1)
                if count and (best is None or score > best[0]):
                    best = (score, song)
            return {"at": self.night["at"], "songs": songs, "star": best[1] if best else None, "over": self.over,
                    "scores": self.scores()}

    def _save_night(self):
        night = self.tonight()
        if night["songs"]:
            self.parties = [night] + [p for p in self.parties if p.get("at") != night["at"]][:KEEP_PARTIES - 1]
            self._write("parties.json", self.parties)

    def finish(self):
        with self.lock:
            self.over = True
            self._changed()
            return self.tonight()

    def to_dare(self):
        """The id of someone who is here, rather not one who is waiting to sing already."""
        with self.lock:
            busy = set().union(*(self._who(e) for e in self.queue + ([self.current] if self.current else [])))
            free = [p for p in self.players if p not in busy] or list(self.players)
            if not free:
                raise PartyError("Nobody has joined yet, so there's nobody to dare.")
            return secrets.choice(free)

    # -- songs people know -------------------------------------------------
    def favourite(self, song, on):
        with self.lock:
            self.favourites = [f for f in self.favourites if f["v"] != song["v"]]
            now = int(time.time())
            if on:
                self.favourites.insert(0, dict({k: song.get(k, "") for k in ("v", "title", "channel")}, at=now))
                self.unstarred.pop(song["v"], None)
            else:
                self.unstarred[song["v"]] = now
            self._save_favourites()
            self._changed()

    def _save_favourites(self):
        self.unstarred = dict(sorted(self.unstarred.items(), key=lambda u: -u[1])[:KEEP_SUNG])
        self._write("favourites.json", self.favourites)
        self._write("unstarred.json", self.unstarred)

    # -- shared between TVs ------------------------------------------------
    def to_share(self, name=""):
        with self.lock:
            return {"tv": name, "favourites": list(self.favourites), "unstarred": dict(self.unstarred),
                    "sung": list(self.sung)}

    def take_in(self, other):
        """Add another TV's lists to ours. For each song the newest word wins. The file is checked line by line:
        songs in these lists can be queued from phones."""
        def when(value):
            return min(int(value), int(time.time()) + 86400)

        def songs(entries, singer=False):
            for e in entries[:2000] if isinstance(entries, list) else []:
                try:
                    song = {"v": str(e["v"]), "title": tidy(e["title"]), "channel": tidy(e.get("channel"), 60),
                            "at": when(e.get("at", 1))}
                    if singer:
                        song["singer"] = tidy(e["singer"], 30)
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue
                if VIDEO.fullmatch(song["v"]) and song["title"] and (not singer or song["singer"]):
                    yield song

        with self.lock:
            stars = {f["v"]: f for f in self.favourites}
            for song in songs(other.get("favourites")):
                if song["v"] not in stars or song["at"] > stars[song["v"]]["at"]:
                    stars[song["v"]] = song
            off = dict(self.unstarred)
            theirs = other.get("unstarred")
            for video, at in (theirs.items() if isinstance(theirs, dict) else []):
                if VIDEO.fullmatch(str(video)) and isinstance(at, (int, float)):
                    off[video] = max(off.get(video, 0), when(at))
            favourites = sorted((f for v, f in stars.items() if f["at"] > off.get(v, 0)), key=lambda f: -f["at"])
            kept = {f["v"] for f in favourites}
            off = {v: at for v, at in off.items() if v not in kept}
            sung = {}
            for s in self.sung + list(songs(other.get("sung"), True)):
                key = (s["v"], s["singer"].casefold())
                if key not in sung or s["at"] > sung[key]["at"]:
                    sung[key] = s
            sung = sorted(sung.values(), key=lambda s: -s["at"])[:KEEP_SUNG]
            if favourites != self.favourites or off != self.unstarred:
                self.favourites, self.unstarred = favourites, off
                self._save_favourites()
                self._changed()
            if sung != self.sung:
                self.sung = sung
                self._write("sung.json", self.sung)
                self._changed()

    def known_song(self, video_id):
        with self.lock:
            for song in self.favourites + self.sung:
                if song["v"] == video_id:
                    return {k: song.get(k, "") for k in ("v", "title", "channel")}
        return None

    def singers(self):
        """Names to pick from on the TV: whoever is here first, then people from earlier parties."""
        with self.lock:
            out = {p["name"].casefold(): p["name"] for p in self.players.values()}
            for name in (s["singer"] for s in self.sung):
                if " & " not in name:
                    out.setdefault(name.casefold(), name)
            return list(out.values())[:40]
