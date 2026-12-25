# -*- coding: utf-8 -*-
"""One table of episodes, one of Telegram's files, and what belongs to them goes with them (2026-12-25).

Before: `listening_episodes` served the digest alone, with no link to its show, and Telegram's file ids were rows of
`telegram_cache` keyed by an address, tied to nothing.

After:
    channels 1 -- n episodes 1 -- n tg_files      an episode's audio
    channels 1 -- n tg_files                      a show's cover
    channels 1 -- 1 channel_episode n -- 1 episodes   the newest episode of a show

A show leaves `channels` with its last follower; its episodes, their files and its cover now leave with it
(ON DELETE CASCADE; db/connection.py turns the keys on).
"""
import time

# rows are copied, not altered: SQLite cannot add a foreign key to a table that is there
EPISODES = '''
CREATE TABLE IF NOT EXISTS episodes (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    episode_hash TEXT NOT NULL,
    title TEXT NOT NULL,
    show_name TEXT NOT NULL,
    callback_json TEXT NOT NULL,
    seen_at REAL NOT NULL,
    channel_id INTEGER REFERENCES channels(id) ON DELETE CASCADE,
    published TEXT,
    seconds INTEGER,
    audio TEXT,
    image TEXT,
    UNIQUE(source, episode_hash)
)'''
CHANNEL_EPISODE = '''
CREATE TABLE channel_episode (
    channel_id INTEGER PRIMARY KEY REFERENCES channels(id) ON DELETE CASCADE,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    episode_cursor TEXT NOT NULL
)'''
DIGEST_EPISODES = '''
CREATE TABLE digest_episodes (
    user_telegram_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    revision TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY(user_telegram_id, channel_id)
)'''
TG_FILES = '''
CREATE TABLE IF NOT EXISTS tg_files (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('audio', 'img')),
    link TEXT NOT NULL,
    file_id TEXT NOT NULL,
    episode_id INTEGER REFERENCES episodes(id) ON DELETE CASCADE,
    channel_id INTEGER REFERENCES channels(id) ON DELETE CASCADE,
    expires_at REAL NOT NULL,
    UNIQUE(kind, link),
    CHECK(episode_id IS NULL OR channel_id IS NULL)
)'''
# a key's child side needs an index of its own, or deleting one show reads the whole table
INDEXES = ('CREATE INDEX IF NOT EXISTS episodes_channel ON episodes(channel_id)',
           'CREATE INDEX IF NOT EXISTS channel_episode_episode ON channel_episode(episode_id)',
           'CREATE INDEX IF NOT EXISTS digest_episodes_episode ON digest_episodes(episode_id)',
           'CREATE INDEX IF NOT EXISTS digest_episodes_channel ON digest_episodes(channel_id)',
           'CREATE INDEX IF NOT EXISTS tg_files_episode ON tg_files(episode_id)',
           'CREATE INDEX IF NOT EXISTS tg_files_channel ON tg_files(channel_id)')


def _exists(conn, table) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _rebuild(conn, table, sql, orphans):
    """The table made anew with its keys; rows that point at nothing (`orphans`) stay behind."""
    conn.execute('ALTER TABLE %s RENAME TO old_%s' % (table, table))
    conn.execute(sql)
    conn.execute('INSERT INTO %s SELECT * FROM old_%s o WHERE NOT (%s)' % (table, table, orphans))
    conn.execute('DROP TABLE old_%s' % table)


def upgrade(conn):
    conn.execute(EPISODES)
    if _exists(conn, 'listening_episodes'):
        # 'id:17' names our channel; an episode of a show that is gone keeps no show and leaves by its age
        conn.execute(
            "INSERT OR IGNORE INTO episodes (id, source, episode_hash, title, show_name, callback_json, seen_at, channel_id) "
            "SELECT e.id, e.source, e.episode_hash, e.title, e.show_name, e.callback_json, e.seen_at, ch.id "
            "FROM listening_episodes e LEFT JOIN channels ch "
            "ON e.source LIKE 'id:%' AND ch.id = CAST(substr(e.source, 4) AS INTEGER)")
        gone = ('NOT EXISTS (SELECT 1 FROM channels ch WHERE ch.id = o.channel_id) '
                'OR NOT EXISTS (SELECT 1 FROM episodes e WHERE e.id = o.episode_id)')
        _rebuild(conn, 'channel_episode', CHANNEL_EPISODE, gone)
        _rebuild(conn, 'digest_episodes', DIGEST_EPISODES, gone)
        conn.execute('DROP TABLE listening_episodes')
    conn.execute(TG_FILES)
    for index in INDEXES:
        conn.execute(index)
    if _exists(conn, 'telegram_cache'):
        # values are JSON strings: "AgACAg..."; the file ids move, everything else of the cache stays
        conn.execute(
            "INSERT OR IGNORE INTO tg_files (kind, link, file_id, expires_at) "
            "SELECT substr(key, 1, instr(key, ':') - 1), substr(key, instr(key, ':') + 1), trim(value, '\"'), expires_at "
            "FROM telegram_cache WHERE (key LIKE 'audio:%' OR key LIKE 'img:%') AND expires_at > ?", (time.time(),))
        conn.execute("DELETE FROM telegram_cache WHERE key LIKE 'audio:%' OR key LIKE 'img:%'")
