# -*- coding: utf-8 -*-
"""Links out of the web app: what a person shares (the bot opens it, app/service/record/share.py), and where an
episode's file really is."""
import json
import threading
import time
from urllib.parse import urljoin

import requests
from telebot import apihelper

import config
from app.i18n.messages import get_message
from app.service.record.share import SHARE_MARK, SHOW_CHARS, TITLE_CHARS
from lib.markup import telegram_html
from lib.net import public_only
from lib.requests.url import is_web_url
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


def _cut(text, limit) -> str:
    text = telegram_html.plain_text(text or '').strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def message(item, record, language_code) -> dict:
    """What a Mini App shares, an episode or (`record` None) its show: the name, the cover, the button to the bot."""
    text = '🎧 <b>%s</b>' % telegram_html.escape(_cut(record.title if record else item.title, TITLE_CHARS))
    under = _cut(item.title if record else item.author, SHOW_CHARS)
    link, button = (episode(item, record.id), 'downloadEpisode') if record else (show(item), 'openThePodcast')
    image = (record.image if record else '') or item.image
    content = {'message_text': text + ('\n' + telegram_html.escape(under) if under else ''), 'parse_mode': 'HTML'}
    content['link_preview_options'] = {'url': image, 'prefer_small_media': True} if is_web_url(image) else {'is_disabled': True}
    return {'type': 'article', 'id': 'share', 'title': _cut(record.title if record else item.title, TITLE_CHARS),
            'input_message_content': content,
            'reply_markup': {'inline_keyboard': [[{'text': get_message(button, language_code), 'url': link}]]}}


def prepare(telegram_id, item, record, language_code) -> str | None:
    """The id Telegram's own share dialog takes (`shareMessage`): it folds the Mini App away while a chat is chosen and
    brings it back after, which no link does. None: not now, the page shares a link."""
    try:
        return apihelper._make_request(config.token, 'savePreparedInlineMessage', method='post', params={
            'user_id': telegram_id, 'result': json.dumps(message(item, record, language_code)),
            'allow_user_chats': True, 'allow_bot_chats': False, 'allow_group_chats': True, 'allow_channel_chats': True,
        })['id']
    except Exception as e:
        logger.warn('web share: no message', type(e).__name__, str(e)[:200])
        return None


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
