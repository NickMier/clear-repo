"""Suggestions for the ClearStream searches: IMDb's as-you-type lists (no key
needed), with TMDb filling in when IMDb has few that fit."""
from urllib import parse

from resources.lib.modules import clear_search
from resources.lib.modules.globals import g

FILMS = ("movie", "tvMovie", "short", "video")
SHOWS = ("tvSeries", "tvMiniSeries", "tvSpecial")
ENOUGH = 8


def _imdb(kind, text):
    url = f"https://v3.sg.media-imdb.com/suggestion/{kind}/x/{parse.quote(text.lower(), safe='')}.json?includeVideos=0"
    return clear_search.get_json(url).get("d") or []


def _tmdb(kind, text):
    from resources.lib.indexers.tmdb import TMDBAPI

    query = parse.urlencode({"api_key": TMDBAPI().apiKey, "query": text, "include_adult": "false"})
    return clear_search.get_json(f"https://api.themoviedb.org/3/search/{kind}?{query}").get("results") or []


def _both(text, first, second):
    """IMDb's answers, then TMDb's when there are few (from three letters on: before that
    they are guesses). Either may be down."""
    out, error = [], None
    for source in (first, second):
        if len(out) >= ENOUGH or (out and len(text) < 3):
            break
        try:
            out += source()
        except Exception as exc:
            error = exc
    if error and not out:
        raise error
    return out


def _titles(text, types, kind):
    return _both(
        text,
        lambda: [
            (i["l"], " · ".join(str(p) for p in (i.get("y"), (i.get("s") or "").split(",")[0]) if p))
            for i in _imdb("titles", text)
            if i.get("qid") in types and i.get("l")
        ],
        lambda: [
            (i.get("title") or i.get("name"), (i.get("release_date") or i.get("first_air_date") or "")[:4])
            for i in _tmdb(kind, text)
            if i.get("title") or i.get("name")
        ],
    )


def films(text):
    return _titles(text, FILMS, "movie")


def shows(text):
    return _titles(text, SHOWS, "tv")


def people(text):
    return _both(
        text,
        lambda: [
            (i["l"], i.get("s") or "") for i in _imdb("names", text) if str(i.get("id")).startswith("nm") and i.get("l")
        ],
        lambda: [(i["name"], i.get("known_for_department") or "") for i in _tmdb("person", text) if i.get("name")],
    )


def ask(suggest, history_type, search_history):
    past = []
    if g.get_bool_setting("searchHistory"):
        past = search_history.get_search_history(history_type)
    return clear_search.ask(g.get_language_string(30013), suggest=suggest, history=past, addon_id=g.ADDON_ID)
