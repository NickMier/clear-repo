# -*- coding: utf-8 -*-
"""Background music through Kodi's own player. Kodi mixes the sound effects over it (see sounds.py)."""
import os
import random
import struct
import time

import xbmc
import xbmcgui

LEVELS = {"off": None, "quiet": -8, "normal": 0, "loud": 5}  # decibels
QUIZ = ("quiz-1", "quiz-2", "quiz-3", "quiz-4")


def _crc(data):
    crc = 0
    for byte in data:
        crc ^= byte << 24
        for _ in range(8):
            crc = (crc << 1 ^ 0x04C11DB7 if crc & 0x80000000 else crc << 1) & 0xFFFFFFFF
    return crc


def at_level(data, decibels):
    """The same Opus file, louder or quieter: the header has a field for it that players follow. The volume of the
    TV itself is left alone."""
    start = data.find(b"OpusHead")
    if data[:4] != b"OggS" or not 0 < start < 300:
        return data
    size = 27 + data[26] + sum(data[27:27 + data[26]])
    page = bytearray(data[:size])
    struct.pack_into("<h", page, start + 16, struct.unpack_from("<h", page, start + 16)[0] + int(decibels * 256))
    page[22:26] = b"\0\0\0\0"
    page[22:26] = struct.pack("<I", _crc(page))
    return bytes(page) + data[size:]


class Music:
    def __init__(self, source, folder):
        self.source, self.folder = source, os.path.join(folder, "music")
        self.player = xbmc.Player()
        self.pool, self.left, self.name, self.path, self.level = (), [], "", "", None
        self.started, self.failed, self.odd_since = 0, 0, 0

    def _file(self, name, level):
        source = os.path.join(self.source, name + ".opus")
        if not LEVELS[level]:
            return source
        path = os.path.join(self.folder, "%s-%s-%d.opus" % (name, level, os.path.getsize(source)))
        if not os.path.exists(path):
            os.makedirs(self.folder, exist_ok=True)
            with open(source, "rb") as f:
                data = at_level(f.read(), LEVELS[level])
            with open(path + ".new", "wb") as f:
                f.write(data)
            os.replace(path + ".new", path)
        return path

    def _ours(self):
        try:
            return bool(self.path) and self.player.isPlaying() and self.player.getPlayingFile() == self.path
        except RuntimeError:
            return False

    def _next(self):
        if not self.left:
            self.left = random.sample(self.pool, len(self.pool))
        self.name = self.left.pop()
        self.path = self._file(self.name, self.level)
        item = xbmcgui.ListItem(self.name, offscreen=True)
        item.setInfo("music", {"title": "ClearTrivia"})
        self.started = time.time()
        self.player.play(self.path, item, True)  # True: no full screen

    def follow(self, pool, level, paused):
        """Called all the time with what should be playing."""
        if level != self.level or pool != self.pool:
            changed, self.pool, self.level, self.failed = pool != self.pool, pool, level, 0
            if changed:
                self.left = [n for n in self.left if n in pool]
            elif self.path and self.name in pool:  # only louder or quieter: the same one again
                self.left.append(self.name)
            if LEVELS[level] is None:
                return self.stop()
            return self._next()
        if LEVELS[self.level] is None or self.failed > 3:
            return None
        if not self._ours():
            if time.time() - self.started > 5:
                self.failed = 0 if time.time() - self.started > 30 else self.failed + 1
                self._next()
            return None
        # The music stops with the quiz, however either was paused. A moment's difference is normal
        if xbmc.getCondVisibility("Player.Paused") != paused:
            self.odd_since = self.odd_since or time.time()
            if time.time() - self.odd_since > 0.6:
                self.odd_since = 0
                self.player.pause()
        else:
            self.odd_since = 0
        return None

    def stop(self):
        if self._ours():
            self.player.stop()
        self.path = ""
