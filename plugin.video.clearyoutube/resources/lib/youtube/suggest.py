# SPDX-License-Identifier: GPL-3.0-only
"""The search screen, with YouTube's own suggestions as you type."""
import urllib.parse

from . import clear_search, kodi

ADDRESS = 'https://suggestqueries.google.com/complete/search?'


def youtube(text):
    query = urllib.parse.urlencode({'client': 'firefox', 'ds': 'yt', 'ie': 'utf-8', 'oe': 'utf-8', 'q': text})
    return [s for s in clear_search.get_json(ADDRESS + query)[1] if isinstance(s, str)]


def ask(heading, history=(), suggest=youtube):
    return clear_search.ask(heading, suggest=suggest, history=history, addon_id=kodi.ADDON_ID)
