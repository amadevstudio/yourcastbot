# -*- coding: utf-8 -*-
"""Episodes in search: Apple's best ones once each, kept by the query, their guids for the button; a slow or
broken Apple never delays or breaks the shows.

Run: python app/service/podcast/test_episode_search.py
"""
import json
import os
import sys
import tempfile
import threading
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.repository.storage import telegram_cache  # noqa: E402
from app.service.podcast import episode_search  # noqa: E402


def _assert(condition, label):
    if not condition:
        raise AssertionError(label)
    print("ok ", label)


class Answer:
    def __init__(self, results):
        self.content = json.dumps({'results': results}).encode()

    def raise_for_status(self):
        pass


def item(n, title=None, **extra):
    return {'trackId': 10 ** 12 + n, 'trackName': title or 'Episode %d' % n, 'episodeGuid': 'guid-%d ' % n,
            'collectionId': 42, 'collectionName': 'Show', **extra}


def main():
    with tempfile.TemporaryDirectory() as folder:
        telegram_cache.db_path = os.path.join(folder, 'cache.db')
        asked = []

        def get(url, params=None, timeout=None, headers=None):
            asked.append(params)
            return Answer([item(1), item(2, 'episode 1'), item(3, episodeGuid=None)] + [item(n) for n in range(4, 30)])
        found = episode_search.find('dopamine', get)
        _assert(asked[0]['entity'] == 'podcastEpisode' and len(found) == episode_search.LIMIT
                and found[0] == {'e': 10 ** 12 + 1, 's': 42, 'title': 'Episode 1', 'show': 'Show'},
                "the page's episodes, best first")
        _assert([f['e'] - 10 ** 12 for f in found[:2]] == [1, 4], "one listed twice or without a guid is left out")
        _assert(episode_search.guid(10 ** 12 + 1) == 'guid-1' and episode_search.guid(5) is None,
                "the button's guid is kept, an unknown one is None (Apple is asked then)")
        _assert(episode_search.find('dopamine', get) == found and len(asked) == 1, "the same query asks once")
        _assert(len(json.dumps(episode_search.button_data(found[0]))) <= 64, "a button within Telegram's 64 bytes")

        gate = threading.Event()

        def slow(*args, **kwargs):
            gate.wait(5)
            return Answer([item(1)])
        started = time.monotonic()
        _assert(episode_search.look('slow', slow).result(0.05) == [] and time.monotonic() - started < 1,
                "a slow Apple: no episodes, the shows do not wait")
        gate.set()

        def broken(*args, **kwargs):
            raise IOError('503')
        _assert(episode_search.look('broken', broken).result(2) == [], "a broken Apple: no episodes, no exception")
        time.sleep(0.2)


if __name__ == "__main__":
    main()
