# -*- coding: utf-8 -*-
"""The course of the evening: carrying on after a restart, videos nobody wants again, and last orders.
Mixed into Party; no Kodi in here."""
import json
import os
import re
import time

STILL_ON = 12 * 3600  # a party can be carried on this long after it was last seen
SONG_TAKES = 270  # seconds, with the countdown
TELL_AT = (30, 10)  # minutes before last orders
CLOSERS = [tuple(s.split("|")) for s in (
    "Angels|Robbie Williams;Hey Jude|The Beatles;Don't Stop Believin'|Journey;Sweet Caroline|Neil Diamond;"
    "Bohemian Rhapsody|Queen;My Way|Frank Sinatra;Loch Lomond|Runrig;I'm Gonna Be (500 Miles)|The Proclaimers;"
    "New York, New York|Frank Sinatra;(I've Had) The Time of My Life|Bill Medley and Jennifer Warnes;"
    "Don't Look Back in Anger|Oasis;We Are the Champions|Queen;Livin' on a Prayer|Bon Jovi;"
    "Always Look on the Bright Side of Life|Monty Python;Closing Time|Semisonic;Piano Man|Billy Joel").split(";")]
KEEP = ("players", "queue", "pending", "votes", "night", "photos", "checking", "held", "last", "final", "vote_on")


class Evening:
    def _evening_begins(self):
        self.banned = self._read("banned.json", {})  # {video: title}
        self.last = 0  # when last orders are, or 0
        self.final = ""  # then: "vote", "song" and "done"
        self._told, self._noted = set(), ""

    # -- carrying on after a restart ---------------------------------------------
    def note_down(self, code, hosts):
        """Called every second or so: writes what is needed to carry on, when it has changed."""
        with self.lock:
            if self.over or not (self.players or self.queue or self.night["songs"]):
                return
            now = {k: getattr(self, k) for k in KEEP}
            if self.current:  # cut off in the middle: that song goes again
                now["queue"] = [self.current] + self.queue
            now["code"], now["hosts"] = code, sorted(hosts)
            text = json.dumps(now, sort_keys=True)
            if text != self._noted:
                self._write("tonight.json", dict(now, seen=int(time.time())))
                self._noted = text

    def unfinished(self):
        """The party that was on when karaoke last closed without finishing, or None."""
        was = self._read("tonight.json", {})
        try:
            if not 0 <= time.time() - was["seen"] < STILL_ON or not re.fullmatch(r"[A-Z2-9]{5}", was["code"]):
                return None
            if not isinstance(was["hosts"], list):
                return None
            if not all(isinstance(was[k], type(getattr(self, k)) if k != "vote_on" else (dict, type(None))) for k in KEEP):
                return None
            return was
        except (KeyError, TypeError):
            return None

    def restore(self, was):
        with self.lock:
            for k in KEEP:
                setattr(self, k, was[k])
            self.photos = [p for p in self.photos if os.path.exists(p["path"])]
            if self.final == "vote" or self.final == "song" and not any(e.get("final") for e in self.queue):
                self.final = ""
            self._changed()

    def forget(self):
        """This party is finished, or isn't wanted: nothing of it stays."""
        with self.lock:
            self.clear_photos()
            try:
                os.remove(os.path.join(self.folder, "tonight.json"))
            except OSError:
                pass

    # -- videos not to use again ---------------------------------------------------
    def ban(self, song):
        with self.lock:
            self.banned[song["v"]] = song["title"]
            self._write("banned.json", self.banned)
            if any(f["v"] == song["v"] for f in self.favourites):
                self.favourite(song, False)
            self._changed()

    def unban(self, video_id):
        with self.lock:
            self.banned.pop(video_id, None)
            self._write("banned.json", self.banned)
            self._changed()

    def allowed(self, listed):
        return [s for s in listed if s["v"] not in self.banned]

    def swap(self, entry_id, other):
        """Another video for a waiting song, or None to take the song out."""
        with self.lock:
            for i, e in enumerate(self.queue):
                if e["id"] == entry_id:
                    if other:
                        e.update({k: other.get(k, "") for k in ("v", "title", "channel")})
                    else:
                        del self.queue[i]
                    self._changed()

    def again(self, entry, other):
        """The song that was on goes next once more, with another video."""
        with self.lock:
            self.queue.insert(0, dict(entry, **{k: other.get(k, "") for k in ("v", "title", "channel")}))
            self._changed()

    # -- last orders -------------------------------------------------------------------
    def set_last(self, clock):
        """'23:30', the next time that comes round, or '' for none."""
        with self.lock:
            if not clock:
                self.last = 0
            else:
                found = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(clock))
                if not found:
                    raise self.Error("Pick a time, like 23:30.")
                day = list(time.localtime())
                day[3:6] = [int(found.group(1)), int(found.group(2)), 0]
                day[8] = -1
                at = time.mktime(tuple(day))
                if at <= time.time():
                    day[2] += 1
                    at = time.mktime(tuple(day))
                self.last = int(at)
            self.final, self._told = "", {m for m in TELL_AT if self.last and self.last - time.time() < m * 60}
            self._changed()

    def last_clock(self):
        return time.strftime("%H:%M", time.localtime(self.last)) if self.last else ""

    def minutes_left(self):
        return max(0, int((self.last - time.time() + 59) // 60)) if self.last else None

    def full_up(self):
        """Would one more song run past last orders?"""
        with self.lock:
            waiting = len(self.queue) + len(self.pending) + (1 if self.current else 0)
            return bool(self.last) and time.time() + (waiting + 1) * SONG_TAKES > self.last + SONG_TAKES / 2

    def last_line(self):
        """For the TV, or ''."""
        if not self.last:
            return ""
        if self.final == "done":
            return "That was the last song!"
        left = self.minutes_left()
        return "Last orders at %s%s" % (self.last_clock(), ", %d minute%s left" % (left, "" if left == 1 else "s")
                                        if 0 < left <= 60 else "")

    def tick(self, playing):
        """Tells the room when time is running out. True when the last song should be picked now."""
        with self.lock:
            if not self.last:
                return False
            left = (self.last - time.time()) / 60
            for m in TELL_AT:
                if left <= m and m not in self._told:
                    self._told.add(m)
                    if playing and left > 1:
                        self.shows.append(("note", "Last orders at %s: %d minutes left!" % (self.last_clock(), int(left + .99))))
            return left <= 0 and not (self.final or self.queue or self.current or self.held or self.ballot)
