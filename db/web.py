# -*- coding: utf-8 -*-
"""Storage of the web app (app/web): accounts, sign-ins, sessions, subscriptions, listening positions.

An account is a person: one or more identities (Telegram, Google). Two accounts proven to be one
person (signed in to one, then signed in with the other's provider) are merged in one transaction.
Never by an e-mail address: only the provider's own id of the person counts. An account holds one
Telegram identity at most (one chat to send to).

Sessions and states are kept as SHA-256: a copy of the database signs nobody in.
Lock: python app/web/test_web.py
"""
import hashlib
import sqlite3
import time

from config import db_path
from db.connection import connect_sqlite

TELEGRAM, GOOGLE = 'telegram', 'google'
SESSION_SECONDS = 30 * 86400
TOUCH_SECONDS = 3600  # a session's last use is written at most this often
LOGIN_SECONDS = 600
PROGRESS_KEEP = 500  # positions an account keeps


class IdentityConflict(Exception):
    """The two accounts have different Telegram identities: they are two people, or two chats."""


def digest(value) -> str:
    return hashlib.sha256(str(value).encode('utf-8')).hexdigest()


def connect(database=None):
    c = connect_sqlite(db_path if database is None else database)
    c.row_factory = sqlite3.Row
    c.isolation_level = None  # transactions are said: BEGIN IMMEDIATE below
    return c


class transaction:
    """One write transaction, from its first read."""

    def __init__(self, database=None):
        self._c = connect(database)

    def __enter__(self):
        self._c.execute('BEGIN IMMEDIATE')
        return self._c

    def __exit__(self, kind, _error, _trace):
        try:
            self._c.execute('COMMIT' if kind is None else 'ROLLBACK')
        finally:
            self._c.close()


def _rows(sql, params=(), database=None) -> list[dict]:
    c = connect(database)
    try:
        return [dict(row) for row in c.execute(sql, params)]
    finally:
        c.close()


def _one(sql, params=(), database=None) -> dict | None:
    rows = _rows(sql, params, database)
    return rows[0] if rows else None


def _write(sql, params=(), database=None) -> int:
    with transaction(database) as c:
        return c.execute(sql, params).rowcount


# --- accounts ---------------------------------------------------------------

def _owner(c, provider, subject):
    row = c.execute('SELECT account_id FROM web_identities WHERE provider=? AND subject=?',
                    (provider, str(subject))).fetchone()
    return None if row is None else int(row[0])


def _telegram_of(c, account_id):
    row = c.execute('SELECT subject FROM web_identities WHERE account_id=? AND provider=?',
                    (account_id, TELEGRAM)).fetchone()
    return None if row is None else row[0]


def _merge(c, keep, gone):
    """Everything of `gone` goes to `keep`; the newer listening position wins; its sessions stay signed in."""
    c.execute('UPDATE web_identities SET account_id=? WHERE account_id=?', (keep, gone))
    c.execute('UPDATE web_sessions SET account_id=? WHERE account_id=?', (keep, gone))
    c.execute('INSERT OR IGNORE INTO web_subs SELECT ?, show_key, created_at FROM web_subs WHERE account_id=?',
              (keep, gone))
    c.execute('DELETE FROM web_progress WHERE account_id=? AND EXISTS (SELECT 1 FROM web_progress g '
              'WHERE g.account_id=? AND g.show_key=web_progress.show_key AND g.episode=web_progress.episode '
              'AND g.updated_at > web_progress.updated_at)', (keep, gone))
    c.execute('INSERT OR IGNORE INTO web_progress SELECT ?, show_key, episode, title, show_title, image, audio, '
              'position, duration, done, updated_at FROM web_progress WHERE account_id=?', (keep, gone))
    for table in ('web_subs', 'web_progress', 'web_logins'):
        c.execute('DELETE FROM %s WHERE account_id=?' % table, (gone,))
    c.execute('DELETE FROM advice WHERE person=?', ('w%d' % gone,))  # made again for who they are together
    c.execute('DELETE FROM web_accounts WHERE id=?', (gone,))


