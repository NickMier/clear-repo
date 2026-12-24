# -*- coding: utf-8 -*-
"""Karaoke versions on YouTube, found through ClearYouTube so there is one add-on to keep working with YouTube."""
import json
import re
import threading
import time
import urllib.parse

import xbmc

from . import clear_search
from .party import tidy

PLUGIN = "plugin://plugin.video.clearyoutube/"
VIDEOS_ONLY = "EgIQAQ=="  # YouTube's own "type: video" filter; also keeps these out of ClearYouTube's search history
SUGGEST = "https://suggestqueries.google.com/complete/search?"
KARAOKE = re.compile(r"karaoke|instrumental|sing[\s-]?along|backing track|minus one", re.I)
NOISE = re.compile(
    r"karaoke|instrumental|sing[\s-]?along|backing track|minus one|with lyrics|lyrics|lyric video|official|"
    r"\bhd\b|\b4k\b|no (?:lead|guide) (?:vocal|melody)s?|in the style of|made famous by|originally performed by", re.I)
DUET = re.compile(r"\bduets?\b", re.I)
# The other singer is on the recording already: fine alone, no good for two people
PART = re.compile(r"(?:[\w']+\s+){0,2}part only|you sing (?:the )?[\w']+(?: part)?|(?:duet|sing) with (?!(?:lyrics|words|on|backing|a)\b)[\w']+|"
                  r"duet(?: karaoke)? for (?:fe)?males?|with (?:fe)?male (?:voice|vocals?|singer)|"
                  r"(?<=\()[\w' .]+ part(?=\))", re.I)
LYRICS = re.compile(r"\blyrics?\b", re.I)
OFFICIAL = re.compile(r"official (?:music |hd |4k )?video|music video", re.I)
STILL = re.compile(r"\blyrics?\b|\baudio\b|visuali[sz]er", re.I)  # a picture or words, not a music video
# Not the record itself
OTHER = re.compile(r"\b(?:unofficial|fan[ -]?made|making of|behind the scenes|rock band|guitar hero|covers?|covered|reaction|reacts?|remix|mashup|parody|tutorial|lesson|chords|nightcore|sped up|"
                   r"slowed|piano version|(?:no|without|off) vocals?|tribute|8d|live|1 hour|trailer|teasers?|translated|translation|traducida|espa[nñ]ol|letra)\b", re.I)
PLAIN = ("part", "only", "male", "female", "boy", "girl", "you", "sing", "the", "with", "me", "duet", "for", "voice")
KEEP = 600


class SearchError(Exception):
    pass


def play_url(video_id):
    return PLUGIN + "play/?" + urllib.parse.urlencode({"v": video_id})


def song_title(title):
    """'ABBA - Dancing Queen (Karaoke Version)' -> 'ABBA - Dancing Queen'"""
    text = re.sub(r"[(\[{][^)\]}]*[)\]}]", lambda m: "" if NOISE.search(m.group()) else m.group(), title)
    parts = [p.strip() for p in re.split(r"\s*[|•♪♫🎤]+\s*", text) if p.strip()]
    parts = [p for p in parts if not KARAOKE.search(p)] or parts[:1]
    text = parts[0] if parts else title
    text = re.sub(r"(?i)[\s\-–:]*\bkaraoke\b(?:\s+(?:version|songs?|video|hd))*(?:\s+with lyrics)?[\s\-–:]*", " - ", text)
    text = re.sub(r"(?i)\s+(?:4k|hd|uhd|hq)\b(?=\s*(?:-|$|4k|hd))", "", text)
    text = re.sub(r"(?i)\s-\s+by\s+", " - ", text)
    text = re.sub(r"(\s+-)+\s+-\s+", " - ", text).strip(" -–:,")
    return tidy(text or title)


def titled(title):
    """The tidy title, still saying so when it is a duet version or has one singer's part left out."""
    text, part = song_title(title), PART.search(title)
    if part:
        what = " ".join(w.lower() if w.lower() in PLAIN else w for w in NOISE.sub(" ", part.group()).split())
        rest = tidy(" ".join(PART.sub(" ", text).split()).strip(" -–:,|()[]")) or text
        return "%s (%s)" % (rest, what[:1].upper() + what[1:])
    if DUET.search(title) and not DUET.search(text):
        return text + " (Duet)"
    return text


def is_part(title):
    return bool(PART.search(title))


def is_duet(title):
    return bool(DUET.search(title)) and not is_part(title)


def words(text):
    return set(re.findall(r"\w+", clear_search.fold(NOISE.sub(" ", PART.sub(" ", text))))) - {"the", "a", "by", "version", "duet"}


def _rpc(method, params):
    answer = json.loads(xbmc.executeJSONRPC(json.dumps(
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params})))
    if "error" in answer:
        raise SearchError("YouTube search isn't answering. Is ClearYouTube installed and switched on?")
    return answer.get("result")


