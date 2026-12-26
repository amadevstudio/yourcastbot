# -*- coding: utf-8 -*-
"""The rules of "For you" (the owner's calls, 2026-12-25). They do not depend on how the shows were chosen.

    new      what this person has not been shown yet, and what they were first shown today. On top
    seen     shown on an earlier day. Below, without the "new" mark
    gone     followed or "not interested": at once. Seen for SEEN_DAYS without a tap: rests for REST_DAYS

A day adds DAILY shows, and only when somebody comes: whoever stays away for a week finds three, not twenty. "Pick
more" adds MORE of them right under the new ones, so nothing on the screen jumps. When the good ones are over, it says
so instead of offering what does not suit.

    Monday            Tuesday            Tuesday, after "pick more"
    Lex Fridman       Hard Fork          Hard Fork
    Distractible      Acquired           Acquired
                      ------------       The Daily
                      Lex Fridman        ------------
                      Distractible       Lex Fridman, Distractible

The list is one for the bot and the app. Lock: python app/service/recommend/test_feed.py
"""
import threading
import time
from collections import Counter
from typing import NamedTuple

import config
from app.service.recommend import algorithm, catalogue
from app.service.recommend.algorithm import Person
from db import recommendations as storage

DAY = 86400
FIRST, DAILY, MORE = 5, 3, 5
SAME_GENRE = 2  # of one genre among the shows added at once, while there are others
SEEN_SHOWN = 15  # earlier ones shown: a list, not an archive
SEEN_DAYS, REST_DAYS, UNSEEN_DAYS = 14, 90, 30
SIMILAR = 20  # shows "similar" to one: four screens of the bot
_choosing = threading.Lock()  # two requests of one person at once must not add twice


class Card(NamedTuple):
    """One advised show with its newest episode, ready for a screen."""
    show_id: int
    itunes_id: int
    show: str
    reason: str
    because: str | None  # the name of the person's own show the reason speaks of
    new: bool
    episode: str
    title: str
    published: str
    seconds: int
    audio: str | None
    image: str | None
    button: str  # the callback data of Listen, JSON


class Feed(NamedTuple):
    new: list
    seen: list

    @property
    def personal(self) -> bool:
        """Something here is chosen by the person's own shows. Half of the people who use the bot follow none of their
        own (159 of 340 on 2026-12-25): theirs is what is popular, and the screens say so instead of "for you"."""
        return any(card.reason not in (algorithm.POPULAR, algorithm.UNSAID) for card in self.new + self.seen)


def look(person, language, now=None, database=None) -> Feed:
    """The person's list as of now; the first look of a day adds the day's shows to it."""
    now = time.time() if now is None else now
    _add_todays(person, language, now, database)
    return _feed(person, now, database)


def pick_more(person, language, now=None, database=None) -> int:
    """How many were added; 0: nothing good is left for now."""
    now = time.time() if now is None else now
    with _choosing:
        return _pick(person, language, MORE, now, database)


def prepare(person, language, now=None, database=None):
    """The day's shows ahead of the visit, so that the menu can say how many are new (the night's job)."""
    _add_todays(person, language, time.time() if now is None else now, database)


def similar(show_id, person, language, database=None) -> list:
    """Shows like this one, the best first, as Cards. The same algorithm for somebody who follows this show alone;
    without what the real person follows or does not want."""
    shelf = catalogue.shelf(database)
    alike = Person(_two_letters(language), frozenset({show_id}))
    unwanted = storage.followed_by(person, database) | {row['show_id'] for row in storage.rows_of(person, database) if row['hidden_at']}
    advice = [item for item in algorithm.advise(alike, shelf.catalogue(alike.language, alike.own), config.recommend_weights)
              if item.show not in unwanted and item.reason != algorithm.POPULAR]  # popular is not similar
    return _cards([(item.show, item.reason, item.because, True) for item in advice], database)[:SIMILAR]


def seen(person, shows, now=None, database=None) -> int:
    return storage.mark_seen(person, shows, now, database)


def hide(person, show_id, database=None):
    storage.hide(person, show_id, database=database)


