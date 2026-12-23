# -*- coding: utf-8 -*-
"""Shout-outs, selfies, the crowd vote and sound effects. Mixed into Party; no Kodi in here."""
import collections
import os
import random
import secrets
import time
import unicodedata

EFFECTS = ("horn", "applause", "cheer", "drumroll", "badumtss", "trombone", "boing", "tada")  # for phones to play
LONGEST_SHOUT = 60
MAX_PHOTOS, PHOTOS_EACH = 60, 5
LARGEST_PHOTO = 400 * 1024
BALLOT_SONGS, BALLOT_TIME = 4, 30


def plain(text):
    """Without emojis and the like: Kodi's fonts show those as empty boxes."""
    return "".join(c for c in str(text or "") if ord(c) < 0x2600 and unicodedata.category(c) not in ("So", "Cs", "Co", "Cn", "Cf")
                   or 0x2C00 <= ord(c) < 0xFB00 and unicodedata.category(c)[0] == "L")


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


class Fun:
    def _fun_begins(self):
        self.shouts = collections.deque(maxlen=20)  # (when, kind, name, text, picture) waiting for the TV
        self.photos = []  # {id, player, name, path, ok}, oldest first
        self.checking = []  # shout-outs the host hasn't seen yet: {id, name, text, player}
        self.sounds = collections.deque(maxlen=6)
        self.ballot = None
        self._shouted, self._sounded, self._last_sound = {}, {}, 0
        self.photo_folder = os.path.join(self.folder, "selfies")

    # -- shout-outs ----------------------------------------------------------
    def shout(self, device, text, host=False):
        """Returns True when it goes straight to the TV, False when the host looks first."""
        text = self.clean(plain(text), LONGEST_SHOUT)
        with self.lock:
            me, now = self.player(device), time.time()
            if not self.options["shouts"]:
                raise self.Error("The host has turned shout-outs off.")
            if not text:
                raise self.Error("Type a message first. Emojis don't show on the TV.")
            wait = 15 - (now - self._shouted.get(me["id"], 0))
            if wait > 0:
                raise self.Error("Give the others a go. Try again in %d seconds." % (wait + 1))
            self._shouted[me["id"]] = now
            if self.options["check"] and not host:
                if len(self.checking) >= 30:
                    raise self.Error("The host has a lot to look at. Try again later.")
                self.checking.append({"id": secrets.token_hex(4), "name": me["name"], "text": text, "player": me["id"]})
                self._changed()
                return False
            self._show_shout(me["id"], me["name"], text)
            return True

    def _show_shout(self, player_id, name, text):
        self.shouts.append((time.time(), "shout", name, text, self.photo_of(player_id)))

    # -- selfies ---------------------------------------------------------------
    def add_photo(self, device, data, host=False):
        data = clean_jpeg(data)
        with self.lock:
            me = self.player(device)
            if not self.options["selfies"]:
                raise self.Error("The host has turned selfies off.")
            if not data:
                raise self.Error("That picture didn't work. Try another one.")
            mine = [p for p in self.photos if p["player"] == me["id"]]
            if len(mine) >= PHOTOS_EACH:
                self._drop_photo(mine[0])
            if len(self.photos) >= MAX_PHOTOS:
                raise self.Error("The selfie wall is full.")
            photo = {"id": secrets.token_hex(8), "player": me["id"], "name": me["name"], "ok": host or not self.options["check"]}
            photo["path"] = os.path.join(self.photo_folder, photo["id"] + ".jpg")
            os.makedirs(self.photo_folder, exist_ok=True)
            with open(photo["path"], "wb") as f:
                f.write(data)
            self.photos.append(photo)
            if photo["ok"]:
                self._show_photo(photo)
            self._changed()
            return photo["ok"]

    def next_shout(self):
        """What the TV shows next, messages before pictures; nothing that has waited too long."""
        with self.lock:
            now = time.time()
            for item in [s for s in self.shouts if now - s[0] > (120 if s[1] == "shout" else 45)]:
                self.shouts.remove(item)
            if not self.shouts:
                return None
            item = next((s for s in self.shouts if s[1] == "shout"), self.shouts[0])
            self.shouts.remove(item)
            return item[1:]

    def _show_photo(self, photo):
        self.shouts.append((time.time(), "photo", photo["name"], "", photo["path"]))

    def _drop_photo(self, photo):
        if photo in self.photos:
            self.photos.remove(photo)
        for item in [s for s in self.shouts if s[4] == photo["path"]]:
            self.shouts.remove(item)
            if item[1] == "shout":
                self.shouts.append(item[:4] + ("",))
        try:
            os.remove(photo["path"])
        except OSError:
            pass

    def photo_of(self, player_id):
        """Someone's newest selfie, or ''."""
        return next((p["path"] for p in reversed(self.photos) if p["player"] == player_id and p["ok"]), "")

    def faces_of(self, entry, most=4):
        with self.lock:
            return [f for f in (self.photo_of(i) for i in entry.get("singers", ())) if f][:most]

    def wall(self):
        """[(name, picture)], newest first."""
        with self.lock:
            return [(p["name"], p["path"]) for p in reversed(self.photos) if p["ok"]]

    def picture(self, photo_id, device, host):
        """The file of a selfie, for the host or whoever took it."""
        with self.lock:
            me = self.player(device)
            for p in self.photos:
                if p["id"] == photo_id and (host or me and p["player"] == me["id"]):
                    return p["path"]
        raise self.Error("That picture has gone.")

    def clear_photos(self):
        self.photos = []
        try:
            for name in os.listdir(self.photo_folder):
                if name.endswith(".jpg"):
                    os.remove(os.path.join(self.photo_folder, name))
        except OSError:
            pass

    # -- the host looks first ----------------------------------------------------
    def to_check(self):
        return [{"id": c["id"], "kind": "shout", "name": c["name"], "text": c["text"]} for c in self.checking] + [
            {"id": p["id"], "kind": "photo", "name": p["name"], "text": ""} for p in self.photos if not p["ok"]]

    def decide(self, what, yes):
        """Yes or no to a waiting shout-out or selfie; no also takes a selfie off the wall."""
        with self.lock:
            for c in list(self.checking):
                if c["id"] == what:
                    self.checking.remove(c)
                    if yes:
                        self._show_shout(c["player"], c["name"], c["text"])
            for p in list(self.photos):
                if p["id"] == what:
                    if not yes:
                        self._drop_photo(p)
                    elif not p["ok"]:
                        p["ok"] = True
                        self._show_photo(p)
            self._changed()

    def _fun_goodbye(self, player_id):
        """Someone was sent away: their pictures and messages go too."""
        self.checking = [c for c in self.checking if c["player"] != player_id]
        for p in [p for p in self.photos if p["player"] == player_id]:
            self._drop_photo(p)

    # -- sound effects -----------------------------------------------------------
    def sound(self, name):
        """From the party itself: the meter, the buzzer, the wheel."""
        if self.options["effects"]:
            self.sounds.append(name)

    def play_effect(self, device, name, host=False):
        with self.lock:
            now = time.time()
            if name not in EFFECTS:
                raise self.Error("Unknown sound.")
            if not self.options["effects"]:
                raise self.Error("The host has turned sound effects off.")
            if now - self._last_sound < 1.5:
                raise self.Error("One at a time!")
            wait = 10 - (now - self._sounded.get(device, 0))
            if wait > 0 and not host:
                raise self.Error("Give the others a go. Try again in %d seconds." % (wait + 1))
            self._last_sound = self._sounded[device] = now
            self.sounds.append(name)

    # -- the crowd picks a song --------------------------------------------------
    def open_ballot(self, songs, final=False):
        """songs: [(title, artist)] to draw a few from."""
        with self.lock:
            if self.ballot:
                raise self.Error("There's a vote on already.")
            have = {e["title"].casefold() for e in self.queue}
            fresh = [s for s in songs if not any(s[0].casefold() in t for t in have)]
            picks = random.sample(fresh, min(BALLOT_SONGS, len(fresh)))
            self.ballot = {"id": secrets.token_hex(4), "songs": picks, "ends": time.time() + BALLOT_TIME, "votes": {},
                           "winner": None, "done": False, "hidden": False, "final": final}
            if final:
                self.final = "vote"
            self.shows.append(("note", "Last song of the night! Pick it on your phone" if final else
                               "Crowd vote! Pick the next song on your phone"))
            self._changed()
            return self.ballot

    def choose(self, ballot_id, device, place):
        with self.lock:
            b = self.ballot
            if not b or b["id"] != ballot_id or b["winner"] is not None:
                raise self.Error("That vote has closed.")
            if not isinstance(place, int) or not 0 <= place < len(b["songs"]):
                raise self.Error("Pick one of the songs.")
            b["votes"][device] = place
            phones = {p["device"] for p in self.players.values() if p["device"]}
            if phones <= set(b["votes"]):  # everybody has voted: no need to wait
                b["ends"] = min(b["ends"], time.time() + 2)
            self._changed()

    def count(self, ballot):
        votes = list(ballot["votes"].values())
        return [votes.count(i) for i in range(len(ballot["songs"]))]

    def close_ballot(self):
        """When time is up: the songs in the order of their votes, once. Otherwise None."""
        with self.lock:
            b = self.ballot
            if not b or b["winner"] is not None or time.time() < b["ends"]:
                return None
            counts = self.count(b)
            order = sorted(range(len(b["songs"])), key=lambda i: (-counts[i], random.random()))
            chosen = any(counts) or b["final"]  # the last song comes whether anybody votes or not
            b["winner"] = order[0] if chosen else -1
            if not chosen:
                self.end_ballot("")
                return None
            self._changed()
            return [b["songs"][i] for i in order]

    def end_ballot(self, text):
        with self.lock:
            if self.ballot:
                self.ballot["done"], self.ballot["said"] = True, text
                self.ballot = None
                if text:
                    self.shows.append(("note", text))
                self._changed()
