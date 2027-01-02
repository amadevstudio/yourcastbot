# -*- coding: utf-8 -*-
"""Telegram says when a person blocks the bot and when they let it back (UpdateBotStopped; the Bot API calls it
my_chat_member). Before 2027-01-02 nobody listened: a block was seen only at the next message Telegram refused, which
for a chat with no plan and no digest was never, so the counts called people live who had long left.

The mark is the same as a refused message leaves (lib/telegram/general/errors.py bot_blocked_reaction):
`users.deleted_at`; the subscriptions stay, nothing is sent. Both ways stay: an update can be lost (the bot was
stopped), a deleted account sends none. No row is made for somebody the bot does not know.

Events: bot_blocked {days} (whole days since joining, when known), bot_unblocked.
Lock: python app/service/test_chat_status.py
"""
import datetime

from app.service import analytics_events
from db import user_status
from db.connection import connect_sqlite
from lib.tools.logger import logger


def _days_since(created_at):
    """users.created_at is UTC; rows from before it was kept have none."""
    try:
        joined = datetime.datetime.strptime(str(created_at)[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None
    return max(0, (datetime.datetime.utcnow() - joined).days)


def changed(telegram_id, stopped, database=None, track=analytics_events.track) -> bool:
    """The person blocked the bot (`stopped`) or let it back. True when the mark changed."""
    if database is None:
        from config import db_path as database
    connection = connect_sqlite(database)
    try:
        with connection:
            row = connection.execute("SELECT created_at FROM users WHERE telegramId = ?", (int(telegram_id),)).fetchone()
            if row is None:
                return False
            mark = user_status.mark_user_deleted if stopped else user_status.restore_user
            marked = mark(connection, int(telegram_id))
    finally:
        connection.close()
    logger.log("The bot was", "blocked by" if stopped else "let back by", telegram_id)
    days = _days_since(row[0]) if stopped else None
    track(telegram_id, 'bot_blocked' if stopped else 'bot_unblocked', {} if days is None else {'days': days},
          database=database)
    return marked
