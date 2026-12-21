# -*- coding: utf-8 -*-
"""A link from Spotify: which podcast (and episode) of the open catalog it is.

Spotify gives no audio and no feed, but almost every podcast there is also in Apple's directory with the same
names: they come from the same RSS. The page Spotify embeds in other sites
(`open.spotify.com/embed/show|episode/<id>`, no key) says the show and the episode by name; the show is then
the catalog's one with exactly that name, the episode the one of that show with exactly that title. Nothing is
guessed: two shows of one name are told apart by the episode, and what is still unclear is a search by the
name (searchModule.open_link). The page is Spotify's own format, not an API: a change is None, never an
exception. Music, playlists and audiobooks are no podcasts: `parse` does not know them.
Lock: python app/service/podcast/test_spotify.py
"""
import json
import re
import unicodedata
from typing import NamedTuple, Optional

from app.service.podcast import catalog
from lib.net import bounded, public_only
from lib.tools.logger import logger

LINK = re.compile(r'https?://open\.spotify\.com/(?:intl-[a-z-]+/)?(?:embed/)?(show|episode)/([A-Za-z0-9]{22})\b')
PAGE = 'https://open.spotify.com/embed/%s/%s'
PAGE_DATA = re.compile(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)
PAGE_BYTES = 2 * 1024 * 1024
TIMEOUT = (5, 8)  # in the incoming worker: the person waits
SAME_NAME = 3  # shows of one name asked for their episodes, at most


class Link(NamedTuple):
    kind: str  # 'show' or 'episode'
    id: str


class Named(NamedTuple):
    show: str
    episode: str  # of a show's link: its newest one, which tells shows of one name apart


class Found(NamedTuple):
    show_id: int
    guid: Optional[str]  # the episode asked for; None for a show's link or an episode the catalog lacks


def parse(text) -> Optional[Link]:
    found = LINK.search(str(text or ''))
    return Link(found.group(1), found.group(2)) if found else None


def same(one, other) -> bool:
    """The same name, whatever its case, spaces and punctuation."""
    def plain(text):
        return ''.join(c for c in unicodedata.normalize('NFKC', str(text or '')).casefold() if c.isalnum())
    return bool(plain(one)) and plain(one) == plain(other)


def from_page(html: str) -> Optional[Named]:
    found = PAGE_DATA.search(html or '')
    if not found:
        return None
    node = json.loads(found.group(1))
    for key in ('props', 'pageProps', 'state', 'data', 'entity'):
        node = node.get(key) if isinstance(node, dict) else None
    if not isinstance(node, dict):
        return None
    if node.get('type') == 'show':
        show, episode = node.get('name') or node.get('title'), ''
    else:  # an episode, and a show's page too: its newest episode with the show under it
        show, episode = node.get('subtitle'), node.get('title') or node.get('name')
    return Named(str(show).strip(), str(episode or '').strip()) if show else None


def describe(link: Link, session=None) -> Optional[Named]:
    """The names behind a link, or None (no answer, another page)."""
    try:
        response = (session or public_only.session()).get(
            PAGE % (link.kind, link.id), timeout=TIMEOUT, stream=True, headers={'User-Agent': 'Mozilla/5.0'})
        response.raise_for_status()
        return from_page(bounded.read_capped(response, PAGE_BYTES).content.decode('utf-8', 'replace'))
    except Exception as e:
        logger.warn("spotify page:", link.kind, link.id, type(e).__name__)
        return None


def _episode_of(show_id, title, get) -> Optional[str]:
    """The guid of the show's episode with that title: among its newest 200, else by search."""
    if not title:
        return None
    for ask in (lambda: catalog.episodes(show_id, get), lambda: catalog.search_episodes(title[:200], get=get)):
        try:
            items = ask()
        except Exception as e:
            logger.warn("spotify episode:", show_id, type(e).__name__)
            continue
        for item in items:
            if (str(item.get('collectionId')) == str(show_id) and item.get('episodeGuid')
                    and same(item.get('trackName'), title)):
                return str(item['episodeGuid']).strip()
    return None


def find(link: Link, named: Named, get=None) -> Optional[Found]:
    """The catalog's show (and episode) with these names; None when it is not clear which."""
    try:
        results = catalog.search(named.show[:catalog.MAX_SEARCH_CHARS // 2], get)['results']
    except Exception as e:
        logger.warn("spotify show:", type(e).__name__)
        return None
    shows = [item['collectionId'] for item in results if same(item.get('collectionName'), named.show)]
    if not shows:
        return None
    if len(shows) == 1:
        guid = _episode_of(shows[0], named.episode, get) if link.kind == 'episode' else None
        return Found(int(shows[0]), guid)
    for show_id in shows[:SAME_NAME]:
        guid = _episode_of(show_id, named.episode, get)
        if guid is not None:
            return Found(int(show_id), guid if link.kind == 'episode' else None)
    return None
