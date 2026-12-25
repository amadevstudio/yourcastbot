# -*- coding: utf-8 -*-
"""What the algorithm knows of the shows, read from the database and kept for an hour: subscriptions of thousands of
people change little in one, and a screen must not wait for them to be counted.

The neighbours of the person's own shows are read each time; the night has counted them (app/jobs/recommendations.py).
Lock: python app/service/recommend/test_feed.py
"""
import threading
import time

from app.service.payment.plan_end import WELCOME_CHANNEL_ID
from app.service.podcast.scripts import name_scripts, readable
from app.service.recommend.algorithm import EVERYBODY, Catalogue, Near, home_languages
from db import recommendations as storage

KEEP_SECONDS = 3600
# advised only to who follows one of the kind already: nobody wants to be told in public that this is what suits them
DELICATE = frozenset({'sexuality'})
_lock = threading.Lock()
_kept: dict = {}  # database -> (when, Shelf)


class Shelf:
    """The shows and their audiences at one moment. `catalogue()` is the part of it one person may be advised."""

    def __init__(self, database=None):
        self.database = database
        self.names = {row['id']: row['name'] for row in storage.shows(database, without=(WELCOME_CHANNEL_ID,))}
        self.genres = storage.genres(database)
        self.scripts = {show: name_scripts(name) for show, name in self.names.items()}
        self.listeners: dict = {EVERYBODY: {}}
        self._readable: dict = {}  # language -> the shows with names in its letters
        speaks = storage.languages(database)
        for person, shows in storage.follows(database, without=(WELCOME_CHANNEL_ID,)).items():
            for audience in (self.listeners.setdefault(speaks.get(person, 'en'), {}), self.listeners[EVERYBODY]):
                for show in shows:
                    if show in self.names:
                        audience[show] = audience.get(show, 0) + 1

        self.homes = home_languages(self.listeners)

    def readable(self, language) -> frozenset:
        """Looked at letter by letter once an hour a language: it was four fifths of every request."""
        if language not in self._readable:
            self._readable[language] = frozenset(show for show, name in self.names.items() if readable(name, language))
        return self._readable[language]

    def catalogue(self, language, own) -> Catalogue:
        """The shows for this person. What they follow already widens it: a Persian show followed by somebody whose
        Telegram is in English says that they read Persian."""
        letters = {'LATIN'}.union(*(name_scripts(name) for name in storage.names(own, self.database).values()))
        speaks = {language, *(self.homes[show] for show in own if show in self.homes)}
        open_to = {kind for show in own for kind in self.genres.get(show, ())}
        may = {show: self.genres.get(show, frozenset()) for show in self.names
               if (show in self.readable(language) or self.scripts[show] <= letters)
               and self.homes.get(show, language) in speaks
               and not (self.genres.get(show, frozenset()) & DELICATE) - open_to}
        near = storage.near(own, self.database)
        return Catalogue(genres=may, listeners=self.listeners, all_genres=self.genres,
                         near=lambda show: [Near(*row) for row in near.get(show, ())])


def shelf(database=None) -> Shelf:
    with _lock:  # one count at a time: the others wait for it instead of counting too
        kept = _kept.get(database)
        if kept is None or time.monotonic() - kept[0] > KEEP_SECONDS:
            kept = _kept[database] = (time.monotonic(), Shelf(database))
        return kept[1]


def forget():
    _kept.clear()