def unseen(person, database=None) -> int:
    return storage.unseen(person, database)


def prune(database=None, now=None) -> int:
    now = time.time() if now is None else now
    return storage.prune(now - (SEEN_DAYS + REST_DAYS) * DAY, now - UNSEEN_DAYS * DAY, database)


# --- inside ----------------------------------------------------------------------------------------------------------

def _two_letters(language) -> str:
    return str(language or 'en')[:2].lower()


def _today(now) -> float:
    """The day's start, UTC: one for everybody, a person's own midnight is not known."""
    return now - now % DAY


def _add_todays(person, language, now, database):
    with _choosing:
        rows = storage.rows_of(person, database)
        if any(row['added_at'] >= _today(now) for row in rows):
            return
        waiting = storage.unseen(person, database)
        wanted = (DAILY if rows else FIRST) - waiting
        if wanted > 0:
            _pick(person, language, wanted, now, database)


def _pick(person, language, count, now, database) -> int:
    """Add the best shows this person was never advised. A row, hidden or resting, is why a show does not come twice."""
    followed = storage.followed_by(person, database)
    liked = (followed | storage.taken_by(person, database=database)) - {catalogue.WELCOME_CHANNEL_ID}
    who = Person(_two_letters(language), frozenset(liked))
    shelf = catalogue.shelf(database)
    told = {row['show_id'] for row in storage.rows_of(person, database)} | followed
    left = [item for item in algorithm.advise(who, shelf.catalogue(who.language, liked), config.recommend_weights)
            if item.show not in told]
    playable = storage.cards([item.show for item in left], database)  # before choosing: one without an episode holds no place
    chosen = _varied([item for item in left if item.show in playable], shelf.genres, count)
    storage.add(person, [(item.show, item.reason, item.because) for item in chosen], config.recommend_algorithm, now, database)
    return len(chosen)


def _varied(advice, genres, count) -> list:
    """The best `count`, at most SAME_GENRE of a genre; when that leaves too few, the best of those passed over."""
    chosen, passed, taken = [], [], Counter()
    for item in advice:
        kinds = genres.get(item.show, ())
        if any(taken[kind] >= SAME_GENRE for kind in kinds):
            passed.append(item)
            continue
        chosen.append(item)
        taken.update(kinds)
        if len(chosen) == count:
            return chosen
    return chosen + passed[:count - len(chosen)]


def _feed(person, now, database) -> Feed:
    today, followed = _today(now), storage.followed_by(person, database)
    rows = [row for row in storage.rows_of(person, database) if not row['hidden_at'] and row['show_id'] not in followed]
    new = [row for row in rows if row['seen_at'] is None or row['seen_at'] >= today]
    earlier = [row for row in rows if row['seen_at'] is not None and today - SEEN_DAYS * DAY <= row['seen_at'] < today]
    # the newest day first; within it as they were added, so "pick more" lands right above its button
    new.sort(key=lambda row: (-_today(row['added_at']), row['added_at'], row['place']))
    earlier.sort(key=lambda row: (-row['seen_at'], -row['added_at'], row['place']))
    cards = _cards([(row['show_id'], row['reason'], row['because_id'], True) for row in new]
                   + [(row['show_id'], row['reason'], row['because_id'], False) for row in earlier[:SEEN_SHOWN]], database)
    return Feed([card for card in cards if card.new], [card for card in cards if not card.new])


def _cards(rows, database) -> list:
    """(show, reason, because, new) as Cards, in their order. A reason whose show has left is not said."""
    known = storage.cards([row[0] for row in rows], database)
    names = storage.names({row[2] for row in rows}, database)
    made = []
    for show, reason, because, new in rows:
        card = known.get(show)
        if card is None:
            continue
        if reason != algorithm.POPULAR and because not in names:
            reason = algorithm.UNSAID
        made.append(Card(show, card['itunes_id'], card['show'], reason, names.get(because), new, card['episode'], card['title'],
                         str(card['published'] or ''), int(card['seconds'] or 0), card['audio'], card['image'], card['callback_json']))
    return made
