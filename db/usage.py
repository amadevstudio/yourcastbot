"""Usage ledger: what each chat takes from the bot, one row per event.

Written where the work is done, read by the admin economics page and by
the free weekly limit:

- 'rec': an episode a user asked for was delivered (ref: the episode)
- 'circle': an episode delivered automatically (a tariff, or a channel)
- mb: what we downloaded for that delivery (0 when Telegram fetched the URL)
- 'ai': an AI summary, cost_usd what the APIs charged for it
- 'transcript': an episode's transcript sent as a file, cost_usd what making it
  cost (0: it was made before, or the feed publishes it)
- 'studio': a podcast made from a link or a file (app/service/studio), cost_usd its script and voices

Revenue is not here: payment_history has it. Rows older than KEEP_DAYS go, but not the
deliveries of the episodes a pack paid for (db/click_packs.py reads them to know what is left of it).
"""
import hashlib
import sqlite3
import threading
import time

from config import db_path
from db.connection import connect_sqlite

KEEP_DAYS = 400
WEEK_SECONDS = 7 * 86400

_ready = set()
_lock = threading.Lock()
SCHEMA = '''
CREATE TABLE IF NOT EXISTS usage_events (
    id INTEGER PRIMARY KEY, at REAL NOT NULL, user_id INTEGER NOT NULL, kind TEXT NOT NULL,
    ref TEXT, mb REAL NOT NULL DEFAULT 0, cost_usd REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS usage_events_user ON usage_events(user_id, kind, at);
CREATE INDEX IF NOT EXISTS usage_events_at ON usage_events(at);
'''


def connect(database=None):
    database = db_path if database is None else database
    c = connect_sqlite(database)
    c.row_factory = sqlite3.Row
    with _lock:
        if database not in _ready or database == ':memory:':
            c.executescript(SCHEMA)
            _ready.add(database)
    return c


def episode_ref(link) -> str:
    """A short stable id of an episode: its enclosure URL, hashed."""
    return hashlib.sha1(str(link).encode('utf-8')).hexdigest()[:16]


def chat_key(chat_id):
    """A chat as the ledger keys it: its Telegram id, or a public channel's @name as given."""
    text = str(chat_id).strip()
    try:
        return int(text)
    except ValueError:
        return text


def record_deliveries(chat_ids, kind, link, downloaded_mb=0.0, database=None, at=None):
    """One row per chat that got the episode. A download is shared by them."""
    chat_ids = sorted({chat_key(chat_id) for chat_id in chat_ids}, key=str)
    if not chat_ids:
        return
    share = float(downloaded_mb or 0) / len(chat_ids)
    at = time.time() if at is None else at
    ref = episode_ref(link)
    c = connect(database)
    try:
        with c:
            c.executemany('INSERT INTO usage_events (at,user_id,kind,ref,mb) VALUES (?,?,?,?,?)',
                          ((at, chat_id, kind, ref, share) for chat_id in chat_ids))
    finally:
        c.close()


def record_ai(chat_id, ref, cost_usd, database=None, at=None):
    c = connect(database)
    try:
        with c:
            c.execute('INSERT INTO usage_events (at,user_id,kind,ref,cost_usd) VALUES (?,?,?,?,?)',
                      (time.time() if at is None else at, chat_key(chat_id), 'ai', ref, float(cost_usd)))
    finally:
        c.close()


def record_ask(chat_id, ref, cost_usd, database=None, at=None):
    """A question about an episode (kind 'ask'): counted per day, its cost in the AI spend."""
    c = connect(database)
    try:
        with c:
            c.execute('INSERT INTO usage_events (at,user_id,kind,ref,cost_usd) VALUES (?,?,?,?,?)',
                      (time.time() if at is None else at, chat_key(chat_id), 'ask', ref, float(cost_usd)))
    finally:
        c.close()


def record_transcript(chat_id, ref, cost_usd, database=None, at=None):
    """A transcript sent as a file (kind 'transcript'), its cost in the AI spend."""
    c = connect(database)
    try:
        with c:
            c.execute('INSERT INTO usage_events (at,user_id,kind,ref,cost_usd) VALUES (?,?,?,?,?)',
                      (time.time() if at is None else at, chat_key(chat_id), 'transcript', ref, float(cost_usd)))
    finally:
        c.close()


