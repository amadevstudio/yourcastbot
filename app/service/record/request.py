# -*- coding: utf-8 -*-
"""An episode asked for by a person: found in its show's feed and queued under the click limits.

No Telegram here, and nothing is said to the chat: the bot (recsModule.send_record_direct) and the web app
(app/web/library.py) tell the outcome their own way. Importing this logs nobody in, unlike the senders.
Locks: python app/controller/builders/test_latest_episode.py, python app/web/test_web.py
"""
from hashlib import sha256
from typing import NamedTuple

import app.service.podcast.podcast
import app.service.record.helpers
import lib.tools.time_tools.general
from app.core.sender import outbox
from app.service import analytics_events
from app.service.record import free_limit
from app.service.record.media import item_media
from config import db_path, maxPodcastDateCallDataHexLen, std_bitrate
from db.sqliteAdapter import SQLighter
from lib.requests.url import normalize_url
from lib.tools.logger import logger

# a subscription's newest episode is not queued while this many of the chat's clicks wait
LATEST_OPEN_LIMIT = 3


class Queued(NamedTuple):
    """What came of asking for an episode: `status` is one of the QUEUE_* below, `hit` the limit met."""
    status: str
    hit: free_limit.Hit | None = None


QUEUED = 'queued'
QUEUE_NO_CHANNEL = 'no_channel'
QUEUE_NO_FEED = 'no_feed'
QUEUE_NOT_FOUND = 'not_found'
QUEUE_LIMIT = 'limit'
QUEUE_WAITING = 'waiting'  # quiet only: LATEST_OPEN_LIMIT clicks of the chat wait already


def transform_duration(duration):
    if isinstance(duration, int):  # type(duration) is int:
        duration_sec = duration
    else:
        try:
            duration = duration.split(":")
        except Exception:
            duration = []
        duration_sec = 0
        if len(duration) < 4:
            for i in range(len(duration)):
                try:
                    duration_sec = duration_sec * 60 + int(duration[i])
                except Exception:
                    duration_sec = duration_sec * 60
    return duration_sec


def collect_record_info(channel_descr_children, show_page=''):
    result = {
        'link': '', 'descr': '', 'title': '',
        'pubDate': '', 'recordUniqId': '', 'duration': 0
    }
    guid = ""
    full_pub_date = ""
    for record in channel_descr_children:
        if record.tag == "enclosure":
            result['link'] = normalize_url(record.attrib["url"])
        # link = record.attrib["url"]
        elif record.tag == "description":
            try:
                result['descr'] = str(record.text)
            except Exception:
                result['descr'] = record.text
        elif record.tag == "title":
            result['title'] = str(record.text)
        elif record.tag == "pubDate":
            try:
                result['pubDate'] = lib.tools.time_tools.general.format_rss_last_date(str(record.text))
            except Exception:
                result['pubDate'] = record.text
            full_pub_date = str(record.text)

        elif record.tag == "guid":
            guid = str(record.text)

        elif record.tag == "{http://www.itunes.com/dtds/podcast-1.0.dtd}duration":
            result['duration'] = record.text
    # if link != "" and descr != "" and title != "":
    # 	flag = 1
    # needed to be set to 0. Don't know...

    result['recordUniqId'] = app.service.record.helpers.get_record_uniq_id(
        guid, full_pub_date, result['title'])
    result['guid'] = guid.strip()
    result['media'] = item_media(channel_descr_children, result['link'], show_page)

    return result


