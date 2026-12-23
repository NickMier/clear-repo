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


def words(text):
    return set(re.findall(r"\w+", clear_search.fold(NOISE.sub(" ", text)))) - {"the", "a", "by", "version"}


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
        self.songs = {}  # every video found so far: phones can only add these

    def search(self, text):
        text = tidy(text, 100)
        if not text:
            return []
        key = clear_search.fold(text)
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.time() - hit[0] < KEEP:
                return hit[1]
        query = text if KARAOKE.search(text) else text + " karaoke"
        address = PLUGIN + "search/?" + urllib.parse.urlencode({"q": query, "params": VIDEOS_ONLY})
        if not self.busy.acquire(timeout=20):
            raise SearchError("Lots of people are searching. Try again in a moment.")
        try:
            files = (_rpc("Files.GetDirectory", {
                "directory": address, "media": "video", "properties": ["title", "studio"]}) or {}).get("files") or []
        finally:
            self.busy.release()
        found = {}
        for item in files:
            url = urllib.parse.urlsplit(item.get("file") or "")
            video_id = urllib.parse.parse_qs(url.query).get("v", [""])[0]
            title = item.get("title") or item.get("label") or ""
            if "/play" not in url.path or not re.fullmatch(r"[\w-]{11}", video_id) or not KARAOKE.search(title):
                continue
            channel = tidy(" ".join(item.get("studio") or [])[:60])
            found.setdefault(video_id, {"v": video_id, "title": song_title(title), "channel": channel})
        songs = list(found.values())
        with self.lock:
            if len(self.cache) > 200:
                self.cache.clear()
            self.cache[key] = (time.time(), songs)
            self.songs.update(found)
        return songs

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

    def another(self, song, tried):
        """A different video of the same song, for when one won't play."""
        wanted = words(song["title"])
        for other in self.search(song["title"]):
            if other["v"] not in tried and wanted and len(wanted & words(other["title"])) >= 0.6 * len(wanted):
                return other
        return None
