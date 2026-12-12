"""Evidence about the audio selected for one RSS item. No I/O or shared state."""
import re
from typing import NamedTuple
from urllib.parse import urlsplit

from lib.requests.url import normalize_url

_MEDIA = '{http://search.yahoo.com/mrss/}'
_IVO_HOSTS = {'www.ivoox.com', 'ivoox.com'}
_CDN = re.compile(r'(?:audio|podcastcdn-[0-9]+)\.ivoox\.com')
_FILE = re.compile(r'/[^/]*_mf_([0-9]+)_feed_[0-9]+\.mp3')
_PREVIEW = re.compile(r'preview-[0-9]+_[^/]+-ivoox([0-9]+)\.mp3')
_PAGE = re.compile(r'https://([a-z0-9.-]+)(/[A-Za-z0-9_./~-]+)')
_AUDIO_PATH = re.compile(r'\.(?:mp3|m4a|aac|ogg|mp4|wav|opus|xml|rss)/?$', re.I)


def _https(url):
    try:
        parts = urlsplit(url)
        if parts.scheme == 'https' and parts.hostname and parts.netloc.lower() == parts.hostname:
            return parts.hostname, parts.path
    except (ValueError, TypeError, AttributeError):
        pass
    return '', ''


def _ivoox_id(url):
    host, path = _https(url)
    match = _FILE.fullmatch(path) if host in _IVO_HOSTS else None
    return match[1] if match else None


def _page(link, enclosure, show):
    # No credentials, ports, query tokens or signed enclosure links in job data or buttons.
    match = _PAGE.fullmatch(link) if len(link) <= 400 else None
    if not match:
        return None
    host, path = match.groups()
    if host in _IVO_HOSTS or _ivoox_id(enclosure):
        episode = re.fullmatch(r'/[^/]*_rf_([0-9]+)_1\.html', path)
        return link if host in _IVO_HOSTS and episode and episode[1] == _ivoox_id(enclosure) else None
    if (host == _https(show)[0] and re.fullmatch(r'[a-z0-9.-]+\.[a-z]{2,}', host)
            and not host.endswith(('.local', '.internal', '.localhost')) and '..' not in link
            and path.strip('/') and not _AUDIO_PATH.search(path) and link.rstrip('/') != show.rstrip('/')
            and _https(enclosure) != (host, path)):
        return link
    return None


def item_media(children, enclosure, show=''):
    """Only explicit Media RSS evidence for this exact enclosure, not another rendition."""
    expressions = set()
    page = None
    for node in children:
        if node.tag == 'link':
            page = _page((node.text or '').strip(), enclosure, show)
        if node.tag not in (_MEDIA + 'group', _MEDIA + 'content'):
            continue
        for media in ([node] if node.tag == _MEDIA + 'content' else node):
            if media.tag != _MEDIA + 'content':
                continue
            url = media.get('url')
            if url and enclosure and normalize_url(url) == enclosure:
                expressions.add(media.get('expression', 'full'))
    return {'sample': expressions == {'sample'}, 'page': page}


class Notice(NamedTuple):
    kind: str
    page: str | None
    actual: int | None
    declared: int | None


class MediaEvidence:
    """One per delivery, not per recipient. Never retain a redirect URL or infer a paywall."""
    def __init__(self, enclosure, media, declared):
        self.episode = _ivoox_id(enclosure)
        self.preview = False
        self.sample = (media or {}).get('sample') is True
        self.page = (media or {}).get('page')
        self.declared = declared

    def observe(self, url):
        host, path = _https(url)
        match = _PREVIEW.fullmatch(path.rsplit('/', 1)[-1]) if _CDN.fullmatch(host) else None
        self.preview = bool(match and self.episode == match[1])

    def notice(self, actual=None):
        # A local discrepancy is not proof of an intentional cut. Ignore small changes
        # (ads, rounding) and conflicts where today's player already matches the feed.
        declared = self.declared
        measured = (isinstance(actual, int) and isinstance(declared, int)
                    and 0 < actual < 2 ** 31 and 0 < declared < 2 ** 31)
        short = measured and declared - actual >= 120 and actual * 4 <= declared * 3
        if self.sample or (self.preview and (not measured or short)):
            return Notice('sample', self.page, actual if short else None, declared if short else None)
        if short:
            return Notice('short', self.page, actual, declared)
        return None
