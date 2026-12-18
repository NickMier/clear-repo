# -*- coding: utf-8 -*-
"""Sources built into ClearStream, on top of Seren-style provider packages.

* cocoscrapers - runs the scrapers of script.module.cocoscrapers (the module
  Umbrella and the Fen forks use) and hands their torrents to ClearStream's
  normal debrid cache check.
* easynews - searches an Easynews account and returns direct links.

Each entry is a provider tuple in the same shape as installed packages:
(import path, provider name, package name).
"""
import os
import sys

import xbmc
import xbmcvfs

from resources.lib.modules.globals import g

PACKAGE = "clear"
IMPORT_PATH = "resources.lib.modules.clear_scrapers"
COCO_ID = "script.module.cocoscrapers"


def _setting_on(key, default=True):
    val = g.get_setting(key)
    if val in (None, "", "None"):
        return default
    return str(val).lower() == "true"


def coco_path():
    """lib folder of an installed CocoScrapers, or None."""
    path = xbmcvfs.translatePath(f"special://home/addons/{COCO_ID}/lib")
    return path if os.path.isdir(path) else None


def coco_available():
    if not xbmc.getCondVisibility(f"System.AddonIsEnabled({COCO_ID})"):
        return False
    path = coco_path()
    if path and path not in sys.path:
        sys.path.append(path)
    return path is not None


def easynews_ready():
    return bool(
        _setting_on("clear.easynews.enabled", False)
        and g.get_setting("clear.easynews.user")
        and g.get_setting("clear.easynews.pass")
    )


def built_in_providers():
    """Returns {'torrent': [...], 'direct': [...]} of enabled built-in sources."""
    torrent, direct = [], []
    if _setting_on("clear.coco.enabled", True) and coco_available():
        torrent.append((IMPORT_PATH, "cocoscrapers", PACKAGE))
    if easynews_ready():
        direct.append((IMPORT_PATH, "easynews", PACKAGE))
    return {"torrent": torrent, "direct": direct}


def icon(provider_name):
    path = os.path.join(g.IMAGES_PATH, "providerMedia", f"{provider_name}.png")
    return path if xbmcvfs.exists(path) else None
