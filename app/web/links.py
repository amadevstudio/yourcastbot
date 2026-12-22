# -*- coding: utf-8 -*-
"""Links out of the web app: what a person shares (the bot opens it, app/service/record/share.py), and where an
episode's file really is."""
import threading
import time
from urllib.parse import urljoin

import requests

import config
from app.service.record.share import SHARE_MARK
from lib.net import public_only
from lib.tools.logger import logger

HOPS = 8
TIMEOUT = (3, 5)
SECONDS = 12  # all the hops together: a chain of slow hosts must not hold a thread of the server
AT_ONCE = 6
_asking = threading.BoundedSemaphore(AT_ONCE)


def _bot(parameter) -> str:
    return 'https://t.me/%s?start=%s' % (config.botName, parameter)


def show(item) -> str:
    kind = 'podcastItunes_%s' % item.channel['itunes_id'] if item.channel['itunes_id'] else 'podcast_%s' % item.channel['id']
    return _bot(kind)


def episode(item, episode_id) -> str:
    """Whoever opens it gets the episode in the chat at once, as from the bot's own Share."""
    kind = 'episodeItunes_%s' % item.channel['itunes_id'] if item.channel['itunes_id'] else 'episode_%s' % item.channel['id']
    return _bot('%s_%s_1_%s' % (kind, episode_id, SHARE_MARK))


def resolve(url, origin, agent='') -> dict | None:
    """{'url', 'size', 'readable'} of the file behind its redirects: two bytes are asked for and not read. Public
    addresses only, as every address a feed names (lib/net/public_only.py). `agent`: the listener's browser, for whom
    it is asked: some hosts (Acast) answer nobody else."""
    if not _asking.acquire(timeout=TIMEOUT[1]):
        return None
    until = time.monotonic() + SECONDS
    try:
        with public_only.session() as session:
            for _ in range(HOPS):
                if time.monotonic() > until:
                    return None
                with session.get(url, stream=True, allow_redirects=False, timeout=TIMEOUT,
                                 headers={'Origin': origin, 'Range': 'bytes=0-1',
                                          'User-Agent': agent[:300] or 'Mozilla/5.0'}) as answer:
                    if answer.is_redirect:
                        url = urljoin(url, answer.headers['Location'])
                        continue
                    if answer.status_code not in (200, 206) or not url.startswith('https://'):
                        return None
                    total = (answer.headers.get('Content-Range') or '').rpartition('/')[2] or answer.headers.get('Content-Length')
                    return {'url': url, 'size': int(total) if str(total).isdigit() else 0,
                            'readable': answer.headers.get('Access-Control-Allow-Origin') in ('*', origin)}
    except (requests.RequestException, ValueError, KeyError, OSError) as e:
        logger.warn('web file address:', type(e).__name__)
    finally:
        _asking.release()
    return None
