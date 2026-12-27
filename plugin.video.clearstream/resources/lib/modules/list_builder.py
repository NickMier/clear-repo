import datetime

import xbmcplugin

from resources.lib.common import tools
from resources.lib.database.trakt_sync import movies
from resources.lib.database.trakt_sync import shows
from resources.lib.modules.globals import g


class ListBuilder:
    """
    Ease of use class to handle building menus of lists or list items
    """

    def __init__(self):
        self.date_delay = g.get_bool_setting("general.datedelay")
        self.title_appends_mixed = g.get_setting("general.appendtitles")
        self.title_appends_general = g.get_setting("general.appendepisodegeneral")
        self.flatten_episodes = g.get_bool_setting("general.flatten.episodes")
        self.page_limit = g.get_int_setting("item.limit")
        self.hide_unaired = g.get_bool_setting("general.hideUnAired")
        self.list_title_appends = g.get_int_setting("general.appendListTitles")
        self.show_original_title = g.get_bool_setting("general.meta.showoriginaltitle", False)
        # Rating after film/show titles in lists: 0 off, 1 IMDb only,
        # 2 IMDb (or TMDb/Trakt when there's no IMDb score)
        _rs = g.get_setting("clear.listRatingMode")
        self.list_rating = int(_rs) if str(_rs).isdigit() else 2
        _et = g.get_setting("clear.showEndTime")
        self.show_end_time = str(_et).lower() != "false"
        self.show_next_episode = str(g.get_setting("clear.showNextEpisode")).lower() != "false"
        self.scores_in_plot = str(g.get_setting("clear.infoScores")).lower() != "false"
        self.next_episodes = {}
        self.nas_library = None
        if str(g.get_setting("clear.arr.badge")).lower() != "false":
            try:
                from resources.lib.modules import clear_arr

                if clear_arr.configured("radarr") or clear_arr.configured("sonarr"):
                    self.nas_library = clear_arr.library()
            except Exception:
                self.nas_library = None

    def season_list_builder(self, show_id, **params):
        """
        Builds a menu list of a shows seasons
        :param show_id: Trakt ID of show
        :param params: Parameters to send to common_menu_builder method
        :return: List list_items if smart_play Kwarg is True else None
        """
        return self._common_menu_builder(
            shows.TraktSyncDatabase().get_season_list(show_id, **params), g.CONTENT_SEASON, "seasonEpisodes", **params
        )

    def episode_list_builder(self, trakt_show_id, trakt_season=None, **params):
        """
        Builds a menu list of a episodes for specified show's season
        :param trakt_show_id: Trakt ID of show
        :param trakt_season: season number
        :param params: Parameters to send to common_menu_builder method
        :return: List list_items if smart_play Kwarg is True else None
        """
        params["is_folder"] = False
        params["is_playable"] = True
        action = "getSources"

        return self._common_menu_builder(
            shows.TraktSyncDatabase().get_episode_list(
                trakt_show_id, trakt_season, minimum_episode=params.pop("minimum_episode", None), **params
            ),
            g.CONTENT_EPISODE,
            action,
            **params,
        )

    def mixed_episode_builder(self, trakt_list, **params):
        """
        Builds a menu list of episodes of mixed shows/seasons
        :param trakt_list: List of episode objects
        :param params: Parameters to send to common_menu_builder method
        :return: List list_items if smart_play Kwarg is True else None
        """
        params["is_folder"] = False
        params["is_playable"] = True
        params["mixed_list"] = True
        action = "getSources"

        return self._common_menu_builder(
            shows.TraktSyncDatabase().get_mixed_episode_list(trakt_list, **params), g.CONTENT_EPISODE, action, **params
        )

    def show_list_builder(self, trakt_list, **params):
        """
        Builds a menu list of shows
        :param trakt_list: List of show objects
        :param params: Parameters to send to common_menu_builder method
        :return: List list_items if smart_play Kwarg is True else None
        """
        action = "flatEpisodes" if self.flatten_episodes else "showSeasons"
        if g.get_bool_setting("smartplay.clickresume"):
            params["is_folder"] = False
            params["is_playable"] = True
            action = "forceResumeShow"

        self._common_menu_builder(
            shows.TraktSyncDatabase().get_show_list(trakt_list, **params), g.CONTENT_SHOW, action, **params
        )

    def movie_menu_builder(self, trakt_list, **params):
        """
        Builds a mneu list of movies
        :param trakt_list: List of movie objects
        :param params: Parameters to send to common_menu_builder method
        :return: List list_items if smart_play Kwarg is True else None
        """
        params["is_folder"] = False
        params["is_playable"] = True
        action = "getSources"

        return self._common_menu_builder(
            movies.TraktSyncDatabase().get_movie_list(trakt_list, **params), g.CONTENT_MOVIE, action, **params
        )

    def lists_menu_builder(self, trakt_list, **params):
        """
        Builds a menu list of lists
        :param trakt_list: List of list objects
        :param params: Parameters to send to common_menu_builder method
        :return: List list_items if smart_play Kwarg is True else None
        """
        # Lists whose owner Trakt no longer shows (deleted or private
        # accounts) can't be opened, so leave them out instead of failing
        usable = [i for i in trakt_list if (i.get("info") or {}).get("username")]
        if len(usable) != len(trakt_list):
            g.log(f"Skipped {len(trakt_list) - len(usable)} list(s) with no owner on Trakt", "info")
        self._common_menu_builder(
            [dict(item, art=g.create_icon_dict("list", g.ICONS_PATH)['art']) for item in usable],
            g.CONTENT_MENU,
            "traktList",
            **params,
        )

    def _common_menu_builder(self, trakt_list, content_type, action="getSources", **params):
        if len(trakt_list) == 0:
            g.log("We received no titles to build a list", "warning")
            g.cancel_directory()
            return

        list_items = []
        smart_play = params.pop("smart_play", False)
        no_paging = params.pop("no_paging", False)
        sort = params.pop("sort", False)
        prepend_date = params.pop("prepend_date", False)
        mixed_list = params.pop("mixed_list", False)
        next_args = params.pop("next_args", None)

        params.pop("hide_unaired", None)
        params.pop("hide_watched", None)
        params.pop("ignore_cache", None)

        try:
            params["bulk_add"] = True
            list_items = [
                g.add_directory_item(
                    item.get("name"), action=action, menu_item=item, action_args=item.get("args"), **params
                )
                for item in self._post_process_list(trakt_list, prepend_date, mixed_list)
                if item is not None
            ]

            if smart_play:
                return list_items
            else:
                xbmcplugin.addDirectoryItems(g.PLUGIN_HANDLE, list_items, len(list_items))
        except Exception as e:
            g.log_stacktrace()
            if not smart_play:
                g.cancel_directory()
            raise e

        finally:
            if not smart_play:
                if (
                    not (g.FROM_WIDGET and g.get_bool_setting("general.widget.hide_next"))
                    and not no_paging
                    and len(list_items) >= self.page_limit
                ):
                    g.REQUEST_PARAMS["page"] = g.PAGE + 1
                    if next_args:
                        g.REQUEST_PARAMS["action_args"] = next_args
                    elif g.REQUEST_PARAMS.get("action_args") is not None:
                        g.REQUEST_PARAMS["action_args"] = g.REQUEST_PARAMS.get("action_args")
                    params = g.REQUEST_PARAMS
                    params.update({"special_sort": "bottom"})
                    g.add_directory_item(
                        g.get_language_string(33078, addon=False),
                        menu_item=g.create_icon_dict("next", base_path=g.ICONS_PATH),
                        **params,
                    )
                g.close_directory(content_type, sort=sort)

    def is_aired(self, item):
        """
        Confirms supplied item has aired based on meta
        :param info: Meta of item
        :return: Bool, True if object has aired else False
        """
        air_date = item.get("air_date", item["info"].get("aired", item["info"].get("premiered")))

        if not air_date:
            return False

        if int(air_date[:4]) < 1970:
            return True

        air_date = tools.parse_datetime(air_date, False)
        if self.date_delay:
            air_date += datetime.timedelta(days=1)

        return air_date < datetime.datetime.utcnow()

    def _post_process_list(self, item_list, prepend_date=False, mixed_list=False):
        if self.show_next_episode:
            show_ids = [
                i.get("trakt_id") or i.get("info", {}).get("trakt_id")
                for i in item_list
                if i and i.get("info", {}).get("mediatype") == "tvshow"
            ]
            if show_ids:
                from resources.lib.modules import clear_more

                self.next_episodes = clear_more.next_episodes(show_ids)
        return [self._post_process(item, prepend_date, mixed_list) for item in item_list]

    def _post_process(self, item, prepend_date=False, mixed_list=False):
        if not item:
            return

        if self.show_original_title and item.get("info", {}).get("originaltitle"):
            name = item.get("info", {}).get("originaltitle")
        else:
            name = item.get("info", {}).get("title")

        if not name:
            g.log(f"Item has no title: {item}", "error")

        if item["info"]["mediatype"] != "list" and not self.hide_unaired and not self.is_aired(item):
            name = g.color_string(tools.italic_string(name), "red")

        if item["info"]["mediatype"] == "episode":
            if self.title_appends_mixed and mixed_list:
                name = self._handle_episode_title_appending(name, item, self.title_appends_mixed)
            elif self.title_appends_general and not mixed_list:
                name = self._handle_episode_title_appending(name, item, self.title_appends_general)

        if item["info"]["mediatype"] == "list" and self.list_title_appends == 1 and item["info"].get("username"):
            name += f" - {g.color_string(item['info']['username'])}"

        if item["info"]["mediatype"] != "list" and prepend_date:
            if release_date := g.utc_to_local(item.get("air_date", item["info"].get("aired", None))):
                release_day = tools.parse_datetime(release_date, date_only=False).strftime(
                    g.KODI_TIME_NO_SECONDS_FORMAT
                    if prepend_date == "time"
                    else f"%a %d %b @ {g.KODI_TIME_NO_SECONDS_FORMAT}"
                )
                name = f"[{release_day}] {name}"
        if self.next_episodes and item["info"].get("mediatype") == "tvshow":
            show_id = item.get("trakt_id") or item["info"].get("trakt_id")
            code = self.next_episodes.get(int(show_id)) if str(show_id).isdigit() else None
            if code:
                name = f"{name}  [COLOR FF7FD4FF]{g.get_language_string(31050).format(code)}[/COLOR]"

        if self.list_rating and item["info"].get("mediatype") in ("movie", "tvshow"):
            name = self._append_rating(name, item["info"])

        if self.nas_library and item["info"].get("mediatype") in ("movie", "tvshow"):
            from resources.lib.modules import clear_arr

            if clear_arr.on_nas(item["info"], self.nas_library):
                name = f"{name}  [COLOR FF7FE0A0]{g.get_language_string(31230)}[/COLOR]"

        if self.scores_in_plot and item["info"].get("mediatype") in ("movie", "tvshow"):
            from resources.lib.modules import clear_more

            clear_more.add_scores_to_plot(item["info"])

        if self.show_end_time and item["info"].get("mediatype") in ("movie", "episode"):
            name = self._append_end_time(name, item)

        item.update({"name": name})
        item["info"]["title"] = name

        return item

    @staticmethod
    def _append_end_time(name, item):
        """'ends 22:41': when it would finish if you started it now
        (or carried on, for something part-watched)."""
        try:
            duration = int(float(item["info"].get("duration") or 0))
            resume = int(float(item.get("resume_time") or 0))
        except (TypeError, ValueError):
            return name
        remaining = duration - resume if 0 < resume < duration else duration
        if remaining <= 0:
            return name
        ends = datetime.datetime.now() + datetime.timedelta(seconds=remaining)
        return f"{name}  [COLOR FF8F9BB3]{g.get_language_string(30969).format(ends.strftime(g.KODI_TIME_NO_SECONDS_FORMAT))}[/COLOR]"

    def _append_rating(self, name, info):
        """'Dune  IMDb 8.5' in lists, so the score shows without opening the
        film. IMDb scores come from OMDb (needs an OMDb API key)."""
        imdb = info.get("rating.imdb") or {}
        try:
            score = float(imdb.get("rating") or 0)
        except (TypeError, ValueError):
            score = 0
        if score > 0:
            return f"{name}  [COLOR FFF5C518][B]IMDb[/B] {score:.1f}[/COLOR]"
        if self.list_rating == 2:
            # Same score the info screen shows (ClearStream's main rating,
            # from whichever source it has), then any single source.
            candidates = [info.get("rating")] + [
                (info.get(k) or {}).get("rating") for k in ("rating.tmdb", "rating.trakt", "rating.tvdb")
            ]
            for value in candidates:
                try:
                    alt = float(value or 0)
                except (TypeError, ValueError):
                    alt = 0
                if alt > 0:
                    return f"{name}  [COLOR FFB0B0B0]\u2605 {alt:.1f}[/COLOR]"
        return name

    @staticmethod
    def _handle_episode_title_appending(name, item, title_append_style):
        if title_append_style == "1":
            name = f"{str(item['info']['season']).zfill(2)}x{str(item['info']['episode']).zfill(2)} {name}"

        elif title_append_style == "2":
            name = f"{g.color_string(item['info']['tvshowtitle'])}: {name}"

        elif title_append_style == "3":
            name = f'{g.color_string(item["info"]["tvshowtitle"])}: {str(item["info"]["season"]).zfill(2)}x{str(item["info"]["episode"]).zfill(2)} {name}'

        return name
