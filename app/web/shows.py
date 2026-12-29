# -*- coding: utf-8 -*-
"""Shows and episodes for the web app: search, a show's page, an episode, what is popular.

A show is named by its key: `i<Apple's id>`, or `c<our channel's id>` for one added by a bare RSS link. A `c` show
opens only for a chat that follows it: such a feed may be private (a paid feed's address is its password), and
channel ids can be walked. An episode is named by the bot's own hash of it (`dh`), the same in both.

A read feed is kept in memory for CACHE_SECONDS, one reading of a show at a time and FEEDS_AT_ONCE in all: a
10k-episode feed takes this server's one core for a second. Lock: python app/web/test_web.py
"""
import functools
import re
import threading
import time
from collections import OrderedDict
from email.utils import parsedate_to_datetime
from hashlib import sha256
from typing import NamedTuple

from app.controller.builders import onboarding
from app.service.record.helpers import transform_duration
from app.service.record.request import collect_record_info
from app.service.podcast import apple_episode, catalog, episode_search, feed_link, ivoox, spotify
from app.service.podcast.podcast import podcast_info_query
from app.service.podcast import episode_subscribe
from app.web import rich
from config import maxPodcastDateCallDataHexLen
from db import web as storage
from lib.requests.url import is_web_url, normalize_url
from lib.tools.logger import logger

CACHE_SECONDS = 300
CACHE_SHOWS = 24
CACHE_SEARCHES = 300
SEARCH_SECONDS = 3600
DAY = 86400
CARD_SECONDS = 30 * DAY
FEEDS_AT_ONCE = 3
DESCRIBED = 200  # the newest episodes keep their description in memory; an older one is read again
PAGE = 30
POPULAR = 18
ITUNES = '{http://www.itunes.com/dtds/podcast-1.0.dtd}'
CONTENT = '{http://purl.org/rss/1.0/modules/content/}encoded'
KEY = re.compile(r'[ic][1-9][0-9]{0,14}')
EPISODE = re.compile(r'[0-9a-f]{%d}|apple-[1-9][0-9]{0,15}' % maxPodcastDateCallDataHexLen)


def kept_for(seconds, most=200):
    """An answer that is the same for everyone, kept in memory by its arguments."""
    def wrap(ask):
        answers: OrderedDict = OrderedDict()
        lock = threading.Lock()

        @functools.wraps(ask)
        def kept(*args):
            with lock:
                found = answers.get(args)
                if found and time.monotonic() - found[0] < seconds:
                    return found[1]
            result = ask(*args)
            with lock:
                answers[args] = (time.monotonic(), result)
                answers.move_to_end(args)
                while len(answers) > most:
                    answers.popitem(last=False)
            return result
        kept.forget = answers.clear
        return kept
    return wrap


class NotFound(Exception):
    """No such show or episode, or not for this viewer: both read the same."""


class Unavailable(Exception):
    """The show's host or the catalog does not answer now."""


class Closed(Unavailable):
    """The show has no public feed (Apple lists it without one): trying again brings nothing."""


class Episode(NamedTuple):
    id: str
    title: str
    published: str  # ISO 8601, '' when the feed's date is unreadable
    seconds: int
    audio: str
    image: str
    guid: str
    description: str | None  # the feed's HTML; None: read it again (DESCRIBED)


class Show(NamedTuple):
    key: str
    channel: dict  # what request.queue_record takes
    title: str
    author: str
    image: str
    site: str
    description: str
    genres: list
    episodes: list


_shows: OrderedDict = OrderedDict()
_searches: OrderedDict = OrderedDict()
_unlisted: dict = {}  # shows Apple says nothing of: when it was asked
_closed: dict = {}  # shows without a feed: when that was found
_lock = threading.Lock()
_reading: dict = {}
_feeds = threading.BoundedSemaphore(FEEDS_AT_ONCE)


def _date(value) -> str:
    try:
        return parsedate_to_datetime(str(value)).isoformat()
    except (TypeError, ValueError, IndexError, OverflowError):
        return ''


def _image(url) -> str:
    """A cover's address, over https: an https page shows no other, and almost every host has it."""
    url = normalize_url(url) if is_web_url(url) else ''
    return 'https://' + url[7:] if url.startswith('http://') else url


