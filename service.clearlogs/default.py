# -*- coding: utf-8 -*-
import os
import sys

import xbmc
import xbmcgui
import xbmcvfs

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources", "lib"))
import analyse  # noqa: E402
import logs  # noqa: E402


def send_now():
    current = os.path.join(xbmcvfs.translatePath("special://logpath/"), "kodi.log")
    text = logs.redactor()(analyse.shorten(logs.read_log(current)))
    logs.write_text(os.path.join(logs.profile("outbox"), "current.log"), text)
    return logs.share()


def run():
    dialog = xbmcgui.Dialog()
    while True:
        pick = dialog.select("ClearLogs", ["Crashes and versions on all TVs", "Send this TV's log now", "Settings"])
        if pick == 0:
            boxes = logs.everything()
            dialog.textviewer("ClearLogs", logs.overview(boxes) if boxes else
                              "Nothing has been shared yet. Check the sync folder in Settings.")
        elif pick == 1:
            why = send_now()
            dialog.ok("ClearLogs", "Not sent: %s. ClearLogs keeps trying every 5 minutes." % why if why else
                      "Sent. It is in clearlogs/%s as current.log." % logs.box_name())
        elif pick == 2:
            logs.addon().openSettings()
        else:
            return


if __name__ == "__main__":
    run()