class YouTube:
    def __init__(self):
        self.lock = threading.Lock()
        self.busy = threading.BoundedSemaphore(2)  # a room full of phones mustn't swamp a small box
        self.cache = {}
        self.allowed = lambda songs: songs  # leaves out videos the host doesn't want again
        self.songs = {}  # every video found so far: phones can only add these

    def search(self, text, duet=False):
        """duet: versions marked as duets come first. Ones with a singer on them already always come last."""
        text = tidy(text, 100)
        if not text:
            return []
        if duet and not DUET.search(text):  # this way round finds the most
            text += " duet" if KARAOKE.search(text) else " karaoke duet"
        key = clear_search.fold(text)
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.time() - hit[0] < KEEP:
                return self.allowed(hit[1])
        query = text if KARAOKE.search(text) else text + " karaoke"
        found = {}
        for video_id, title, channel, _long in self._listed(query):
            if KARAOKE.search(title):
                found.setdefault(video_id, {"v": video_id, "title": titled(title), "channel": channel})
        songs = sorted(found.values(), key=lambda s: 2 if is_part(s["title"]) else
                       0 if DUET.search(text) and is_duet(s["title"]) else 1)
        with self.lock:
            if len(self.cache) > 200:
                self.cache.clear()
            self.cache[key] = (time.time(), songs)
            self.songs.update(found)
        return self.allowed(songs)

    def _listed(self, query):
        """[(video, title, channel, seconds)] as YouTube lists them."""
        address = PLUGIN + "search/?" + urllib.parse.urlencode({"q": query, "params": VIDEOS_ONLY})
        if not self.busy.acquire(timeout=20):
            raise SearchError("Lots of people are searching. Try again in a moment.")
        try:
            files = (_rpc("Files.GetDirectory", {
                "directory": address, "media": "video", "properties": ["title", "studio", "runtime"]}) or {}).get("files") or []
        finally:
            self.busy.release()
        out = []
        for item in files:
            url = urllib.parse.urlsplit(item.get("file") or "")
            video_id = urllib.parse.parse_qs(url.query).get("v", [""])[0]
            if "/play" in url.path and re.fullmatch(r"[\w-]{11}", video_id):
                out.append((video_id, item.get("title") or item.get("label") or "",
                            tidy(" ".join(item.get("studio") or [])[:60]), item.get("runtime") or 0))
        return out

    def originals(self, idea, video=False, artist=""):
        """The song as it was recorded, for the background: lyric videos, or music videos. Best first, and somebody
        else's version of it ('by' is False) after the artist's own."""
        wanted, out, who = words(idea), [], words(artist) - {"and"}
        good = OFFICIAL if video else LYRICS
        for video_id, title, channel, long in self._listed(idea + (" official video" if video else " lyrics")):
            match = len(wanted & words(title)) / max(1, len(wanted))
            if match < 0.6 or not 90 <= (long or 200) <= 480 or OTHER.search(title) or KARAOKE.search(title) \
                    or KARAOKE.search(channel) or "sing king" in channel.lower():
                continue
            by = not who or bool(who & words(title + " " + channel))
            out.append((not by, 0 if good.search(title) else 2 if video and STILL.search(title) else 1, -match, len(out),
                        {"v": video_id, "title": song_title(title), "channel": channel, "by": by}))
        return self.allowed([o[-1] for o in sorted(out, key=lambda o: o[:4])])

    def suggest(self, text):
        """What people search for, without the word karaoke on the end."""
        query = urllib.parse.urlencode(
            {"client": "firefox", "ds": "yt", "ie": "utf-8", "oe": "utf-8", "q": text + " karaoke"})
        out = {}
        for entry in clear_search.get_json(SUGGEST + query)[1]:
            if isinstance(entry, str):
                name = " ".join(re.sub(r"(?i)\b(karaoke|version|with lyrics|lyrics|instrumental)\b", " ", entry).split())
                if name:
                    out.setdefault(name, None)
        return list(out)

    def duet_of(self, song):
        """A duet version of a song, or None."""
        if is_duet(song["title"]):
            return None
        wanted = words(song["title"])
        for other in self.search(" ".join(re.findall(r"[\w']+", re.sub(r"\([^)]*\)", "", PART.sub("", song["title"])))), True):
            if is_duet(other["title"]) and other["v"] != song["v"] and wanted \
                    and len(wanted & words(other["title"])) >= 0.6 * len(wanted):
                return other
        return None

    def another(self, song, tried):
        """A different video of the same song, for when one won't play."""
        wanted = words(song["title"])
        for other in self.search(song["title"]):
            if other["v"] not in tried and wanted and len(wanted & words(other["title"])) >= 0.6 * len(wanted):
                return other
        return None
