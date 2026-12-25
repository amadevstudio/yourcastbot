"""Episodes waiting in the weekly digest, one per show and chat.

No audio cache: "Listen" in a digest is the ordinary rec button and its
delivery policy. The episodes are rows of db/episodes.py; a digest row keeps
its episode there, and leaves with it, with its show, or in 90 days.
"""
import threading
import time
import uuid

from config import db_path
from db import episodes

_ready = set()
_lock = threading.Lock()
SCHEMA = '''
CREATE TABLE IF NOT EXISTS digest_episodes (
    user_telegram_id INTEGER NOT NULL,
    channel_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    episode_id INTEGER NOT NULL REFERENCES episodes(id) ON DELETE CASCADE,
    revision TEXT NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY(user_telegram_id,channel_id)
);
CREATE INDEX IF NOT EXISTS digest_episodes_episode ON digest_episodes(episode_id);
CREATE INDEX IF NOT EXISTS digest_episodes_channel ON digest_episodes(channel_id);
'''


def connect(database=None):
    database = db_path if database is None else database
    c = episodes.connect(database)
    with _lock:
        if database not in _ready or database == ':memory:':
            c.executescript(SCHEMA)
            _ready.add(database)
    return c


def flag_digest(chat_ids, channel_id, cursor, database=None):
    """One latest episode per show. The cursor must match, including on a 304."""
    c = connect(database)
    try:
        with c:
            row = c.execute('SELECT episode_id FROM channel_episode WHERE channel_id=? '
                            'AND episode_cursor=?', (channel_id, cursor)).fetchone()
            if row is None:
                return
            c.executemany('INSERT INTO digest_episodes VALUES (?,?,?,?,?) '
                'ON CONFLICT(user_telegram_id,channel_id) DO UPDATE SET '
                'episode_id=excluded.episode_id,revision=excluded.revision,created_at=excluded.created_at',
                ((chat_id, channel_id, row['episode_id'], uuid.uuid4().hex, time.time()) for chat_id in chat_ids))
    finally:
        c.close()


def digest(chat_id, database=None):
    c = connect(database)
    try:
        # Re-read subscriptions/notify at send time: an opt-out must take effect.
        return [dict(r) for r in c.execute('SELECT e.*,d.channel_id,d.revision '
            'FROM digest_episodes d JOIN episodes e ON e.id=d.episode_id '
            'JOIN user_channel_cs s ON s.channel_id=d.channel_id AND s.user_telegram_id=d.user_telegram_id '
            'WHERE d.user_telegram_id=? AND s.notify=1 ORDER BY d.created_at DESC,d.channel_id LIMIT 5',
            (chat_id,))]
    finally:
        c.close()


def has_digest(chat_id, database=None):
    """Distinguish migrated generic flags from episodes no longer opted into."""
    c = connect(database)
    try:
        return c.execute('SELECT 1 FROM digest_episodes WHERE user_telegram_id=? LIMIT 1',
                         (chat_id,)).fetchone() is not None
    finally:
        c.close()


def ack_digest(chat_id, entries, database=None):
    """A newly queued episode survives ACK of an older snapshot sent concurrently."""
    if not entries:
        return
    c = connect(database)
    try:
        with c:
            c.executemany('DELETE FROM digest_episodes WHERE user_telegram_id=? AND channel_id=? '
                          'AND revision=?', ((chat_id, e['channel_id'], e['revision']) for e in entries))
    finally:
        c.close()


def prune(database=None, now=None):
    """Old digest rows first: an episode they held may leave right after."""
    cutoff = (time.time() if now is None else now) - episodes.KEEP_DAYS * 86400
    c = connect(database)
    try:
        with c:
            c.execute('DELETE FROM digest_episodes WHERE created_at<?', (cutoff,))
    finally:
        c.close()
    episodes.prune(database, now)
