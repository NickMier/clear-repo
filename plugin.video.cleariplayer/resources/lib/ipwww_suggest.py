# -*- coding: utf-8 -*-
"""Programme names for the search screen, read from the BBC's own search pages
(the same pages the full search lists)."""
import json
import re
from urllib.parse import quote

from resources.lib import clear_search
from resources.lib.ipwww_common import OpenRequest, unescape


def _open(url):
    return OpenRequest('get', url, timeout=(4, 6))


def _text(value):
    if isinstance(value, dict):
        value = value.get('default') or value.get('title')
    return unescape(value).strip() if isinstance(value, str) else ''


def iplayer(text):
    from resources.lib.ipwww_video import ScrapeJSON
    data = ScrapeJSON(_open('https://www.bbc.co.uk/iplayer/search?q=' + quote(text, safe=''))) or {}
    entities = data.get('entities') or {}
    found = entities.get('elements') or entities.get('results') or [] if isinstance(entities, dict) else entities
    names = []
    for item in found:
        item = item.get('props') or item.get('contentItemProps') or item
        name = _text(item.get('title'))
        if name:
            names.append(name)
    return names


def sounds(text):
    html = _open('https://www.bbc.co.uk/sounds/search?q=' + quote(text, safe=''))
    match = re.search(r'window.__INITIAL_DATA__=(.*?);\s*</script>', html, re.DOTALL)
    names = []
    for part in ((json.loads(match.group(1)).get('data') or {}) if match else {}).values():
        if isinstance(part, dict) and part.get('name') == 'search-results':
            results = (part.get('data') or {}).get('initialResults') or {}
            names += [_text(p.get('headline')) for p in results.get('items') or []]
    return [n for n in names if n]


def ask(suggest):
    """The text to search for, ready to go in an address, or None."""
    text = clear_search.ask('Search iPlayer' if suggest is iplayer else 'Search BBC Sounds', suggest=suggest,
                            addon_id='plugin.video.cleariplayer')
    return quote(text, safe='') if text else None