def record_studio(chat_id, ref, cost_usd, database=None, at=None):
    """A podcast made from a link or a file (kind 'studio'), its cost in the AI spend."""
    c = connect(database)
    try:
        with c:
            c.execute('INSERT INTO usage_events (at,user_id,kind,ref,cost_usd) VALUES (?,?,?,?,?)',
                      (time.time() if at is None else at, chat_key(chat_id), 'studio', ref, float(cost_usd)))
    finally:
        c.close()


def count_since(chat_id, kind, since, database=None) -> int:
    c = connect(database)
    try:
        return int(c.execute('SELECT count(*) FROM usage_events WHERE user_id=? AND kind=? AND at>=?',
                             (chat_key(chat_id), kind, since)).fetchone()[0])
    finally:
        c.close()


def circle_deliveries_since(chat_id, since, database=None) -> int:
    """Automatic ('circle') deliveries sent to `chat_id` and its owned Telegram channels."""
    keys = [chat_key(chat_id)]
    c = connect(database)
    try:
        try:
            for row in c.execute('SELECT tg_id FROM tg_channels WHERE user_id = ?', (int(chat_id),)).fetchall():
                key = chat_key(row[0])
                if key not in keys:
                    keys.append(key)
        except sqlite3.OperationalError:
            pass
        placeholders = ','.join('?' for _ in keys)
        row = c.execute(
            "SELECT count(*) FROM usage_events WHERE kind='circle' AND at>=? AND user_id IN (%s)" % placeholders,
            (since, *keys),
        ).fetchone()
        return int(row[0] or 0) if row else 0
    finally:
        c.close()


def ai_spent_since(chat_id, since, database=None) -> float:
    """What this chat's AI cost since `since` (epoch): summaries, transcripts, questions, podcasts made."""
    c = connect(database)
    try:
        return float(c.execute("SELECT COALESCE(SUM(cost_usd), 0) FROM usage_events WHERE user_id=? "
                               "AND kind IN ('ai', 'transcript', 'ask', 'studio') AND at>=?",
                               (chat_key(chat_id), since)).fetchone()[0])
    finally:
        c.close()


def episodes_since(chat_id, kind, since, database=None) -> set:
    """Distinct episodes of `kind` delivered to the chat since `since` (epoch)."""
    c = connect(database)
    try:
        return {r[0] for r in c.execute(
            'SELECT DISTINCT ref FROM usage_events WHERE user_id=? AND kind=? AND at>=?',
            (chat_key(chat_id), kind, since))}
    finally:
        c.close()


def first_to_leave(chat_id, kind, since, database=None):
    """When the episode that leaves the window first was last delivered, or None.
    An episode counts until a window after its last delivery, not its first."""
    c = connect(database)
    try:
        row = c.execute('SELECT MIN(last) FROM (SELECT MAX(at) last FROM usage_events '
                        'WHERE user_id=? AND kind=? AND at>=? GROUP BY ref)',
                        (chat_key(chat_id), kind, since)).fetchone()
        return row[0] if row else None
    finally:
        c.close()


def per_user(since, until=None, database=None) -> dict:
    """{chat id: {'rec', 'circle', 'ai', 'mb', 'ai_usd'}} for events in [since, until)."""
    until = time.time() if until is None else until
    c = connect(database)
    try:
        rows = c.execute(
            'SELECT user_id, SUM(kind=\'rec\') rec, SUM(kind=\'circle\') circle, '
            'SUM(kind=\'ai\') ai, SUM(mb) mb, SUM(cost_usd) ai_usd '
            'FROM usage_events WHERE at>=? AND at<? GROUP BY user_id', (since, until))
        return {r['user_id']: {'rec': r['rec'] or 0, 'circle': r['circle'] or 0, 'ai': r['ai'] or 0,
                               'mb': r['mb'] or 0.0, 'ai_usd': r['ai_usd'] or 0.0} for r in rows}
    finally:
        c.close()


def prune(database=None, now=None):
    cutoff = (time.time() if now is None else now) - KEEP_DAYS * 86400
    c = connect(database)
    try:
        with c:
            packs = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='click_pack_uses'").fetchone()
            c.execute('DELETE FROM usage_events WHERE at<?' + (
                " AND NOT (kind='rec' AND EXISTS(SELECT 1 FROM click_pack_uses k "
                "WHERE k.user_id=usage_events.user_id AND k.ref=usage_events.ref))" if packs else ''), (cutoff,))
    finally:
        c.close()
