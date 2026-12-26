# -*- coding: utf-8 -*-
"""The questions: our own, the Open Trivia Database's and the pictures. No Kodi in here."""
import json
import os
import random

LEVELS = ("easy", "medium", "hard")
CATEGORIES = {"uk": "Scotland & UK", "general": "General knowledge", "screen": "Film & TV", "music": "Music",
              "nature": "Science & nature", "world": "Around the world", "history": "History",
              "sport": "Sport & games", "books": "Books, art & myths", "gaming": "Video games"}
USUAL = [c for c in CATEGORIES if c != "gaming"]
PICTURES = "pictures"
OURS_FIRST = {"easy": 1.0, "medium": 0.5, "hard": 0.5}  # how often one of our own comes up while there are any left


class Bank:
    """Hands out questions. One that has been asked doesn't come back until its pile has run out, however many
    evenings that takes."""

    def __init__(self, folder, profile):
        self.folder, self.note = folder, os.path.join(profile, "asked.json")
        self.piles = {}  # {(category, level): {"own": [...], "more": [...]}}
        for name, kind in (("own", "own"), ("otdb", "more")):
            for q_id, cat, level, ask, *options in self._read(name):
                self.piles.setdefault((cat, level), {"own": [], "more": []})[kind].append(
                    {"id": q_id, "ask": ask, "options": options, "picture": ""})
        self.orders = {}  # {level: [things to put in order]}
        for q_id, level, ask, *things in self._read("order"):
            self.orders.setdefault(level, []).append({"id": q_id, "ask": ask, "things": things})
        self.names = {}  # {(flag or shape, level): the countries}, to make wrong answers from
        for q_id, kind, level, ask, picture, *options in self._read("pictures"):
            self.piles.setdefault((PICTURES, level), {"own": [], "more": []})["own"].append(
                {"id": q_id, "ask": ask, "options": options, "picture": picture, "kind": kind})
            if len(options) == 1:
                self.names.setdefault((kind, level), []).append(options[0])
        try:
            with open(self.note, encoding="utf-8") as f:
                self.asked = {str(i) for i in json.load(f)}
        except (OSError, ValueError, TypeError):
            self.asked = set()

    def _read(self, name):
        with open(os.path.join(self.folder, "questions", name + ".json"), encoding="utf-8") as f:
            return json.load(f)

    def pick(self, category, level):
        pile = self.piles.get((category, level)) or self.piles[("general", level)]
        fresh = {k: [q for q in pile[k] if q["id"] not in self.asked] for k in pile}
        if not any(fresh.values()):
            self.asked -= {q["id"] for k in pile for q in pile[k]}
            fresh = pile
        own = fresh["own"] and (not fresh["more"] or random.random() < OURS_FIRST[level])
        if category == PICTURES:  # as many puzzles as flags and maps, although there are fewer of them
            kinds = {}
            for q in fresh["own"]:
                kinds.setdefault(q["kind"], []).append(q)
            q = random.choice(random.choice(list(kinds.values())))
        else:
            q = random.choice(fresh["own" if own else "more"])
        self.asked.add(q["id"])
        right, wrong = q["options"][0], q["options"][1:]
        if not wrong:
            wrong = random.sample([n for n in self.names[(q["kind"], level)] if n != right], 3)
        options = [right] + wrong
        random.shuffle(options)
        return {"id": q["id"], "ask": q["ask"], "options": options, "right": options.index(right), "picture": q["picture"]}

    def pick_order(self, level):
        """Four things to put in order. "order" holds the places in "options", first to last."""
        pile = self.orders[level]
        fresh = [q for q in pile if q["id"] not in self.asked]
        if not fresh:
            self.asked -= {q["id"] for q in pile}
            fresh = pile
        q = random.choice(fresh)
        self.asked.add(q["id"])
        mixed = list(range(4))
        while mixed == [0, 1, 2, 3]:
            random.shuffle(mixed)
        return {"id": q["id"], "ask": q["ask"], "options": [q["things"][i][0] for i in mixed], "right": -1, "picture": "",
                "notes": [q["things"][i][1] for i in mixed], "order": [mixed.index(i) for i in range(4)]}

    def save(self):
        try:
            with open(self.note + ".new", "w", encoding="utf-8") as f:
                json.dump(sorted(self.asked), f)
            os.replace(self.note + ".new", self.note)
        except OSError:
            pass
