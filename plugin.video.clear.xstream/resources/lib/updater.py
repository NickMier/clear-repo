# -*- coding: utf-8 -*-
"""Updates for the Clear Repo edition are delivered by Kodi through Clear Repo.

The original self-updater (which downloaded releases from the upstream
author's GitHub) has been removed so upstream releases can never replace
this fork. These stubs keep existing menu/settings calls working.
"""
import xbmcgui

_MSG = "XStream Player (Clear) is updated automatically through Clear Repo."


def silent_check_on_startup():
    return


def check_and_install_update():
    xbmcgui.Dialog().ok("XStream Player (Clear)", _MSG)


def revert_version_menu():
    xbmcgui.Dialog().ok(
        "XStream Player (Clear)",
        "Rollback isn't available in this edition. " + _MSG,
    )
