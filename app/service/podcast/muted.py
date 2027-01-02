"""A chat with a plan whose own podcasts all have new episodes turned off: nothing the plan brings arrives.

On 2027-01-02, 732 of 2355 live chats with podcasts of their own had every one turned off (subscriptions of the
old bot, mostly; why is not known), and the survey's gift told them "new episodes will arrive on their own". So
where a plan is given they are offered a button that turns them on (whySurveyModule). Only who needs it: a show
that still publishes (an episode in `ALIVE_DAYS`), and none of those is on already: who keeps some on has chosen.

`turn_on` puts each subscription at the newest episode, as following anew does (`add_sub`): only later ones come,
not the years since. It reads the feeds, so it runs off the tap's thread; the switch itself is written at once.
Lock: python app/jobs/test_why_survey.py
"""
import time
from threading import Thread

from app.service.payment.plan_end import NAMED_SHOWS, WELCOME_CHANNEL_ID, _name, shows_text
from config import db_path
from db.connection import connect_sqlite
from lib.tools.logger import logger
from lib.tools.time_tools.general import get_strped_datetime

ALIVE_DAYS = 60
LOOKUP_TIMEOUT = (3, 5)  # the screen waits for it


def _lookup(itunes_ids) -> list:
    import requests
    from app.service.podcast import catalog
    return catalog.lookup_many(
        itunes_ids, get=lambda *a, **kw: requests.get(*a, **dict(kw, timeout=LOOKUP_TIMEOUT)))


def shows(telegram_id, database=None, now=None, lookup=_lookup):
    """The chat's own shows to offer, [{id, itunes_id, rss_link, name}], newest subscription first; [] when it needs
    none; None when the catalog did not say which of them still publish."""
    now = time.time() if now is None else now
    connection = connect_sqlite(db_path if database is None else database)
    try:
        rows = [dict(zip(('id', 'itunes_id', 'rss_link', 'name', 'last_date', 'notify'), row)) for row in
                connection.execute(
                    "SELECT c.id, c.itunes_id, c.rss_link, c.name, c.last_date, s.notify "
                    "FROM user_channel_cs s JOIN channels c ON c.id = s.channel_id "
                    "WHERE s.user_telegram_id = ? AND s.channel_id != ? ORDER BY s.id DESC",
                    (int(telegram_id), WELCOME_CHANNEL_ID))]
    finally:
        connection.close()
    if not any(not row['notify'] for row in rows):
        return []
    # the stored date of a show nobody gets is as old as its last poll: the catalog's is asked
    listed = [row['itunes_id'] for row in rows if row['itunes_id']][:200]
    dates = {}
    if listed:
        try:
            dates = {str(item.get('collectionId')): item.get('releaseDate') for item in lookup(listed)}
        except Exception as e:
            logger.warn("muted shows: the catalog:", type(e).__name__, e)
            return None

    def alive(row):
        date = dates.get(str(row['itunes_id'])) or row['last_date']
        return bool(date) and get_strped_datetime(date).timestamp() >= now - ALIVE_DAYS * 86400
    living = [row for row in rows if alive(row)]
    return [] if any(row['notify'] for row in living) else living


def names(rows, language_code) -> str:
    """"A", "A and B", "A, B and 3 more", as HTML."""
    named = [name for name in (_name(row['name']) for row in rows) if name]
    return shows_text(named[:NAMED_SHOWS], len(named), language_code)


def _to_newest(telegram_id, rows) -> None:
    from app.service.podcast.subscription import add_sub_off_page
    for row in rows:
        try:
            listed = row['itunes_id']
            add_sub_off_page(telegram_id, row['id'], listed or row['rss_link'], 'itunes' if listed else 'rss',
                             start_trial=False)
        except Exception as e:  # it is on, as the page's button leaves it: at most the circle's catch-up comes
            logger.warn("muted shows: cursor", row['id'], type(e).__name__, e)


def turn_on(telegram_id, rows) -> None:
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        for row in rows:
            db.turn_notify_tg(telegram_id, row['id'], True)
    finally:
        db.close()
    Thread(target=_to_newest, args=(telegram_id, rows), daemon=True).start()
