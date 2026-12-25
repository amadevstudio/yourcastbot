# -*- coding: utf-8 -*-
"""The episodes the bot has to do with: one row each, and whatever needs an episode points at it.

Who puts one here: the updater (a show's new episode), the sender (a delivered one), the web app (an opened one).
Never a whole feed: a page of TED Talks Daily would add 2,888 rows for the one episode somebody plays.

    show = channels.id         the show it belongs to; None when the show is not ours (found by search, sent once)
    key  = source + hash       who it is: 'id:17' (our channel) or 'itunes:1200361736', and the bot's hash of an episode

An episode stays KEEP_DAYS after its last use, longer while something still points at it (prune). It is not an
archive: the feed is. Descriptions are not here, they would be ten times the rest (db/ai.py keeps the delivered ones').
Private things (voice messages, Studio files) never come here: a row may be shown to anybody.

Lock: python db/test_episodes.py
"""
import json
import sqlite3
import threading
import time

from config import db_path
from db.connection import connect_sqlite

KEEP_DAYS = 90
_ready = set()
_lock = threading.Lock()
# as db/migrations/00027 makes them in production; here for a database no migration has seen (tests, tools)
SCHEMA = '''
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY, source TEXT NOT NULL, episode_hash TEXT NOT NULL,
    title TEXT NOT NULL, show_name TEXT NOT NULL, callback_json TEXT NOT NULL, seen_at REAL NOT NULL,
    channel_id INTEGER REFERENCES channels(id) ON DELETE CASCADE,
    published TEXT, seconds INTEGER, audio TEXT, image TEXT, UNIQUE(source, episode_hash)
);
CREATE INDEX IF NOT EXISTS episodes_channel ON episodes(channel_id);
CREATE TABLE IF NOT EXISTS channel_episode (
    channel_id INTEGER PRIMARY KEY REFERENCES channels(id) ON DELETE CASCADE,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE, episode_cursor TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS channel_episode_episode ON channel_episode(episode_id);
CREATE TABLE IF NOT EXISTS tg_files (
    id INTEGER PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('audio', 'img')), link TEXT NOT NULL,
    file_id TEXT NOT NULL, episode_id INTEGER REFERENCES episodes(id) ON DELETE CASCADE,
    channel_id INTEGER REFERENCES channels(id) ON DELETE CASCADE, expires_at REAL NOT NULL,
    UNIQUE(kind, link), CHECK(episode_id IS NULL OR channel_id IS NULL)
);
CREATE INDEX IF NOT EXISTS tg_files_episode ON tg_files(episode_id);
CREATE INDEX IF NOT EXISTS tg_files_channel ON tg_files(channel_id);
'''
# what still needs an episode keeps it past its age: the newest of its show, one waiting in a digest
HELD = ('NOT EXISTS(SELECT 1 FROM channel_episode x WHERE x.episode_id = episodes.id)',
        'NOT EXISTS(SELECT 1 FROM digest_episodes x WHERE x.episode_id = episodes.id)')


def connect(database=None):
    database = db_path if database is None else database
    c = connect_sqlite(database)
    c.row_factory = sqlite3.Row
    with _lock:
        if database not in _ready or database == ':memory:':
            c.executescript(SCHEMA)
            _ready.add(database)
    return c


def source_of(callback) -> str:
    """Whose episode a Listen button names: our channel's, or a show's of Apple's catalog."""
    return 'id:%s' % callback['id'] if callback.get('id') is not None else 'itunes:%s' % callback['iid']


def remember(title, show_name, callback, database=None, channel_id=None, published=None, seconds=None, audio=None,
             image=None, latest_cursor=None) -> int:
    """The episode's id; made now, or its row brought up to date and its days counted anew.

    `callback`: the Listen button's data (a show and a hash, never an address).
    `latest_cursor`: it is the newest of its show; the cursor says of which state of the feed.
    What is not known this time (None) stays as it was.
    """
    c = connect(database)
    try:
        with c:
            source, episode_hash = source_of(callback), callback['dh_n'].split('_')[0]
            c.execute(
                'INSERT INTO episodes (source, episode_hash, title, show_name, callback_json, seen_at, channel_id, '
                'published, seconds, audio, image) VALUES (?,?,?,?,?,?,(SELECT id FROM channels WHERE id=?),?,?,?,?) '
                'ON CONFLICT(source, episode_hash) DO UPDATE SET title=excluded.title, show_name=excluded.show_name, '
                'callback_json=excluded.callback_json, seen_at=excluded.seen_at, '
                'channel_id=COALESCE(excluded.channel_id, channel_id), published=COALESCE(excluded.published, published), '
                'seconds=COALESCE(excluded.seconds, seconds), audio=COALESCE(excluded.audio, audio), '
                'image=COALESCE(excluded.image, image)',
                (source, episode_hash, str(title)[:1000], str(show_name)[:500], json.dumps(callback, separators=(',', ':')),
                 time.time(), channel_id, published, int(seconds) if seconds else None, audio or None, image or None))
            episode_id = c.execute('SELECT id FROM episodes WHERE source=? AND episode_hash=?',
                                   (source, episode_hash)).fetchone()['id']
            if channel_id is not None and latest_cursor is not None:
                c.execute('INSERT INTO channel_episode VALUES (?,?,?) ON CONFLICT(channel_id) DO UPDATE SET '
                          'episode_id=excluded.episode_id, episode_cursor=excluded.episode_cursor',
                          (channel_id, episode_id, latest_cursor))
            return episode_id
    finally:
        c.close()


def prune(database=None, now=None) -> int:
    """Forget the episodes nobody used for KEEP_DAYS and nothing points at; their files go too (cascade)."""
    cutoff = (time.time() if now is None else now) - KEEP_DAYS * 86400
    c = connect(database)
    try:
        with c:
            return c.execute('DELETE FROM episodes WHERE seen_at < ? AND %s' % ' AND '.join(HELD), (cutoff,)).rowcount
    finally:
        c.close()
