# -*- coding: utf-8 -*-
"""Clear search screen: an on-screen keyboard with suggestions that change on
every letter. The same file is used in every Clear add-on.

    query = clear_search.ask("Search films", suggest=fn, history=[...], names=Names(loader))

suggest(text) -> [title, ...] or [(title, detail), ...]; may be slow (web), runs off the main thread
names          -> clear_search.Names: a local list (channels, films...) matched instantly
history        -> past searches, shown before anything is typed and matched as you type
Returns the text to search for, or None if cancelled.
"""
import gc
import heapq
import json
import threading
import time
import unicodedata
import urllib.request

import xbmc
import xbmcaddon
import xbmcgui

TITLE, EDIT, LIST, LIST_TITLE, SEARCH, SPACE, DELETE, CLEAR = 20, 30, 50, 51, 60, 61, 62, 63
KEY_BASE = 1000
KEYS = "abcdefghijklmnopqrstuvwxyz1234567890"
BACK_ACTIONS = (9, 10, 92)
ACTION_ENTER, KEY_VKEY, BUTTON_ENTER = 135, 0xF000, 0xF00D
TYPED = "clear.search.keyboard"  # a real keyboard was used last time: start in the text box
MAX_ITEMS = 40
WAIT = 0.25  # pause in typing before asking a web service


def _log(message):
    xbmc.log("[clear_search] %s" % message, xbmc.LOGWARNING)


def fold(text):
    """Lower case without accents, so 'beyonce' finds 'Beyoncé'."""
    text = (text or "").lower()
    if text.isascii():
        return text
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def get_json(url, timeout=4):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return json.loads(response.read().decode(charset, "replace"))


def match(pairs, text, limit=MAX_ITEMS):
    """The entries of [(folded, original)] that contain the text: names that
    start with it first, then those with a word starting with it."""
    needle = fold(text).strip()
    if not needle:
        return []
    hits = []
    for order, (low, original) in enumerate(pairs):
        at = low.find(needle)
        if at < 0:
            continue
        rank = 0 if at == 0 else 1 if not low[at - 1].isalnum() else 2
        if rank == 2:
            if (" " + needle) in low:
                rank = 1
            elif len(needle) < 3:
                continue
        hits.append((rank, order, original))
    return [original for _rank, _order, original in heapq.nsmallest(limit, hits)]


class Names:
    """A list of names loaded in the background while the screen opens.
    show(name) can tidy a name just before it is displayed."""

    def __init__(self, loader, show=None):
        self.show = show
        self.pairs = []
        self.ready = threading.Event()
        self.on_ready = None
        self._loader = loader
        self._thread = threading.Thread(target=self._load, daemon=True)
        self._thread.start()

    def _load(self):
        try:
            names = dict.fromkeys(n for n in (self._loader() or []) if n)
            self.pairs = [(fold(n), n) for n in names]
        except Exception as exc:  # suggestions must never stop a search
            _log("names not loaded: %r" % exc)
        self.ready.set()
        if self.on_ready:
            self.on_ready()

    def wait(self):
        self._thread.join()

    def match(self, text):
        found = match(self.pairs, text, MAX_ITEMS * 3)
        return [self.show(n) for n in found] if self.show else found


def _pair(entry):
    return (entry, "") if isinstance(entry, str) else (entry[0], entry[1] or "")


def _merge(*groups):
    out, seen = [], set()
    for group in groups:
        for entry in group:
            title, detail = _pair(entry)
            key = fold(title).strip()
            if key and key not in seen:
                seen.add(key)
                out.append((title, detail))
    return out[:MAX_ITEMS]


