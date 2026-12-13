# -*- coding: utf-8 -*-
"""Tools > Import from Seren.

Brings Seren's provider packages and settings (including debrid sign-ins)
into ClearStream on this device without overwriting what you have set up:

- Settings you haven't changed in ClearStream are filled in from Seren.
- Where both have a different value, you choose which to keep.
- Provider packages: copied if ClearStream has none; otherwise you choose.
"""
import os
import shutil
import xml.etree.ElementTree as ET

import xbmcgui
import xbmcvfs

from resources.lib.modules.globals import g

SEREN_DATA = "special://profile/addon_data/plugin.video.seren/"
PROVIDER_ITEMS = ("providerModules", "providers", "providerMedia", "providers.db")
# Never imported: this device's sync set-up and look
SKIP_PREFIXES = ("clearsync.", "clear.")
SKIP_IDS = {"general.displayColor", "general.textColor", "skin.active"}
SECRET_WORDS = ("auth", "token", "secret", "apikey", "refresh", "password", "key")


def _t(i):
    return g.get_language_string(i)


def _read_values(path):
    """{id: (value, is_default)} from a user settings.xml (Kodi format 2)."""
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        return {}
    return {
        el.get("id"): ((el.text or "").strip(), el.get("default") == "true")
        for el in root.iter("setting")
        if el.get("id")
    }


def _definitions():
    """{id: (label text, default value)} from ClearStream's settings definition."""
    out = {}
    try:
        root = ET.parse(os.path.join(g.ADDON_PATH, "resources", "settings.xml")).getroot()
    except (OSError, ET.ParseError):
        return out
    for el in root.iter("setting"):
        sid = el.get("id")
        if not sid:
            continue
        label = ""
        if (el.get("label") or "").isdigit():
            label = _t(int(el.get("label")))
        d = el.find("default")
        out[sid] = (label, (d.text or "").strip() if d is not None else "")
    return out


def _show(sid, val):
    if any(w in sid.lower() for w in SECRET_WORDS):
        return _t(30950) if val else _t(30951)  # "signed in / set" / "not set"
    if val.lower() == "true":
        return _t(30952)
    if val.lower() == "false":
        return _t(30953)
    if val in ("", "None"):
        return _t(30951)
    return val if len(val) <= 28 else val[:27] + "…"


def _has_providers(base):
    return any(
        os.path.isfile(os.path.join(base, i)) if i.endswith(".db")
        else os.path.isdir(os.path.join(base, i)) and bool(os.listdir(os.path.join(base, i)))
        for i in PROVIDER_ITEMS
    )


def _copy_providers(src, dst):
    for item in PROVIDER_ITEMS:
        s, d = os.path.join(src, item), os.path.join(dst, item)
        if not os.path.exists(s):
            continue
        if os.path.isdir(d):
            shutil.rmtree(d, ignore_errors=True)
        elif os.path.isfile(d):
            os.remove(d)
        if os.path.isdir(s):
            shutil.copytree(s, d, ignore=shutil.ignore_patterns("*.pyc", "__pycache__"))
        else:
            shutil.copy2(s, d)


def run():
    dialog = xbmcgui.Dialog()
    seren = xbmcvfs.translatePath(SEREN_DATA)
    mine = xbmcvfs.translatePath(g.ADDON_USERDATA_PATH)
    os.makedirs(mine, exist_ok=True)
    seren_settings = os.path.join(seren, "settings.xml")
    if not os.path.isdir(seren) or not (os.path.isfile(seren_settings) or _has_providers(seren)):
        dialog.ok(g.ADDON_NAME, _t(30943))
        return

    report = []

    # 1) Provider packages
    if _has_providers(seren):
        if not _has_providers(mine):
            _copy_providers(seren, mine)
            report.append(_t(30944))
        else:
            choice = dialog.select(_t(30945), [_t(30946), _t(30947)])
            if choice == 1:
                _copy_providers(seren, mine)
                report.append(_t(30944))
            else:
                report.append(_t(30948))

    # 2) Settings: fill gaps automatically, ask about real conflicts
    seren_vals = _read_values(seren_settings)
    defs = _definitions()
    filled, conflicts = [], []
    for sid, (sval, s_is_default) in seren_vals.items():
        if s_is_default or sid in SKIP_IDS or sid.startswith(SKIP_PREFIXES) or sid not in defs:
            continue
        cval = g.get_setting(sid) or ""
        if cval == sval:
            continue
        label, default = defs[sid]
        if cval in ("", "None", default):
            filled.append((sid, sval))
        elif label:  # visible setting both sides changed: ask
            conflicts.append((sid, label, cval, sval))
        # hidden setting already set in ClearStream (e.g. a newer sign-in): keep it

    for sid, sval in filled:
        g.set_setting(sid, sval)
    if filled:
        report.append(_t(30954).format(len(filled)))

    if conflicts:
        rows = [
            f"{label}:  [COLOR gray]{_show(sid, c)}[/COLOR]  →  {_show(sid, s)}"
            for sid, label, c, s in conflicts
        ]
        picked = dialog.multiselect(_t(30949), rows) or []
        for i in picked:
            g.set_setting(conflicts[i][0], conflicts[i][3])
        report.append(_t(30955).format(len(picked), len(conflicts) - len(picked)))

    if not filled and not conflicts:
        report.append(_t(30956))
    dialog.ok(g.ADDON_NAME, "\n".join(report))