def queue_record(
        channel: dict | None, chat_id: int, lang_code: str, prev_hash: str | None, from_num: int | None,
        next_record: bool = False, latest: bool = False, quiet: bool = False, guid: str | None = None
) -> Queued:
    """Queue an episode of the channel for the chat (the one with prev_hash, the one before it
    with next_record, the newest with latest, the one with that RSS guid) under the click limits.
    Says nothing to the chat: the bot (send_record_direct) and the web app (app/web) tell it their own way.
    quiet: nobody tapped, so no pack is spent and a few waiting clicks are enough."""
    if channel is None:
        logger.warn("Channel is None for chat", chat_id)
        return Queued(QUEUE_NO_CHANNEL)

    if channel.get('itunes_id', None) is not None:
        payload = {'entity': 'podcast', 'id': channel['itunes_id']}
        root, pc_info = app.service.podcast.podcast.podcast_info_query(payload, cached=True)
        service_name = 'itunes'
        service_id = channel['itunes_id']
    elif channel.get('rss_link', None) is not None:
        payload = {'rss_link': channel['rss_link']}
        root, pc_info = app.service.podcast.podcast.podcast_info_query(payload, 'rss', cached=True)
        service_name = 'rss'
        service_id = channel['rss_link']
    else:
        root = False
        pc_info = {}
        service_name = ""
        service_id = ""

    if root is False:
        logger.warn("PARSING ERROR! In recsModule/sendRecord2")
        return Queued(QUEUE_NO_FEED)

    i = 0
    record_info = {}
    newer_record_info = {}
    ch_name = ""
    channel_link = ""

    for channelDescr in root.getchildren():
        if channelDescr.tag == "item":
            i += 1

            # пропускаем первые x, чтобы не считать их хэш
            if from_num is not None and i < from_num:
                continue

            record_info = collect_record_info(channelDescr.getchildren(), channel_link if channel.get('itunes_id') else '')
            date_hash = sha256(
                record_info['recordUniqId'].encode('utf-8')
            ).hexdigest()[0:maxPodcastDateCallDataHexLen]
            # пока хэш отличается, пропускаем
            if not latest and (date_hash != prev_hash if guid is None else record_info['guid'] != guid):
                newer_record_info = record_info
                record_info = {}
                continue
            else:
                break
        elif channelDescr.tag == "link":
            try:
                channel_link = normalize_url(channelDescr.text)
            except Exception:
                channel_link = channelDescr.text
        elif channelDescr.tag == "title":
            ch_name = str(channelDescr.text)

    if (
            (next_record and newer_record_info == {})  # берём следующую, но запись первая или данных нет
            or (not next_record and record_info == {})  # берём текущую, но данных нет
    ):
        return Queued(QUEUE_NOT_FOUND)

    i -= 1
    if next_record:  # следующая запись
        record_info = newer_record_info

    itunes_link = pc_info['itunesLink']
    if itunes_link is None or itunes_link == "None":
        itunes_link = ""
    if channel_link is None or channel_link == "None":
        channel_link = ""

    link = record_info['link']

    if record_info['descr'] is None or record_info['descr'] == "None":
        record_info['descr'] = ""
    if record_info['title'] is None or record_info['title'] == "None":
        record_info['title'] = ""
    if record_info['pubDate'] is None or record_info['pubDate'] == "None":
        record_info['pubDate'] = ""

    # Raw feed text: whoever shows it decodes it once (lib.markup.telegram_html).
    descr = record_info['descr']
    title = record_info['title']
    pub_date = record_info['pubDate']

    duration = record_info['duration']
    duration_sec = transform_duration(duration)
    utglangs = {chat_id: lang_code}
    record_uniq_id = record_info['recordUniqId']

    bitratestg = {}
    db_users = SQLighter(db_path)
    user = db_users.get_user_by_tg(chat_id)
    db_users.close()
    if user['bitrate'] is not None:
        bitratestg[chat_id] = int(user['bitrate'])
    else:
        bitratestg[chat_id] = std_bitrate

    try:
        podcast_id = channel['id']
    except Exception:
        podcast_id = None

    podcast_info = {
        'id': podcast_id,
        'title': title,
        'descr': descr,
        'itunesLink': itunes_link,
        'channelLink': channel_link,
        'chName': ch_name,
        'pubDate': pub_date,
        'duration_sec': duration_sec,
        'media': record_info['media'],
        'service_name': service_name,
        'service_id': service_id,
        'itunes_listed': bool(channel.get('itunes_id')),
        'with_next_ep_button': True,
        'requested': not quiet,
        'recNum': i,
        'recordUniqId': record_uniq_id
    }

    # without a plan: free_rec_per_week episodes by click in any 7 days;
    # a plan nobody paid for: trial_rec_per_day in any 24 hours; past them, a pack (db/click_packs.py)
    open_links = outbox.open_user_rec_links(chat_id)
    if quiet and len(open_links) >= LATEST_OPEN_LIMIT:
        return Queued(QUEUE_WAITING)  # several podcasts ticked at once: a few episodes, not a flood
    hit = free_limit.limit_hit(chat_id, link, open_links, use_pack=not quiet)  # a pack is spent by a tap
    if hit is not None:
        analytics_events.free_limit_hit(chat_id, hit.limit, quiet, hit.wait)
        return Queued(QUEUE_LIMIT, hit)

    outbox.enqueue_user_rec(
        {
            'action': 'rec', 'user_id': chat_id,
            'func_params': {
                'link': link, 'chat_ids': {chat_id: {}}, 'utglangs': utglangs,
                'bitratestg': bitratestg, 'podcastInfo': podcast_info}
        })
    return Queued(QUEUED)