def sign_in(provider, subject, name='', label='', lang=None, account_id=None, database=None) -> int:
    """The account of this identity, made when new. account_id: the account signed in now, to which the
    identity is added (the person has just proved both); the identity's own account merges into it."""
    now = time.time()
    with transaction(database) as c:
        if account_id is not None and c.execute('SELECT 1 FROM web_accounts WHERE id=?', (account_id,)).fetchone() is None:
            account_id = None  # deleted meanwhile
        owner = _owner(c, provider, subject)
        if account_id is None:
            target = owner
        elif owner is None or owner == account_id:
            if owner is None and provider == TELEGRAM and _telegram_of(c, account_id) is not None:
                raise IdentityConflict()
            target = account_id
        else:
            mine, other = _telegram_of(c, account_id), _telegram_of(c, owner)
            if mine is not None and other is not None:
                raise IdentityConflict()
            keep, gone = (owner, account_id) if other is not None else (account_id, owner)
            _merge(c, keep, gone)
            target = keep
        if target is None:
            target = int(c.execute('INSERT INTO web_accounts (name, lang, created_at) VALUES (?,?,?)',
                                   (str(name)[:200], lang, now)).lastrowid)
        c.execute('INSERT INTO web_identities (provider, subject, account_id, label, created_at) VALUES (?,?,?,?,?) '
                  "ON CONFLICT(provider, subject) DO UPDATE SET label=CASE WHEN excluded.label='' THEN label ELSE excluded.label END",
                  (provider, str(subject), target, str(label)[:200], now))
        return target


def account(account_id, database=None) -> dict | None:
    """{id, name, lang, identities: {provider: label}, telegram_id, chat_id}: chat_id is set while the bot
    can write to the person (a `users` row, not deleted)."""
    row = _one('SELECT id, name, lang FROM web_accounts WHERE id=?', (account_id,), database)
    if row is None:
        return None
    identities = _rows('SELECT provider, subject, label FROM web_identities WHERE account_id=? ORDER BY created_at',
                       (account_id,), database)
    row['identities'] = {item['provider']: item['label'] for item in identities}
    row['telegram_id'] = next((int(item['subject']) for item in identities if item['provider'] == TELEGRAM), None)
    row['chat_id'] = row['telegram_id'] if row['telegram_id'] is not None and _one(
        'SELECT 1 FROM users WHERE telegramId=? AND deleted_at IS NULL', (row['telegram_id'],), database) else None
    return row


def set_lang(account_id, lang, database=None):
    _write('UPDATE web_accounts SET lang=? WHERE id=?', (lang, account_id), database)


def delete_account(account_id, database=None):
    """The web account and all it holds. The chat with the bot, its plan and subscriptions stay."""
    with transaction(database) as c:
        for table in ('web_identities', 'web_sessions', 'web_logins', 'web_subs', 'web_progress'):
            c.execute('DELETE FROM %s WHERE account_id=?' % table, (account_id,))
        c.execute('DELETE FROM advice WHERE person=?', ('w%d' % account_id,))  # db/recommendations.py
        c.execute('DELETE FROM web_accounts WHERE id=?', (account_id,))


# --- sessions and sign-ins on their way ----------------------------------------

def open_session(token, account_id, database=None, now=None):
    now = time.time() if now is None else now
    with transaction(database) as c:
        c.execute('DELETE FROM web_sessions WHERE expires_at<?', (now,))
        c.execute('INSERT INTO web_sessions VALUES (?,?,?,?,?)',
                  (digest(token), account_id, now, now, now + SESSION_SECONDS))


def session_account(token, database=None, now=None) -> int | None:
    """The account of a live session; its month starts again with use."""
    if not token:
        return None
    now = time.time() if now is None else now
    row = _one('SELECT account_id, used_at FROM web_sessions WHERE token_hash=? AND expires_at>?',
               (digest(token), now), database)
    if row is None:
        return None
    if now - row['used_at'] > TOUCH_SECONDS:
        _write('UPDATE web_sessions SET used_at=?, expires_at=? WHERE token_hash=?',
               (now, now + SESSION_SECONDS, digest(token)), database)
    return int(row['account_id'])


def close_session(token, database=None):
    _write('DELETE FROM web_sessions WHERE token_hash=?', (digest(token),), database)


def close_all_sessions(account_id, database=None):
    _write('DELETE FROM web_sessions WHERE account_id=?', (account_id,), database)


