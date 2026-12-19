# -*- coding: utf-8 -*-
"""Hourly tariff clock: renew, then take an hour. No Telegram imports.

Runs from balance_watcher. A user with a tariff and enough balance must
never sit at time_left = 0: every tariff check (get_uccs_by_channel,
is_user_have_bot_subscription, is_subscription_active) reads 0 as "no
tariff". Renewing only at 0 left a paying user free for an hour each
period: the updater sent them the nosub digest and moved their last_guid
past the episode they paid to get.

One tick is one transaction marked with its UTC hour (db/tariff_clock.py):
an hour is ticked once. A tick the database refuses (busy, I/O) is tried
again a minute later within the hour (`tick_hour`), and never ends the jobs
process: it used to exit on a lock and take the AI, studio, mail and backup
threads with it. A process down at the hour ticks it when it starts
(`due_at_start`); a server down for hours ticks once, not once per hour.

Lock: python app/jobs/test_tariff_tick.py
"""
import datetime
import time

from config import db_path, tariff_period
from db import tariff_clock
from db.sqliteAdapter import SQLighter
from lib.tools.logger import logger

TICK_TRIES = 30          # a minute apart: the hour's first half
TICK_RETRY_SECONDS = 60


def hour_key(now=None):
    now = datetime.datetime.utcnow() if now is None else now
    return now.strftime("%Y-%m-%dT%H")


def run_tariff_tick(database=None, period=tariff_period, hour=None):
    """Renew who is on the last hour, then count everyone down.

    Returns (prolonged_users, not_prolonged_users, tariffs) for the
    messages balance_watcher sends, or None when `hour` was ticked already.
    Both lists are read before the update, in its transaction.
    """
    database = db_path if database is None else database
    lists = tariff_clock.tick(database, period, hour=hour)
    if lists is None:
        return None
    #  если не отключить, то можно накручивать рефералов, надо хранить
    # db.delete_payment_records_without_user()
    db = SQLighter(database)
    try:
        tariffs = db.getTariffs()
    finally:
        db.close()
    return lists[0], lists[1], tariffs


def tick_hour(hour, tick=None, sleep=time.sleep, tries=TICK_TRIES, on_fail=None):
    """The hour's tick, retried; None when it was ticked already or never went.

    `on_fail(hour, error)` is called once when no try went (the creator's line).
    """
    tick = (lambda h: run_tariff_tick(hour=h)) if tick is None else tick
    for attempt in range(1, tries + 1):
        try:
            return tick(hour)
        except Exception as e:
            if attempt < tries:
                logger.warn("tariff tick %s, try %d of %d:" % (hour, attempt, tries), e)
                sleep(TICK_RETRY_SECONDS)
                continue
            logger.err("tariff tick %s failed %d times:" % (hour, tries), e)
            if on_fail is not None:
                try:
                    on_fail(hour, e)
                except Exception as notify_error:
                    logger.warn("tariff tick failure notice:", notify_error)
    return None


def due_at_start(mark, hour):
    """Tick at once on start: only when the last marked hour is not this one.

    No mark yet is the first start with marks: the hour may have been ticked
    by the code before them, so it waits for the next hour.
    """
    return mark is not None and mark != hour
