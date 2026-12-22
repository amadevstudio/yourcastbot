# -*- coding: utf-8 -*-
"""Subscribe under an episode somebody asked for, when its show is not among the chat's.

Half of the episodes requested in 30 days (685 of 1443, 2026-12-22) were of shows the chat does not follow, and
the only way to follow one was its page: an episode found by search or sent by a friend never showed it.
The button stands beside "Next episode", names the show by our id or Apple's (one that has neither gets none)
and is gone for a show already followed; an old button of one says so. The tap is
podcastModule.subscribe_from_episode, with the limits of the podcast page.
Lock: python app/service/podcast/test_episode_subscribe.py
"""
import json

from app.i18n.messages import get_message
from config import db_path
from db.connection import connect_sqlite
from lib.tools.logger import logger

ACTION = 'esub'


def channel(database=None, channel_id=None, itunes_id=None):
    """Our row of the show (id, itunes_id, rss_link, name), or None."""
    conn = connect_sqlite(database or db_path)
    try:
        where, value = ('id', channel_id) if channel_id is not None else ('itunes_id', itunes_id)
        row = conn.execute(
            "SELECT id, itunes_id, rss_link, name FROM channels WHERE %s = ? ORDER BY id LIMIT 1" % where,
            (int(value),)).fetchone()
        return None if row is None else dict(zip(('id', 'itunes_id', 'rss_link', 'name'), tuple(row)))
    finally:
        conn.close()


def follows(chat_id, channel_id, database=None) -> bool:
    conn = connect_sqlite(database or db_path)
    try:
        return conn.execute("SELECT 1 FROM user_channel_cs WHERE user_telegram_id = ? AND channel_id = ?",
                            (int(chat_id), int(channel_id))).fetchone() is not None
    finally:
        conn.close()


def button(chat_id, info, language, database=None) -> tuple[str, str] | None:
    """(text, callback data), None when there is nothing to offer. Never fails a delivery."""
    try:
        if str(info.get('id') or '').isdigit():
            row, data = channel(database, channel_id=info['id']), {'id': int(info['id'])}
            if row is None:
                return None
        elif info.get('service_name') == 'itunes' and str(info.get('service_id') or '').isdigit():
            row, data = channel(database, itunes_id=info['service_id']), {'i': int(info['service_id'])}
        else:
            return None
        if row is not None and follows(chat_id, row['id'], database):
            return None
        return '🔔 ' + get_message('subscribe', language), json.dumps({'tp': ACTION, **data})
    except Exception as e:
        logger.warn("subscribe button:", type(e).__name__)
        return None
