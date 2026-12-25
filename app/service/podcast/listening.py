# -*- coding: utf-8 -*-
"""The newest episode of a show, kept as the updater reads the feed (db/episodes.py), before its early returns."""
from hashlib import sha256

from app.controller.types_helpers.recs import rec_callback_data_identifier
from app.service.record.helpers import get_record_uniq_id, transform_duration
from config import maxPodcastDateCallDataHexLen
from db import episodes
from lib.requests.url import is_web_url
from lib.tools.time_tools.general import get_strped_datetime

ITUNES = '{http://www.itunes.com/dtds/podcast-1.0.dtd}'


def remember_latest(root, channel, database=None):
    item = root.find('item')
    if item is None:
        return None

    def value(tag):
        node = item.find(tag)
        return str(node.text) if node is not None else ''

    guid, date, title = value('guid'), value('pubDate'), value('title')
    raw_id = get_record_uniq_id(guid, date, title)
    # Updater strips line breaks/outer spaces from dates, while rec hashes
    # use the original date. Keep both contracts, without moving either cursor.
    cursor = get_record_uniq_id(guid, date.replace('\n', '').strip(), title)
    callback = rec_callback_data_identifier(channel['id'], None, None,
        sha256(raw_id.encode('utf-8')).hexdigest()[:maxPodcastDateCallDataHexLen], 1)
    # what a card of it shows and plays: a feed that lacks a thing leaves it unknown
    enclosure, image, duration = item.find('enclosure'), item.find(ITUNES + 'image'), item.find(ITUNES + 'duration')
    audio = enclosure.get('url') if enclosure is not None else None
    image = image.get('href') if image is not None else None
    return episodes.remember(
        title, root.findtext('title') or channel['name'], callback, database, channel_id=channel['id'],
        published=_iso(date), seconds=transform_duration(duration.text) if duration is not None else None,
        audio=audio if is_web_url(audio) else None, image=image if is_web_url(image) else None, latest_cursor=cursor)


def _iso(date) -> str | None:
    """1970 is what an unreadable date is read as: unknown."""
    try:
        parsed = get_strped_datetime(date)
        return parsed.isoformat() if parsed.year > 1970 else None
    except Exception:
        return None