def _episode(item, show_site, with_description) -> Episode | None:
    children = item.getchildren()
    try:
        info = collect_record_info(children, show_site)
    except Exception:  # an item with a broken enclosure is one episode less, not a page less
        return None
    if not is_web_url(info['link']):
        return None
    image, raw_date, encoded = '', '', ''
    for node in children:
        if node.tag == ITUNES + 'image':
            image = _image(node.get('href'))
        elif node.tag == 'pubDate':
            raw_date = str(node.text)
        elif node.tag == CONTENT and with_description:
            encoded = str(node.text or '')
    description = str(info['descr'] or '')
    if description == 'None':
        description = ''
    if len(encoded) > len(description):  # the full notes, when `description` is their first lines
        description = encoded
    return Episode(
        id=sha256(info['recordUniqId'].encode('utf-8')).hexdigest()[:maxPodcastDateCallDataHexLen],
        title=rich.plain(info['title'], 500), published=_date(raw_date),
        seconds=transform_duration(info['duration']), audio=info['link'], image=image, guid=info['guid'],
        description=description[:rich.MAX_CHARS] if with_description else None)


def _channel(key, chat_id) -> dict:
    """Our row of the show, when there is one and this viewer may see it. Raises NotFound."""
    if not KEY.fullmatch(str(key)):
        raise NotFound()
    number = int(key[1:])
    if key[0] == 'i':
        row = episode_subscribe.channel(itunes_id=number)
        return {'id': row['id'] if row else None, 'itunes_id': number, 'rss_link': row['rss_link'] if row else None}
    row = episode_subscribe.channel(channel_id=number)
    if row is None or chat_id is None or not episode_subscribe.follows(chat_id, number):
        raise NotFound()
    return {'id': row['id'], 'itunes_id': row['itunes_id'] or None, 'rss_link': row['rss_link']}


def _known_closed(itunes_id) -> bool:
    return time.monotonic() - _closed.get(itunes_id, -SEARCH_SECONDS) < SEARCH_SECONDS  # an hour: a feed may appear


def _found_closed(itunes_id) -> bool:
    """Asked of the catalogs only when a show did not open."""
    try:
        if not catalog.without_feed(itunes_id):
            return False
    except Exception as e:
        logger.warn('web closed show:', itunes_id, type(e).__name__)
        return False
    if len(_closed) >= CACHE_SEARCHES:
        _closed.clear()
    _closed[itunes_id] = time.monotonic()
    return True


def _read(channel):
    """(the feed's channel element, the catalog's data). Raises NotFound, Unavailable, Closed."""
    # a feed we know that does not answer is a host that is down, whatever the catalog says
    may_be_closed = channel['itunes_id'] and not channel['rss_link']
    if may_be_closed and _known_closed(channel['itunes_id']):
        raise Closed()
    if not _feeds.acquire(timeout=30):
        raise Unavailable()
    try:
        root, info = False, {}
        if channel['itunes_id']:
            root, info = podcast_info_query({'entity': 'podcast', 'id': channel['itunes_id']}, cached=True)
        if root is False and channel['rss_link']:  # the catalog is down, or our RSS show
            root, info = podcast_info_query({'rss_link': channel['rss_link']}, 'rss', cached=True)
        if root is False:
            if may_be_closed and _found_closed(channel['itunes_id']):
                raise Closed()
            raise Unavailable()
        return root, info
    finally:
        _feeds.release()


def _parse(key, channel, root, info) -> Show:
    title, author, image, own_image, site, description, episodes = '', '', '', '', '', '', []
    for node in root.getchildren():
        if node.tag == 'title':
            title = str(node.text or '')
        elif node.tag == 'link' and node.text:
            site = str(node.text).strip()
        elif node.tag == 'description':
            description = str(node.text or '')
        elif node.tag == ITUNES + 'author':
            author = str(node.text or '')
        elif node.tag == ITUNES + 'image':
            own_image = _image(node.get('href'))
        elif node.tag == 'image':
            image = _image(node.findtext('url'))
        elif node.tag == 'item':
            episode = _episode(node, site if channel['itunes_id'] else '', len(episodes) < DESCRIBED)
            if episode is not None:
                episodes.append(episode)
    data = info.get('itunesData') or {}
    return Show(
        key=key, channel=channel, title=rich.plain(title or data.get('collectionName') or '', 300),
        author=rich.plain(author or data.get('artistName') or '', 200),
        image=_image(data.get('artworkUrl600')) or own_image or image, site=site if is_web_url(site) else '',
        description=description[:rich.MAX_CHARS],
        genres=[str(genre) for genre in data.get('genres') or [] if genre != 'Podcasts'][:4], episodes=episodes)


def cached(key) -> bool:
    entry = _shows.get(key)
    return entry is not None and time.monotonic() - entry[0] < CACHE_SECONDS


