# -*- coding: utf-8 -*-
"""Podcasts to advise a person: the same advice in the bot and in the app.

    algorithm.py    which shows suit a person. Pure: plain data in, a ranked list out. The part made to be replaced
    neighbours.py   which shows are heard together, counted once a night over everybody's subscriptions
    catalogue.py    what the algorithm knows of the shows, read from the database
    feed.py         the rules of "For you": new on top, seen below, "pick more", "not interested"
    (db/recommendations.py keeps the rows; app/jobs/recommendations.py runs the night)

A screen asks feed.py and never the algorithm, and the algorithm never hears of a screen. So another algorithm is
another source or other weights (config.recommend_weights), and nothing else changes: check it first with
`python scripts/recommend_check.py`, it hides a show people follow and counts how often it is found.

A show added by a bare RSS link is never advised: such a feed may be private.
"""
import config

OFF, CREATOR, ALL = 'off', 'creator', 'all'


def running() -> bool:
    return config.recommendations != OFF


def opened(chat_id) -> bool:
    """Whether this person sees recommendations: config.recommendations is one of the three words above."""
    if config.recommendations == ALL:
        return True
    return config.recommendations == CREATOR and str(chat_id) == str(config.creatorId)
