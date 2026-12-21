# -*- coding: utf-8 -*-
"""Episodes by what they are about: a guest, a topic, a title.

Search knew shows only, so "huberman dopamine" opened a list of podcasts, and the episode was somewhere in one of
them: of the newcomers of 18-21.12.2026 who typed something, half opened no podcast. Apple's directory
searches episodes too (catalog.search_episodes); the ones found stand under the shows and a tap sends the audio.

`look` asks beside the show search and never delays it more than GRACE_SECONDS; no answer is no episodes. An
answer is kept for an hour by its query, each episode's guid for three days (EPISODE_DAYS): the button holds
Apple's ids only, and the guid is what finds the episode in the feed (without it apple_episode asks again).
Lock: python app/service/podcast/test_episode_search.py
"""
import datetime
import threading

from app.repository.storage import telegram_cache
from app.service.podcast import catalog
from lib.tools.logger import logger

LIMIT = 10  # the page of episodes
UNDER_SHOWS = 3
GRACE_SECONDS = 2
EPISODE_DAYS = 3
ACTION = 'sep'  # a found episode's button (state independent, routes.py)


def _key(query) -> str:
    return 'itunes/episodes/%s' % query


def find(query, get=None) -> list[dict]:
    """[{'e': Apple's episode id, 's': its show's, 'title', 'show'}], best first."""
    cached = telegram_cache.get_cached(_key(query))
    if cached is not None:
        return cached
    found, seen = [], set()
    for item in catalog.search_episodes(query, limit=LIMIT * 2, get=get):
        name = (item['collectionId'], str(item['trackName']).strip().casefold())
        if name in seen:  # some feeds list an episode twice
            continue
        seen.add(name)
        found.append({'e': int(item['trackId']), 's': int(item['collectionId']),
                      'title': str(item['trackName']), 'show': str(item['collectionName'])})
        telegram_cache.add_cache('itunes/episode/%d' % int(item['trackId']), str(item['episodeGuid']).strip(),
                                 datetime.datetime.now() + datetime.timedelta(days=EPISODE_DAYS))
        if len(found) == LIMIT:
            break
    telegram_cache.add_cache(_key(query), found)
    return found


def guid(episode_id) -> str | None:
    return telegram_cache.get_cached('itunes/episode/%d' % int(episode_id))


class look:
    """The search in a thread of its own; `result()` waits for it a little."""

    def __init__(self, query, get=None):
        self._found: list[dict] = []
        self._thread = threading.Thread(target=self._run, args=(query, get), daemon=True)
        self._thread.start()

    def _run(self, query, get):
        try:
            self._found = find(query, get)
        except Exception as e:
            logger.warn("episode search:", type(e).__name__)  # never the query: it is what a person typed

    def result(self, grace=GRACE_SECONDS) -> list[dict]:
        self._thread.join(grace)
        return self._found


def button_data(episode) -> dict:
    return {'tp': ACTION, 's': episode['s'], 'e': episode['e']}