class SearchWindow(xbmcgui.WindowXMLDialog):
    def __new__(cls, *args, **kwargs):
        return super().__new__(cls, *args)

    def __init__(self, *args, heading="", suggest=None, history=(), names=None, text="", button="Search", recent="Recent searches"):
        super().__init__(*args)
        self.heading, self.suggest, self.names = heading, suggest, names
        self.button, self.recent = button, recent
        self.history = [h for h in history if h]
        self.history_pairs = [(fold(h), h) for h in self.history]
        self.text = text or ""
        self.result = None
        self.closed = False
        self.started = False
        self.shown = None
        self.answers = {}
        self.remote = []
        self.changed = threading.Condition()
        self.version = 0
        self.by_keyboard = False
        self.worker = None
        self.monitor = xbmc.Monitor()

    # -- window ---------------------------------------------------------
    def onInit(self):
        if self.started:
            return
        self.started = True
        self.getControl(TITLE).setLabel(self.heading)
        self.getControl(SEARCH).setLabel(self.button)
        self.getControl(EDIT).setText(self.text)
        typed = xbmcgui.Window(10000).getProperty(TYPED) == "1"
        self.setFocusId(EDIT if typed else KEY_BASE)
        if self.names:
            self.names.on_ready = self._poke
        self.worker = threading.Thread(target=self._work, daemon=True)
        self.worker.start()

    def onClick(self, control_id):
        if control_id == EDIT:
            self._set_text(self.getControl(EDIT).getText(), from_box=True)
        elif control_id == LIST:
            item = self.getControl(LIST).getSelectedItem()
            if item:
                self._finish(item.getLabel())
        elif control_id == SEARCH:
            self._finish(self.text)
        elif control_id == SPACE:
            if self.text and not self.text.endswith(" "):
                self._set_text(self.text + " ")
        elif control_id == DELETE:
            self._set_text(self.text[:-1])
        elif control_id == CLEAR:
            self._set_text("")
        elif KEY_BASE <= control_id < KEY_BASE + len(KEYS):
            xbmcgui.Window(10000).clearProperty(TYPED)
            self.by_keyboard = False
            self._set_text(self.text + KEYS[control_id - KEY_BASE])

    def onAction(self, action):
        code = action.getId()
        if code in BACK_ACTIONS:
            self.closed = True
            self._poke()
            self.close()
            return
        focus = self.getFocusId()
        if focus == EDIT:
            if code >= KEY_VKEY:
                xbmcgui.Window(10000).setProperty(TYPED, "1")
                self.by_keyboard = True
                self._poke()
            if code == ACTION_ENTER or (code >= KEY_VKEY and action.getButtonCode() & 0xFFFF == BUTTON_ENTER):
                self._finish(self.getControl(EDIT).getText())
        elif 58 <= code <= 67 and focus != LIST:  # number buttons on the remote
            self._set_text(self.text + str(code - 58))

    def _finish(self, text):
        text = " ".join((text or "").split())
        if text and not self.closed:
            self.result = text
            self.closed = True
            self._poke()
            self.close()

    def _set_text(self, text, from_box=False):
        if text == self.text:
            return
        self.text = text
        if not from_box:
            self.getControl(EDIT).setText(text)
        self._poke()

    def finish_up(self):
        """Leave nothing running or holding on to the window: Kodi ends the add-on's Python straight after."""
        self.closed = True
        if self.names:
            self.names.on_ready = None
        self._poke()
        if self.worker:
            self.worker.join(6)  # at most one web request (4 s limit) may be finishing
        self.worker = self.names = self.suggest = self.monitor = None

    # -- suggestions (own thread) ---------------------------------------
    def _poke(self):
        with self.changed:
            self.version += 1
            self.changed.notify_all()

    def _enter_pressed(self):
        """Kodi treats Enter in the text box as OK and opens its own keyboard on top. When the text was typed on a
        real keyboard, Enter means search: close that keyboard and do so."""
        if self.by_keyboard and self.text.strip() and xbmc.getCondVisibility("Window.IsActive(virtualkeyboard)"):
            xbmc.executebuiltin("Dialog.Close(virtualkeyboard,true)", True)
            self._finish(self.text)

    def _work(self):
        done = -1
        while not self.closed and not self.monitor.abortRequested():
            with self.changed:
                idle = self.version == done
                if idle:
                    self.changed.wait(0.1 if self.by_keyboard else 1)
                done = self.version if not idle else done
            if idle:
                self._enter_pressed()
                continue
            try:
                self._update(done)
            except Exception as exc:
                if not self.closed:
                    _log("suggestions failed: %r" % exc)

    def _update(self, version):
        text = self.text.strip()
        key = fold(text)
        if not text:
            self.remote = []
            self._show([(h, "") for h in self.history], self.recent if self.history else "Start typing")
            return
        answer = self.answers.get(key)
        # Straight away: past searches, local names, and earlier answers that still fit
        remote = answer if answer is not None else [r for r in self.remote if key in fold(_pair(r)[0])]
        self._show(self._gather(text, remote))
        if not self.suggest or answer is not None:
            if answer is not None:
                self.remote = answer
            return
        deadline = time.time() + WAIT
        with self.changed:
            while self.version == version and time.time() < deadline:
                self.changed.wait(max(0.01, deadline - time.time()))
            if self.version != version:
                return
        try:
            answer = list(self.suggest(text) or [])
        except Exception as exc:
            _log("no suggestions for this text: %r" % exc)
            return
        self.answers[key] = answer
        if self.version == version and not self.closed:
            self.remote = answer
            self._show(self._gather(text, answer))

    def _gather(self, text, remote):
        local = self.names.match(text) if self.names else []
        return _merge(match(self.history_pairs, text, 3), remote, local)

    def _show(self, items, title="Suggestions"):
        if self.closed:
            return
        self.getControl(LIST_TITLE).setLabel(title)
        control = self.getControl(LIST)
        if self.shown and self.getFocusId() == LIST:
            # Someone is choosing: never move a name from under them, only add below
            items = _merge(self.shown, items)
            new = items[len(self.shown):]
        else:
            if items == self.shown:
                return
            control.reset()
            new = items
        self.shown = items
        rows = []
        for name, detail in new:
            row = xbmcgui.ListItem(name, detail, offscreen=True)
            rows.append(row)
        if rows:
            control.addItems(rows)


def ask(heading, suggest=None, history=(), names=None, text="", addon_id=None, **labels):
    """labels: button and recent, the words on the bottom button and above the past entries."""
    try:
        path = (xbmcaddon.Addon(addon_id) if addon_id else xbmcaddon.Addon()).getAddonInfo("path")
        window = SearchWindow("ClearSearch.xml", path, "Default", "1080i",
                              heading=heading, suggest=suggest, history=history, names=names, text=text, **labels)
    except Exception as exc:  # e.g. a skin that can't load the screen: Kodi's own keyboard
        _log("using Kodi's keyboard: %r" % exc)
        return xbmcgui.Dialog().input(heading, text) or None
    window.doModal()
    result = window.result
    window.finish_up()
    del window
    gc.collect()
    return result
