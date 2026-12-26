# -*- coding: utf-8 -*-
"""Lets Kodi mix short sounds into a song. It only does that with 'Play GUI sounds' on Always, so that is switched on
while the quiz is open and put back afterwards (at the next start when Kodi was cut off in between)."""
import json
import os

import xbmc

SETTING, ALWAYS = "audiooutput.guisoundmode", 2


def _rpc(method, **params):
    params["setting"] = SETTING
    try:
        return json.loads(xbmc.executeJSONRPC(json.dumps(
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}))).get("result")
    except ValueError:
        return None


class Mixing:
    def __init__(self, folder):
        self.note = os.path.join(folder, "sound-setting.json")
        self.on = False

    def allow(self):
        self.on = True
        now = (_rpc("Settings.GetSettingValue") or {}).get("value")
        if now is None or now == ALWAYS:
            return
        if not os.path.exists(self.note):
            with open(self.note, "w", encoding="utf-8") as f:
                json.dump(now, f)
        _rpc("Settings.SetSettingValue", value=ALWAYS)

    def put_back(self, shutting_down=False):
        """When Kodi itself is closing the change may not be kept, so the note stays for next time."""
        self.on = False
        try:
            with open(self.note, encoding="utf-8") as f:
                before = json.load(f)
            if not shutting_down:
                os.remove(self.note)
        except (OSError, ValueError):
            return
        if before in (0, 1):
            _rpc("Settings.SetSettingValue", value=before)

    def follow(self, wanted):
        if wanted != self.on:
            self.allow() if wanted else self.put_back()


def forget_pictures(folder):
    """Kodi keeps copies of pictures it has shown. The selfies' copies go as well."""
    def ask(method, **params):
        try:
            return json.loads(xbmc.executeJSONRPC(json.dumps(
                {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}))).get("result")
        except ValueError:
            return None

    found = ask("Textures.GetTextures", properties=["url"],
                filter={"field": "url", "operator": "contains", "value": os.path.basename(folder.rstrip("/\\"))}) or {}
    for t in found.get("textures") or []:
        if "cleartrivia" in t.get("url", ""):
            ask("Textures.RemoveTexture", textureid=t["textureid"])
