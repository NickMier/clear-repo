# -*- coding: utf-8 -*-
"""Saves the selfies to a folder of your own at the end of a party. They are set aside on this box first, so a NAS that
is asleep or off doesn't lose them: they go over the next time karaoke opens."""
import os
import re
import shutil
import time

import xbmcaddon
import xbmcgui
import xbmcvfs

from . import sharing
from .conductor import log

ADDON_ID = "script.clearkaraoke"


def place():
    """Where they go: the folder picked for them, or the ClearSync folder."""
    own = xbmcaddon.Addon(ADDON_ID).getSetting("selfie_folder").strip()
    if own:
        return own.rstrip("/\\") + ("\\" if "\\" in own and "/" not in own else "/")
    base = sharing.folder() or sharing.found_folder()
    return sharing._inside(base) + "selfies/" if base else ""


def set_aside(party, waiting):
    """Tonight's selfies, as <waiting>/<date>/Ava 1.jpg."""
    day = os.path.join(waiting, time.strftime("%Y-%m-%d", time.localtime(party.night["at"])))
    os.makedirs(day, exist_ok=True)
    for photo in [p for p in party.photos if p["ok"]]:
        name = re.sub(r"[^\w -]", "", photo["name"]).strip() or "Selfie"
        n = 1
        while os.path.exists(os.path.join(day, "%s %d.jpg" % (name, n))):
            n += 1
        shutil.copyfile(photo["path"], os.path.join(day, "%s %d.jpg" % (name, n)))


def send(waiting):
    """Copies what was set aside to its place. Returns (how many went, how many are left)."""
    to, went, left = place(), 0, 0
    if not os.path.isdir(waiting):
        return 0, 0
    for day in sorted(os.listdir(waiting)):
        folder = os.path.join(waiting, day)
        names = sorted(os.listdir(folder)) if os.path.isdir(folder) else []
        if to and names:
            xbmcvfs.mkdirs(to + day + "/")
        for name in names:
            source, target, n = os.path.join(folder, name), to + day + "/" + name, 1
            while to and xbmcvfs.exists(target):  # from an earlier party the same day
                n += 1
                target = to + day + "/" + name[:-4] + " (%d).jpg" % n
            size = os.path.getsize(source)
            if to and xbmcvfs.copy(source, target) and xbmcvfs.Stat(target).st_size() == size:
                os.remove(source)
                went += 1
            else:
                left += 1
        if os.path.isdir(folder) and not os.listdir(folder):
            os.rmdir(folder)
    if went or left:
        log("selfies saved: %d, still to go: %d" % (went, left))
    return went, left


def offer(party, waiting):
    """Asks whether to keep tonight's selfies before they are deleted."""
    count = sum(1 for p in party.photos if p["ok"])
    if not count:
        return
    dialog, to = xbmcgui.Dialog(), place()
    many = "tonight's selfie" if count == 1 else "tonight's %d selfies" % count
    if not dialog.yesno("Selfies", "Save %s%s?[CR]Otherwise they are deleted now." % (
            many, " to[CR]" + re.sub(r"//[^/@]*@", "//", to) if to else ""), nolabel="Delete", yeslabel="Save",
            defaultbutton=xbmcgui.DLG_YESNO_YES_BTN):
        return
    if not to:
        chosen = dialog.browseSingle(3, "Choose a folder for the selfies", "files")
        if not chosen:
            dialog.ok("Selfies", "No folder was chosen. The selfies stay on this box, and are saved once you pick a "
                                 "folder in the settings.")
        else:
            xbmcaddon.Addon(ADDON_ID).setSetting("selfie_folder", chosen)
    set_aside(party, waiting)
    went, left = send(waiting)
    if left and place():
        dialog.ok("Selfies", "That folder can't be reached just now, so %s kept on this box. They'll be saved the next "
                             "time ClearKaraoke opens." % ("the selfie is" if left == 1 else "%d selfies are" % left))
    elif went:
        dialog.notification("ClearKaraoke", "Selfies saved")
