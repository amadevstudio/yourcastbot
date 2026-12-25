# -*- coding: utf-8 -*-
"""Files Telegram already has: send its id again instead of the file.

An audio belongs to an episode, a cover to a show, and leaves with it (ON DELETE CASCADE, db/migrations/00027).
A file of neither (an episode found by search of a show that is not ours) leaves by its age alone.

Found by the address it was made from, not by its owner: a show that changes its cover's address, or an episode
whose audio moves, is a new file. Behind one address the file may change too, so nothing here is for good (DAYS).

The ids are this bot's: another bot, or this one with another token, cannot send them.
Lock: python db/test_episodes.py
"""
import time

from db import episodes

DAYS = {'audio': 90, 'img': 14}


def get(kind, link, database=None, now=None) -> str | None:
    c = episodes.connect(database)
    try:
        row = c.execute('SELECT file_id FROM tg_files WHERE kind=? AND link=? AND expires_at>?',
                        (kind, link, time.time() if now is None else now)).fetchone()
        return row['file_id'] if row else None
    finally:
        c.close()


def keep(kind, link, file_id, episode_id=None, channel_id=None, database=None, now=None):
    """A newer file of the same address takes the old one's place; an owner known before stays known."""
    now = time.time() if now is None else now
    c = episodes.connect(database)
    try:
        with c:
            c.execute(
                'INSERT INTO tg_files (kind, link, file_id, episode_id, channel_id, expires_at) VALUES (?,?,?,?,?,?) '
                'ON CONFLICT(kind, link) DO UPDATE SET file_id=excluded.file_id, expires_at=excluded.expires_at, '
                'episode_id=COALESCE(excluded.episode_id, episode_id), channel_id=COALESCE(excluded.channel_id, channel_id)',
                (kind, link, file_id, episode_id, channel_id, now + DAYS[kind] * 86400))
            c.execute('DELETE FROM tg_files WHERE expires_at<?', (now,))
    finally:
        c.close()


def cover_of(channel_id, link, database=None):
    """This cover is that show's: said by the page that knows both. The cover it had before goes."""
    c = episodes.connect(database)
    try:
        # a page is opened far more often than a cover changes: no write lock when there is nothing to write
        if not c.execute("SELECT 1 FROM tg_files WHERE kind='img' AND ((link=? AND channel_id IS NULL) "
                         "OR (channel_id=? AND link<>?))", (link, channel_id, link)).fetchone():
            return
        with c:
            c.execute("UPDATE tg_files SET channel_id=(SELECT id FROM channels WHERE id=?) WHERE kind='img' AND link=? "
                      "AND channel_id IS NULL", (channel_id, link))
            c.execute("DELETE FROM tg_files WHERE kind='img' AND channel_id=? AND link<>?", (channel_id, link))
    finally:
        c.close()