def start_login(state, browser, provider, verifier, nonce, return_to, account_id=None, database=None, now=None):
    now = time.time() if now is None else now
    with transaction(database) as c:
        c.execute('DELETE FROM web_logins WHERE created_at<?', (now - LOGIN_SECONDS,))
        c.execute('INSERT INTO web_logins VALUES (?,?,?,?,?,?,?,?)',
                  (digest(state), provider, verifier, nonce, digest(browser), account_id, return_to, now))


def take_login(state, browser, provider, database=None, now=None) -> dict | None:
    """The sign-in this state started, once: gone when read, whoever asks. None: unknown, used, late,
    another provider's, or started in another browser."""
    now = time.time() if now is None else now
    with transaction(database) as c:
        row = c.execute('SELECT * FROM web_logins WHERE state_hash=?', (digest(state),)).fetchone()
        c.execute('DELETE FROM web_logins WHERE state_hash=?', (digest(state),))
    if (row is None or row['provider'] != provider or row['browser_hash'] != digest(browser)
            or now - row['created_at'] > LOGIN_SECONDS):
        return None
    return dict(row)


def use_init_data(value, keep_seconds, grace_seconds, database=None, now=None) -> bool:
    """Is this Mini App initData new? Used before is allowed for grace_seconds (an answer lost on the way)."""
    now = time.time() if now is None else now
    with transaction(database) as c:
        c.execute('DELETE FROM web_init_data WHERE at<?', (now - keep_seconds,))
        row = c.execute('SELECT at FROM web_init_data WHERE hash=?', (digest(value),)).fetchone()
        if row is not None:
            return now - row['at'] <= grace_seconds
        c.execute('INSERT INTO web_init_data VALUES (?,?)', (digest(value), now))
        return True


# --- subscriptions made on the web -------------------------------------------------

def subs(account_id, database=None) -> list[str]:
    return [row['show_key'] for row in _rows(
        'SELECT show_key FROM web_subs WHERE account_id=? ORDER BY created_at DESC', (account_id,), database)]


def add_sub(account_id, show_key, limit, database=None) -> bool:
    """Followed (True also when it was). False: the account follows `limit` shows already."""
    with transaction(database) as c:
        if c.execute('SELECT 1 FROM web_subs WHERE account_id=? AND show_key=?', (account_id, show_key)).fetchone():
            return True
        if c.execute('SELECT COUNT(*) FROM web_subs WHERE account_id=?', (account_id,)).fetchone()[0] >= limit:
            return False
        c.execute('INSERT INTO web_subs VALUES (?,?,?)', (account_id, show_key, time.time()))
        return True


def remove_sub(account_id, show_key, database=None):
    _write('DELETE FROM web_subs WHERE account_id=? AND show_key=?', (account_id, show_key), database)


def chat_shows(chat_id, database=None) -> list[dict]:
    """The chat's subscriptions in the bot: [{show_key, name, channel_id, itunes_id, notify, rate}], newest first."""
    rows = _rows('SELECT ch.id channel_id, ch.itunes_id, ch.name, s.notify, s.rate FROM user_channel_cs s '
                 'JOIN channels ch ON ch.id = s.channel_id WHERE s.user_telegram_id=? ORDER BY s.id DESC',
                 (chat_id,), database)
    for row in rows:
        row['show_key'] = 'i%d' % row['itunes_id'] if row['itunes_id'] else 'c%d' % row['channel_id']
    return rows


def latest_episodes(show_keys, limit, database=None) -> list[dict]:
    """The newest episode the bot's updater saw of each of these shows (db/episodes.py), newest first."""
    keys = list(show_keys)[:900]  # SQLite's 999 variables
    if not keys:
        return []
    apple = [int(key[1:]) for key in keys if key[0] == 'i']
    channels = [int(key[1:]) for key in keys if key[0] == 'c']
    return _rows(
        "SELECT CASE WHEN ch.itunes_id THEN 'i' || ch.itunes_id ELSE 'c' || ch.id END show_key, e.episode_hash episode, "
        "e.title, ch.name show_title, ch.last_date published FROM channel_episode ce "
        "JOIN episodes e ON e.id = ce.episode_id JOIN channels ch ON ch.id = ce.channel_id "
        "WHERE ch.itunes_id IN (%s) OR ch.id IN (%s) ORDER BY ch.last_date DESC LIMIT ?"
        % (','.join('?' * len(apple)), ','.join('?' * len(channels))), (*apple, *channels, limit), database)