def load(key, chat_id=None) -> Show:
    """The show as this viewer may see it. Raises NotFound, Unavailable (Closed: for good)."""
    channel = _channel(key, chat_id)  # every time: the right to see it is the viewer's, not the cache's
    with _lock:
        if cached(key):
            _shows.move_to_end(key)
            return _shows[key][1]._replace(channel=channel)
        reading = _reading.setdefault(key, threading.Lock())
    with reading:
        with _lock:
            if cached(key):
                return _shows[key][1]._replace(channel=channel)
        try:
            show = _parse(key, channel, *_read(channel))
        finally:
            with _lock:
                _reading.pop(key, None)
        with _lock:
            _shows[key] = (time.monotonic(), show)
            _shows.move_to_end(key)
            while len(_shows) > CACHE_SHOWS:
                _shows.popitem(last=False)
    if key[0] == 'i':  # a private show's name stays out of the shared list of names
        storage.remember_shows([_card(key, show.title, show.author, show.image)])
        if show.episodes:
            newest = show.episodes[0]
            storage.keep_latest(key, newest.id, newest.title, show.title, newest.published)
        else:
            storage.touch_latest(key)
    return show


def _card(key, title, author, image) -> dict:
    return {'show_key': key, 'title': str(title), 'author': str(author or ''), 'image': str(image or '')}


