# -*- coding: utf-8 -*-
"""What recommendations read and keep (app/service/recommend says what they are).

    show_neighbours   which shows are heard together: written whole once a night
    advice            what was advised to whom, why, and what became of it:
                          seen_at    first shown to the person; until then the advice is new and waits
                          hidden_at  "not interested": the show never comes back
                          algorithm  which one chose it, so that two can be compared on people
A person is a chat of the bot ('c<telegram id>') or, without one, an account of the web app ('w<account id>').
An advice names a show; the episode on its card is that show's newest at the moment (channel_episode), so an advice
is never stale and never points at an episode that is gone.
Lock: python app/service/recommend/test_feed.py
"""
import sqlite3
import time
from contextlib import contextmanager

from config import db_path
from db.connection import connect_sqlite

FRESH_DAYS = 60  # a show without an episode for longer is not advised


@contextmanager
def _connected(database):
    c = connect_sqlite(db_path if database is None else database)
    c.row_factory = sqlite3.Row
    try:
        with c:
            yield c
    finally:
        c.close()


def chat(telegram_id) -> str:
    return 'c%d' % int(telegram_id)


def account(account_id) -> str:
    return 'w%d' % int(account_id)


# --- what the algorithm reads ----------------------------------------------------------------------------------------

def shows(database=None, without=()) -> list[dict]:
    """The shows that may be advised: {id, name}. In Apple's catalog (one added by its feed's address may be private),
    with an episode not long ago."""
    with _connected(database) as c:
        return [dict(row) for row in c.execute(
            "SELECT id, name FROM channels WHERE itunes_id > 0 AND substr(last_date, 1, 10) >= date('now', ?) "
            "AND id NOT IN (%s)" % ','.join('?' * len(without)), ('-%d days' % FRESH_DAYS, *without))]


def genres(database=None) -> dict[int, frozenset]:
    """show -> the names of its genres, lower case; of shows we have (rows of old ones were left behind)."""
    found = {}
    with _connected(database) as c:
        for show, name in c.execute('SELECT p.podcast_id, g.name FROM genre_to_podcast p JOIN genres g ON g.id = p.genre_id '
                                    'JOIN channels ch ON ch.id = p.podcast_id'):
            found.setdefault(show, set()).add(str(name).lower())
    return {show: frozenset(names) for show, names in found.items()}


def follows(database=None, without=()) -> dict[int, set]:
    """chat -> the shows it follows, everybody's; `without` the welcome show, which nobody chose."""
    found = {}
    with _connected(database) as c:
        for person, show in c.execute('SELECT user_telegram_id, channel_id FROM user_channel_cs WHERE user_telegram_id > 0'):
            if show not in without:
                found.setdefault(person, set()).add(show)
    return found


def languages(database=None) -> dict[int, str]:
    """chat -> two letters of its language."""
    with _connected(database) as c:
        return {row[0]: str(row[1] or 'en')[:2].lower() for row in c.execute('SELECT telegramId, lang FROM users')}


def near(show_ids, database=None) -> dict[int, list[tuple]]:
    """show -> [(a show heard together with it, the score, people in common)], in one reading for all of them."""
    ids, found = list(show_ids)[:900], {}
    with _connected(database) as c:
        for show, *neighbour in c.execute('SELECT show_id, near_id, score, common FROM show_neighbours WHERE show_id IN (%s)'
                                          % ','.join('?' * len(ids)), ids):
            found.setdefault(show, []).append(tuple(neighbour))
    return found


def replace_neighbours(rows, database=None) -> int:
    """The night's count takes the place of the last one, in one transaction: a reader sees either, never half."""
    rows = list(rows)
    with _connected(database) as c:
        c.execute('DELETE FROM show_neighbours')
        # a show may have left while we counted: its pairs are passed over
        c.executemany('INSERT INTO show_neighbours SELECT ?,?,?,? WHERE EXISTS (SELECT 1 FROM channels WHERE id=?) '
                      'AND EXISTS (SELECT 1 FROM channels WHERE id=?)', ((*row, row[0], row[1]) for row in rows))
        return c.execute('SELECT COUNT(*) FROM show_neighbours').fetchone()[0]


def followed_by(person, database=None) -> set:
    """The shows this person follows now."""
    number = int(person[1:])
    with _connected(database) as c:
        if person[0] == 'c':
            rows = c.execute('SELECT channel_id FROM user_channel_cs WHERE user_telegram_id=?', (number,))
        else:
            rows = c.execute("SELECT ch.id FROM web_subs s JOIN channels ch ON s.show_key = 'i' || ch.itunes_id "
                             "WHERE s.account_id=?", (number,))
        return {row[0] for row in rows}


def taken_by(person, limit=100, database=None) -> set:
    """The shows of the last episodes this person asked for or played: they say as much as following."""
    number = int(person[1:])
    with _connected(database) as c:
        if person[0] == 'c':
            asked = c.execute("SELECT e.channel_id FROM usage_events u JOIN ai_episodes e ON e.ref = u.ref "
                              "WHERE u.user_id=? AND u.kind='rec' AND e.channel_id IS NOT NULL ORDER BY u.id DESC LIMIT ?",
                              (number, limit)).fetchall()
            accounts = "SELECT account_id FROM web_identities WHERE provider='telegram' AND subject=CAST(? AS TEXT)"
        else:
            asked, accounts = [], '?'
        played = c.execute("SELECT ch.id FROM web_progress p JOIN channels ch ON p.show_key = 'i' || ch.itunes_id "
                           "WHERE p.account_id IN (%s) ORDER BY p.updated_at DESC LIMIT ?" % accounts, (number, limit)).fetchall()
        return {row[0] for row in asked + played}