def keep_latest(show_key, episode, title, show_title, published, database=None):
    _write('INSERT OR REPLACE INTO web_latest VALUES (?,?,?,?,?,?)',
           (show_key, episode, title, show_title, published, time.time()), database)


def touch_latest(show_key, database=None):
    """Asked now, whatever came of it: an unknown one is kept empty until the next time."""
    with transaction(database) as c:
        if not c.execute('UPDATE web_latest SET checked_at=? WHERE show_key=?', (time.time(), show_key)).rowcount:
            c.execute("INSERT INTO web_latest VALUES (?,'','','','',?)", (show_key, time.time()))


def web_latest(show_keys, stale_seconds, database=None) -> tuple[list[dict], list[str]]:
    """(the newest episodes kept for these shows, the keys to read again)."""
    keys = list(show_keys)[:900]
    if not keys:
        return [], []
    kept = {row['show_key']: row for row in _rows(
        'SELECT * FROM web_latest WHERE show_key IN (%s)' % ','.join('?' * len(keys)), keys, database)}
    now = time.time()
    return ([row for row in kept.values() if row['episode']],
            [key for key in keys if key not in kept or now - kept[key]['checked_at'] > stale_seconds])


# --- listening positions -------------------------------------------------------------

def save_progress(account_id, show_key, episode, snapshot, position, duration, done, ago=0, guest=False, database=None):
    """snapshot: {title, show_title, image, audio}, or None to move a position already kept (False: there is none).
    A position heard `ago` seconds before it came (no network then) gives way to a later one. guest: heard before the
    person signed in, without knowing of the account's own: the further of the two stays."""
    now = time.time()
    heard = now - ago
    with transaction(database) as c:
        row = c.execute('SELECT position, done, updated_at FROM web_progress WHERE account_id=? AND show_key=? AND episode=?',
                        (account_id, show_key, episode)).fetchone()
        if row is not None:
            if (int(done), position) > (row[1], row[0]) if guest else heard >= row[2]:
                c.execute('UPDATE web_progress SET position=?, duration=?, done=?, updated_at=? '
                          'WHERE account_id=? AND show_key=? AND episode=?',
                          (position, duration, int(done), max(heard, row[2]), account_id, show_key, episode))
            return True
        if snapshot is None:
            return False
        c.execute('INSERT INTO web_progress VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                  (account_id, show_key, episode, snapshot['title'], snapshot['show_title'], snapshot['image'],
                   snapshot['audio'], position, duration, int(done), heard))
        c.execute('DELETE FROM web_progress WHERE account_id=? AND rowid NOT IN (SELECT rowid FROM web_progress '
                  'WHERE account_id=? ORDER BY updated_at DESC LIMIT ?)', (account_id, account_id, PROGRESS_KEEP))
        return True


def recent_progress(account_id, limit=20, unfinished=True, database=None) -> list[dict]:
    return _rows('SELECT * FROM web_progress WHERE account_id=? %s ORDER BY updated_at DESC LIMIT ?'
                 % ('AND done=0' if unfinished else ''), (account_id, limit), database)


def show_progress(account_id, show_key, database=None) -> dict:
    """{episode: {position, duration, done}} of one show."""
    return {row['episode']: row for row in _rows(
        'SELECT episode, position, duration, done FROM web_progress WHERE account_id=? AND show_key=?',
        (account_id, show_key), database)}


# --- names and covers -------------------------------------------------------------------

def remember_shows(rows, database=None):
    """rows: [{show_key, title, author, image}]"""
    if not rows:
        return
    with transaction(database) as c:
        c.executemany('INSERT OR REPLACE INTO web_shows VALUES (:show_key,:title,:author,:image,:at)',
                      [{**row, 'at': time.time()} for row in rows])


def known_shows(keys, database=None) -> dict:
    keys = list(keys)[:900]
    if not keys:
        return {}
    return {row['show_key']: row for row in _rows(
        'SELECT * FROM web_shows WHERE show_key IN (%s)' % ','.join('?' * len(keys)), keys, database)}
