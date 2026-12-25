# -*- coding: utf-8 -*-
"""Once a night: which shows are heard together, then tomorrow's advice for the people who are here.

The count itself is half a second (app/service/recommend/neighbours.py). A server that was down at night counts when
it is back; one that never counted (the first start) counts at once. Never fails the jobs role.
Lock: python app/service/recommend/test_feed.py
"""
import time

from app.service import recommend
from app.service.payment.plan_end import WELCOME_CHANNEL_ID
from app.service.recommend import catalogue, feed, neighbours
from config import db_path
from db import recommendations as storage
from db import runtime_kv
from lib.tools.logger import logger

EVERY = 24 * 3600
HOUR = 3  # UTC: the quiet hours, away from the backup (23:15 UTC in winter)
MINUTES = range(10, 50)  # away from the tariff tick at the hour
ONCE = 2 * 3600  # longer than the window
CHECK_SECONDS = 300
ACTIVE_DAYS = 30
MARK = 'recommendations_night'


def due(last, now) -> bool:
    if last is None or now - last > 2 * EVERY:
        return True
    moment = time.gmtime(now)
    # once a window, whatever was counted by day: a deploy in the evening does not cost the night
    return now - last > ONCE and moment.tm_hour == HOUR and moment.tm_min in MINUTES


def night(database=None, now=None) -> dict:
    database = db_path if database is None else database
    started = time.monotonic()
    may = {row['id'] for row in storage.shows(database, without=(WELCOME_CHANNEL_ID,))}
    pairs = storage.replace_neighbours(
        ((show, near.show, near.score, near.common)
         for show, theirs in neighbours.count(storage.follows(database, without=(WELCOME_CHANNEL_ID,)), may)
         for near in theirs), database)
    catalogue.forget()
    forgotten, prepared = feed.prune(database, now), 0
    speaks = storage.languages(database)
    for chat_id in storage.active_chats(ACTIVE_DAYS, database):
        if recommend.opened(chat_id):
            try:
                feed.prepare(storage.chat(chat_id), speaks.get(chat_id, 'en'), now, database)
                prepared += 1
            except Exception as e:  # one person's list is not everybody's
                logger.warn('recommendations, a person:', type(e).__name__, e)
    return {'pairs': pairs, 'people': prepared, 'forgotten': forgotten, 'seconds': round(time.monotonic() - started, 1)}


def recommendations_watcher():
    while True:
        try:
            last = runtime_kv.get_kv(MARK)
            if recommend.running() and due(float(last) if last is not None else None, time.time()):
                runtime_kv.set_kv(MARK, str(time.time()))  # before: a night that fails is tried the next one, not every 5 minutes
                logger.log('Recommendations:', night())
        except Exception as e:
            logger.err('recommendations:', e)
        time.sleep(CHECK_SECONDS)