def page(show, number=1, query='', oldest_first=False) -> dict:
    """{'episodes', 'count', 'pages'}: PAGE of them, those with every word of `query` in the title."""
    words = query.casefold().split()
    found = [item for item in show.episodes if all(word in item.title.casefold() for word in words)]
    if oldest_first:
        found = found[::-1]
    start = (number - 1) * PAGE
    return {'episodes': found[start:start + PAGE], 'count': len(found), 'pages': max(1, -(-len(found) // PAGE))}


def episode(show, episode_id) -> Episode:
    """The episode with its description; `apple-<id>` is one the search found. Raises NotFound, Unavailable."""
    if not EPISODE.fullmatch(str(episode_id)):
        raise NotFound()
    guid = None
    if episode_id.startswith('apple-'):
        number = int(episode_id[6:])
        guid = episode_search.guid(number)
        if guid is None:
            try:
                named = apple_episode.find(apple_episode.Link(show.channel['itunes_id'], number, 'us'))
            except Exception:
                raise Unavailable()
            guid = named.guid if named else None
        if guid is None:
            raise NotFound()
    found = next((item for item in show.episodes
                  if (item.guid == guid if guid is not None else item.id == episode_id)), None)
    if found is None:
        raise NotFound()
    if found.description is not None:
        return found
    root, _ = _read(show.channel)
    for item in root.getchildren():
        if item.tag == 'item':
            read = _episode(item, show.site if show.channel['itunes_id'] else '', True)
            if read is not None and read.id == found.id:
                return read
    raise NotFound()


def next_after(show, episode_id) -> Episode | None:
    """The one published after it (the feed is newest first)."""
    index = next((index for index, item in enumerate(show.episodes) if item.id == episode_id), 0)
    return show.episodes[index - 1] if index > 0 else None


# --- search ---------------------------------------------------------------------------------

def _catalog_link(query) -> dict | None:
    """The show or episode a link from Apple Podcasts or Spotify opens: {'show', 'episode'}."""
    named = apple_episode.parse(query)
    if named is not None:
        return {'show': 'i%d' % named.show_id, 'episode': 'apple-%d' % named.episode_id}
    show_id = apple_episode.show_id(query)
    if show_id is not None:
        return {'show': 'i%d' % show_id, 'episode': None}
    link = spotify.parse(query)
    described = spotify.describe(link)
    found = spotify.find(link, described) if described else None
    if found is None:
        return None
    episode_id = None
    if found.guid:
        episode_id = next((item.id for item in load('i%d' % found.show_id).episodes if item.guid == found.guid), None)
    return {'show': 'i%d' % found.show_id, 'episode': episode_id}


class Feed(NamedTuple):
    """A feed the catalog does not know. Whoever has its address may see what it is; its page opens once it is followed."""
    show: Show            # read from the feed; its key names nothing
    channel_id: int | None


def _feed_link(query, chat_id) -> tuple[dict | None, Feed | None]:
    """(what an RSS or iVoox link opens, else the feed to follow); (None, None): no podcast there."""
    url, named = query, ivoox.named(query)
    if named is not None:
        if named.show is None:
            return None, None
        url = ivoox.feed_url(named.show)
    if not _feeds.acquire(timeout=30):
        raise Unavailable()
    try:
        found = feed_link.find(url, named.show if named else None)
    finally:
        _feeds.release()
    key = 'c%d' % found.channel_id if found.itunes_id is None and found.channel_id else 'i%d' % (found.itunes_id or 0)
    if found.itunes_id or found.channel_id and chat_id and episode_subscribe.follows(chat_id, found.channel_id):
        guid = ivoox.episode_guid(found.root, named.episode) if named and named.episode else None
        episode_id = guid and next((item.id for item in load(key, chat_id).episodes if item.guid == guid), None)
        return {'show': key, 'episode': episode_id}, None
    if not found.title:
        return None, None
    return None, Feed(_parse('', {'itunes_id': None, 'rss_link': found.service_id}, found.root, {}), found.channel_id)


def by_link(query, chat_id=None) -> tuple[dict | None, Feed | None]:
    if spotify.parse(query) or apple_episode.show_id(query) is not None:
        return _catalog_link(query), None
    return _feed_link(query, chat_id)


def search(query, chat_id=None) -> dict:
    """{'open', 'feed', 'shows', 'episodes'}. Raises Unavailable, ValueError (too long)."""
    query = ' '.join(str(query).split())
    if not query:
        return {'open': None, 'shows': [], 'episodes': []}
    if re.match(r'https?://', query):
        opened, feed = by_link(query, chat_id)
        return {'open': opened, 'shows': [], 'episodes': [], 'feed': feed and {
            'title': feed.show.title, 'author': feed.show.author, 'image': feed.show.image}}
    if catalog.search_term_too_long(query):
        raise ValueError('too long')
    name = query.casefold()
    with _lock:
        kept = _searches.get(name)
        if kept and time.monotonic() - kept[0] < SEARCH_SECONDS:
            _searches.move_to_end(name)
            return kept[1]
    look = episode_search.look(query)
    try:
        listed = catalog.search(query)['results']
    except catalog.CatalogUnavailable:
        raise Unavailable()
    shows = [{**_card('i%d' % int(item['collectionId']), rich.plain(item.get('collectionName'), 300),
                      rich.plain(item.get('artistName'), 200),
                      _image(item.get('artworkUrl600') or item.get('artworkUrl100'))),
              'episodes': int(item.get('trackCount') or 0)}
             for item in listed if str(item.get('collectionId') or '').isdigit() and item.get('collectionName')]
    storage.remember_shows([{key: value for key, value in show.items() if key != 'episodes'} for show in shows])
    episodes = [{'show_key': 'i%d' % item['s'], 'episode': 'apple-%d' % item['e'], 'title': rich.plain(item['title'], 300),
                 'show_title': rich.plain(item['show'], 200)} for item in look.result()]
    covers = storage.known_shows({item['show_key'] for item in episodes})
    for item in episodes:
        item['image'] = covers.get(item['show_key'], {}).get('image', '')
    result = {'open': None, 'shows': shows, 'episodes': episodes}
    with _lock:
        _searches[name] = (time.monotonic(), result)
        while len(_searches) > CACHE_SEARCHES:
            _searches.popitem(last=False)
    return result


# --- lists --------------------------------------------------------------------------------------

def cards(keys, names=None) -> list[dict]:
    """Name, author and cover of these shows, in their order. What we have not seen is asked of Apple in one
    request; what it does not say has the name in `names` and no cover."""
    keys = list(dict.fromkeys(keys))
    known, now = storage.known_shows(keys), time.time()
    # a show changes its name and cover once in a while: one kept for a month is asked for again
    missing = [key for key in keys if key[0] == 'i' and now - known.get(key, {'updated_at': 0})['updated_at'] > CARD_SECONDS
               and now - _unlisted.get(key, 0) > DAY][:150]
    if missing:
        try:
            listed = catalog.lookup_many([key[1:] for key in missing])
            found = [_card('i%d' % int(item['collectionId']), rich.plain(item['collectionName'], 300),
                           rich.plain(item.get('artistName'), 200), _image(item.get('artworkUrl600')))
                     for item in listed if item.get('collectionId') and item.get('collectionName')]
            storage.remember_shows(found)
            known.update({item['show_key']: item for item in found})
            _unlisted.update({key: now for key in set(missing) - {item['show_key'] for item in found}})
        except Exception as e:
            logger.warn('web covers:', type(e).__name__)
    names = names or {}
    return [{key: value for key, value in (known.get(show) or _card(show, rich.plain(names.get(show, ''), 300), '', '')
                                           ).items() if key != 'updated_at'}
            for show in keys if show in known or names.get(show)]


@kept_for(SEARCH_SECONDS)
def popular(language) -> list[dict]:
    """The shows the bot's listeners follow most, this language's first (the welcome screen's rule)."""
    keys: list[str] = []
    for own in (True, False):
        for row in onboarding.popular_podcasts(language, own, POPULAR * 2):
            show = episode_subscribe.channel(channel_id=row['id'])
            if show and onboarding.readable(row['name'], language):
                keys.append('i%d' % show['itunes_id'])
    return cards(list(dict.fromkeys(keys))[:POPULAR])
