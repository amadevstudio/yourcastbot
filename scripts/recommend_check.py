# -*- coding: utf-8 -*-
"""How good the recommendations are, on the subscriptions we have, before people see a change of them.

    python scripts/recommend_check.py                                   # the weights of config.py
    python scripts/recommend_check.py together=1,genre=0.3 popular=1    # against others, one run each

From everyone tested the show followed last is hidden; the neighbours are counted without it, and the algorithm is
asked for five shows. How often the hidden one is among them is the number to beat. Shows nobody else follows (about a
third) cannot be found by anybody, so 100% is not the ceiling; compare the numbers with each other.
A difference under two "±" is luck. Reads the database only; ids never leave the process.
"""
import os
import random
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config  # noqa: E402
from app.service.payment.plan_end import WELCOME_CHANNEL_ID  # noqa: E402
from app.service.recommend import neighbours  # noqa: E402
from app.service.recommend.algorithm import EVERYBODY, Catalogue, Person, advise, home_languages  # noqa: E402
from db.connection import connect_sqlite  # noqa: E402
from db import recommendations as storage  # noqa: E402

PEOPLE = 1500


def last_followed(database):
    """chat -> its shows, the first followed first."""
    c, found = connect_sqlite(database), {}
    try:
        for person, show in c.execute('SELECT user_telegram_id, channel_id FROM user_channel_cs '
                                      'WHERE user_telegram_id > 0 AND channel_id <> ? ORDER BY id', (WELCOME_CHANNEL_ID,)):
            found.setdefault(person, []).append(show)
    finally:
        c.close()
    return found


def check(all_weights, database=None, seed=1, people=PEOPLE):
    """[(weights, found among 5 in %, the error of it, different shows offered)]."""
    database = database or config.db_path
    follows, speaks, genres = last_followed(database), storage.languages(database), storage.genres(database)
    tested = [person for person, shows in follows.items() if len(shows) > 1]
    tested = random.Random(seed).sample(tested, min(people, len(tested)))
    hidden = {person: follows[person][-1] for person in tested}
    known = {person: set(shows) - {hidden.get(person)} for person, shows in follows.items()}
    every = {show for shows in follows.values() for show in shows}  # a dead show is a fair question too
    near = dict(neighbours.count(known, every))
    listeners = {EVERYBODY: {}}
    for person, shows in known.items():
        for audience in (listeners.setdefault(speaks.get(person, 'en'), {}), listeners[EVERYBODY]):
            for show in shows:
                audience[show] = audience.get(show, 0) + 1
    kinds, homes = {show: genres.get(show, frozenset()) for show in every}, home_languages(listeners)

    def catalogue(person):  # as catalogue.py: no show of a language the person does not follow
        speaks = {speaks_of(person), *(homes[show] for show in known[person] if show in homes)}
        return Catalogue(genres={show: names for show, names in kinds.items() if show not in homes or homes[show] in speaks},
                         listeners=listeners, near=lambda show: near.get(show, ()), all_genres=genres)

    def speaks_of(person):
        return speaks.get(person, 'en')

    result = []
    for weights in all_weights:
        hits, offered = 0, set()
        for person in tested:
            five = [item.show for item in advise(
                Person(speaks_of(person), frozenset(known[person])), catalogue(person), weights)[:5]]
            hits += hidden[person] in five
            offered.update(five)
        share = hits / max(1, len(tested))
        result.append((weights, 100 * share, 100 * (share * (1 - share) / max(1, len(tested))) ** .5, len(offered)))
    return result


def main():
    asked = [{name: float(value) for name, value in (part.split('=') for part in text.split(','))} for text in sys.argv[1:]]
    started = time.monotonic()
    for weights, share, error, offered in check([config.recommend_weights, {'popular': 1.0}, *asked]):
        print('%5.1f%% ± %.1f   %4d different shows   %s' % (share, error, offered, weights))
    print('%.0f s' % (time.monotonic() - started))


if __name__ == '__main__':
    main()
