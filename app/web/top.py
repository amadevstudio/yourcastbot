# -*- coding: utf-8 -*-
"""The bot's charts (app/controller/builders/topModule.py) for the web: the same marks, the same order."""
from app.i18n.messages import get_message_rtd
from app.service.podcast import episode_subscribe
from app.web import rich
from app.web import shows as catalog
from config import db_path
from db.sqliteAdapter import SQLighter

PAGE = 24
SECONDS = 600  # a chart counts every mark there is, and changes slowly


def _listeners(language) -> str:
    """As `users.lang` holds it: Telegram's own code."""
    return language.lower()


@catalog.kept_for(SECONDS)
def genres(language, own) -> list[dict]:
    db = SQLighter(db_path)
    try:
        rows = db.select_genres(_listeners(language), own, limit=101)
    finally:
        db.close()
    return [{'id': row['id'], 'name': get_message_rtd(['genres', row['name']], language).capitalize()} for row in rows]


@catalog.kept_for(SECONDS)
def shows(language, own, genre, page) -> dict:
    db = SQLighter(db_path)
    try:
        rows = [dict(row) for row in db.select_top(genre or None, _listeners(language), own, limit=PAGE + 1,
                                                   offset=(page - 1) * PAGE)]
    finally:
        db.close()
    found, names, marks = [], {}, {}
    for row in rows[:PAGE]:
        show = episode_subscribe.channel(channel_id=row['id'])
        if show and show['itunes_id']:  # one added by its feed is its follower's alone (shows.py)
            key = 'i%d' % show['itunes_id']
            found.append(key)
            names[key], marks[key] = row['name'], (row['rate'], row['rates_count'])
    listed = {card['show_key']: card for card in catalog.cards(found, names)}
    return {'more': len(rows) > PAGE, 'shows': [
        {**(listed.get(key) or {'show_key': key, 'title': rich.plain(names[key], 300)}),
         'rate': marks[key][0], 'votes': marks[key][1]} for key in dict.fromkeys(found)]}
