# -*- coding: utf-8 -*-
"""The newest episodes of the shows a person follows.

The bot's updater knows them for shows a chat follows (db/listening.py). A show followed on the web alone is polled by
nobody: its newest episode is kept whenever the web reads the show (shows.load), and read again when its follower opens
the library and it is older than STALE_SECONDS. So a show nobody looks at costs nothing.
One refresh at a time, PER_VISIT shows of it at most: a feed is a download and a parse on a server of one core.
Lock: python app/web/test_web.py
"""
import threading

from app.web import shows
from db import web as storage
from lib.tools.logger import logger

STALE_SECONDS = 3 * 3600
PER_VISIT = 10
LIMIT = 30
_refreshing = threading.Lock()


def of(followed) -> tuple[list[dict], bool]:
    """(the newest episode of each of these shows, newest first; is a refresh on its way). `followed`: library rows."""
    keys = [row['show_key'] for row in followed]
    known = {row['show_key']: row for row in storage.latest_episodes(keys, len(keys))}
    alone = [key for key in keys if key not in known and key[0] == 'i']
    kept, stale = storage.web_latest(alone, STALE_SECONDS)
    rows = list(known.values()) + kept
    rows.sort(key=lambda row: str(row['published'] or '')[:19], reverse=True)
    if stale:
        threading.Thread(target=refresh, args=(stale[:PER_VISIT],), daemon=True).start()
    return rows[:LIMIT], bool(stale)


def refresh(keys) -> int:
    """Read these shows; shows.load keeps what it found. How many were read; 0 while another refresh runs."""
    if not _refreshing.acquire(blocking=False):
        return 0
    done = 0
    try:
        for key in keys:
            try:
                shows.load(key)
                done += 1
            except (shows.NotFound, shows.Unavailable):
                storage.touch_latest(key)  # not again at every visit
            except Exception as e:
                logger.warn('web latest:', key, type(e).__name__)
    finally:
        _refreshing.release()
    return done