# --- a person's advice -----------------------------------------------------------------------------------------------

def rows_of(person, database=None) -> list[dict]:
    """Every row of the person, hidden and forgotten ones too: none of them is advised again as new."""
    with _connected(database) as c:
        return [dict(row) for row in c.execute('SELECT * FROM advice WHERE person=?', (person,))]


def add(person, rows, algorithm, now=None, database=None):
    """`rows`: (show, reason, because), the best first. A show advised before keeps its row. One that left while it
    was being chosen is passed over; a reason may speak of a show we have no more (an episode taken long ago)."""
    now = time.time() if now is None else now
    with _connected(database) as c:
        c.executemany('INSERT OR IGNORE INTO advice (person, show_id, reason, because_id, algorithm, place, added_at) '
                      'SELECT ?, ch.id, ?, (SELECT id FROM channels WHERE id=?), ?, ?, ? FROM channels ch WHERE ch.id=?',
                      ((person, reason, because, algorithm, place, now, show) for place, (show, reason, because)
                       in enumerate(rows, 1)))


def mark_seen(person, shows, now=None, database=None) -> int:
    """Shown to the person; only the first time counts. How many were new."""
    now = time.time() if now is None else now
    with _connected(database) as c:
        return sum(c.execute('UPDATE advice SET seen_at=? WHERE person=? AND show_id=? AND seen_at IS NULL',
                             (now, person, show)).rowcount for show in shows)


def hide(person, show_id, now=None, database=None):
    """Not interested. A show from a "similar" list was never advised: it gets its row now, already hidden."""
    now = time.time() if now is None else now
    with _connected(database) as c:
        if not c.execute('UPDATE advice SET hidden_at=? WHERE person=? AND show_id=?', (now, person, show_id)).rowcount:
            c.execute("INSERT INTO advice (person, show_id, reason, algorithm, place, added_at, seen_at, hidden_at) "
                      "SELECT ?, id, 'hidden', '', 0, ?, ?, ? FROM channels WHERE id=?", (person, now, now, now, show_id))


def unseen(person, database=None) -> int:
    """How many wait for the person: the number on the menu's button. Followed since, they do not count."""
    with _connected(database) as c:
        return c.execute(
            "SELECT COUNT(*) FROM advice a WHERE a.person=? AND a.seen_at IS NULL AND a.hidden_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM user_channel_cs s WHERE s.channel_id=a.show_id AND ('c' || s.user_telegram_id)=a.person)",
            (person,)).fetchone()[0]


def cards(show_ids, database=None) -> dict[int, dict]:
    """show -> what its card says: the show and its newest episode. A show without a known episode has none."""
    ids = list(show_ids)[:900]  # SQLite's 999 variables
    with _connected(database) as c:
        return {row['show_id']: dict(row) for row in c.execute(
            "SELECT ch.id show_id, ch.itunes_id, ch.name show, e.id episode_id, e.episode_hash episode, e.title, e.seconds, "
            "e.audio, e.image, e.callback_json, COALESCE(e.published, ch.last_date) published "
            "FROM channels ch JOIN channel_episode ce ON ce.channel_id = ch.id JOIN episodes e ON e.id = ce.episode_id "
            "WHERE ch.id IN (%s)" % ','.join('?' * len(ids)), ids)}


def names(show_ids, database=None) -> dict[int, str]:
    ids = [show for show in show_ids if show is not None][:900]
    with _connected(database) as c:
        return dict(tuple(row) for row in c.execute(
            'SELECT id, name FROM channels WHERE id IN (%s)' % ','.join('?' * len(ids)), ids))


def shows_of(itunes_ids, database=None) -> list[int]:
    """Our numbers of these shows of Apple's catalog."""
    ids = [int(number) for number in itunes_ids][:900]
    with _connected(database) as c:
        return [row[0] for row in c.execute(
            'SELECT id FROM channels WHERE itunes_id IN (%s)' % ','.join('?' * len(ids)), ids)]


def active_chats(days, database=None) -> list[int]:
    """Chats that used the bot lately and are still here: tomorrow's advice is made for them in the night."""
    with _connected(database) as c:
        return [row[0] for row in c.execute(
            'SELECT a.user_telegram_id FROM user_activity a JOIN users u ON u.telegramId = a.user_telegram_id '
            'WHERE a.at > ? AND a.user_telegram_id > 0 AND u.deleted_at IS NULL', (time.time() - days * 86400,))]


def forget(person, database=None):
    with _connected(database) as c:
        c.execute('DELETE FROM advice WHERE person=?', (person,))


def prune(seen_before, unseen_before, database=None) -> int:
    """Advice seen long ago may be given again, one that nobody came for is made anew. Hidden stays for good."""
    with _connected(database) as c:
        return c.execute('DELETE FROM advice WHERE hidden_at IS NULL AND (seen_at < ? OR (seen_at IS NULL AND added_at < ?))',
                         (seen_before, unseen_before)).rowcount
