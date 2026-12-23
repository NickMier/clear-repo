# -*- coding: utf-8 -*-
"""Shares favourites and sung-before between TVs through a folder on the network.

Each TV writes only its own file (<ClearSync>/clearkaraoke/<this TV>.json) and reads the others', so two TVs
can never overwrite each other. Off until it is switched on for a TV, which can send, get, or do both."""
import json
import re
import threading
import time

import xbmc
import xbmcaddon
import xbmcvfs

from .conductor import log

ADDON_ID = "script.clearkaraoke"
OFF, SEND, GET, BOTH = range(4)
WAYS = ["Off", "Send this TV's lists to other TVs", "Get other TVs' lists", "Send and get"]
SHORT = ["Off", "Sending", "Getting", "Sending and getting"]
EVERY = 60
BIGGEST = 2 * 1024 * 1024


def way():
    try:
        value = xbmcaddon.Addon(ADDON_ID).getSettingInt("share_way")
    except (RuntimeError, TypeError):
        return OFF
    return value if value in (SEND, GET, BOTH) and folder() else OFF


def folder():
    return xbmcaddon.Addon(ADDON_ID).getSetting("share_folder").strip()


def found_folder():
    """The ClearSync folder ClearIPTV or ClearStream already uses on this TV, to offer."""
    for addon_id, setting in (("plugin.video.cleariptv", "sync_folder"), ("plugin.video.clearstream", "clearsync.folder")):
        try:
            value = xbmcaddon.Addon(addon_id).getSetting(setting).strip()
        except RuntimeError:  # not installed
            continue
        if value:
            return value
    return ""


def _inside(base):
    return base.rstrip("/\\") + ("\\" if "\\" in base and "/" not in base else "/") + "clearkaraoke/"


class Sharing:
    def __init__(self, party):
        self.party = party
        self.lock = threading.Lock()
        self.sent = None  # what our file holds, as far as we know
        self.stamps = {}  # other TVs' files already taken in
        self.note = ""
        self.wake = threading.Event()
        self.closing = False
        self.thread = threading.Thread(target=self._run, daemon=True)

    def begin(self):
        self.thread.start()

    def end(self, wait=10):
        """One last send, so the last song is shared too."""
        self.closing = True
        self.wake.set()
        self.thread.join(wait)

    def _run(self):
        while True:
            closing = self.closing
            self.sync()
            if closing:
                return
            if not self.closing:
                self.wake.wait(EVERY)
            self.wake.clear()

    def sync(self):
        """True if it worked (or is off)."""
        with self.lock:
            now = way()
            if now == OFF:
                self.note, self.sent, self.stamps = "", None, {}
                return True
            try:
                target = _inside(folder())
                if not xbmcvfs.exists(target):
                    xbmcvfs.mkdirs(target)
                if now in (GET, BOTH):
                    self._get(target)
                if now in (SEND, BOTH):
                    self._send(target)
                self.note = "last shared at " + time.strftime("%H:%M")
                return True
            except Exception as exc:  # the NAS being off must never spoil the party
                log("sharing: %r" % exc, xbmc.LOGWARNING)
                self.note = "can't reach the folder"
                return False

    @staticmethod
    def _read(path):
        f = xbmcvfs.File(path)
        try:
            if f.size() > BIGGEST:
                return ""
            return f.read()
        finally:
            f.close()

    def _get(self, target):
        _dirs, files = xbmcvfs.listdir(target)
        for name in files:
            if not re.fullmatch(r"[0-9a-f]{16}\.json", name) or name == self.party.box + ".json":
                continue
            text = self._read(target + name)
            if not text or self.stamps.get(name) == text:
                continue
            try:
                self.party.take_in(json.loads(text))
            except (ValueError, TypeError, AttributeError):
                log("sharing: %s is incomplete, trying again later" % name)
                continue
            self.stamps[name] = text

    def _send(self, target):
        text = json.dumps(self.party.to_share(xbmc.getInfoLabel("System.FriendlyName")), ensure_ascii=False)
        if text == self.sent:
            return
        path = target + self.party.box + ".json"
        f = xbmcvfs.File(path, "w")
        try:
            done = f.write(text)
        finally:
            f.close()
        if not done or self._read(path) != text:
            raise OSError("couldn't write to the folder")
        self.sent = text
