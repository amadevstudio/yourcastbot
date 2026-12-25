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
from app.service.recommend.algorithm import Catalogue, Near
from db import recommendations as storage

KEEP_SECONDS = 3600
_lock = threading.Lock()
_kept: dict = {}  # database -> (when, Shelf)


class Shelf:
    """The shows and their audiences at one moment. `catalogue()` is the part of it one person may be advised."""

    def __init__(self, database=None):
        self.database = database
        self.names = {row['id']: row['name'] for row in storage.shows(database, without=(WELCOME_CHANNEL_ID,))}
        self.genres = storage.genres(database)
        self.scripts = {show: name_scripts(name) for show, name in self.names.items()}
        self.listeners: dict = {}
        speaks = storage.languages(database)
        for person, shows in storage.follows(database, without=(WELCOME_CHANNEL_ID,)).items():
            audience = self.listeners.setdefault(speaks.get(person, 'en'), {})
            for show in shows:
                if show in self.names:
                    audience[show] = audience.get(show, 0) + 1

    def catalogue(self, language, own) -> Catalogue:
        """Shows with names this person reads: letters of their language, or of a show they follow already."""
        known = set().union(*(name_scripts(name) for name in storage.names(own, self.database).values())) if own else set()
        may = {show: self.genres.get(show, frozenset()) for show, name in self.names.items()
               if readable(name, language) or self.scripts[show] <= known | {'LATIN'}}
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
