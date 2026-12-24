# -*- coding: utf-8 -*-
"""Which show an RSS link is, one answer for the bot (searchModule.feed_page) and the web app (app/web/shows.py): the
channel we poll at that address, else the catalog's show with that feed (matched as an OPML import matches it:
iTunes-listed delivery), else the feed itself.
Locks: python app/web/test_web.py, python tools/botsim/test_botsim.py
"""
from typing import Any, NamedTuple

from app.service.podcast import ivoox, opml, podcast
from config import db_path
from db.connection import connect_sqlite


class Found(NamedTuple):
    channel_id: int | None   # ours, when we poll it
    itunes_id: int | None    # None: a feed the catalog does not know
    service_id: Any          # what a subscription is made by: the Apple id or the feed's address
    root: Any                # the feed's channel element; False: no feed answers there
    title: str               # '' too when none does


def find(url, ivoox_show=None) -> Found:
    """`ivoox_show`: the feed is this iVoox show's, so the channel we poll from it is taken, whatever the slug of its
    address."""
    connection = connect_sqlite(db_path)
    try:
        known = opml.known_channels(connection)
    finally:
        connection.close()
    if ivoox_show is not None:
        url = ivoox.stored_feed(ivoox_show, known.keys()) or url
    root, _ = podcast.podcast_info_query({'rss_link': url}, 'rss', cached=True)
    title = '' if root is False else next(
        (str(child.text or '').strip() for child in root if child.tag == 'title'), '')
    channel_id, service_id, service_name = opml.resolve(opml.Feed(title or url, url), known)
    return Found(channel_id, int(service_id) if service_name == 'itunes' else None, service_id, root, title)
