# -*- coding: utf-8 -*-
"""Share an episode: Telegram's share sheet with a link that sends it to whoever taps.

The link is the one inline search already gives (`?start=episode_<channel>_<hash>_<number>`,
welcomeModule.action_processing) with a mark that says it came from here: a newcomer's `source` is `share`,
and `episode_opened_by_link {shared}` counts every opening. No id of the one who shares is in it.
Lock: python app/service/record/test_share.py
"""
from hashlib import sha256
from urllib.parse import quote

from app.i18n.messages import get_message
from config import botName, maxPodcastDateCallDataHexLen
from lib.markup import telegram_html
from lib.tools.logger import logger

SHARE_MARK = 's'
START_CHARS = 64  # Telegram's limit for a /start parameter
TITLE_CHARS, SHOW_CHARS = 120, 60  # a percent-encoded letter is up to 12 characters of the button's URL


def start_parameter(podcast_info) -> str | None:
    """None for an episode a link cannot name: a feed that is not in the database or the catalog."""
    unique = podcast_info.get('recordUniqId')
    if not unique:
        return None
    if str(podcast_info.get('id') or '').isdigit():
        show = 'episode_%s' % podcast_info['id']
    elif podcast_info.get('service_name') == 'itunes' and str(podcast_info.get('service_id') or '').isdigit():
        show = 'episodeItunes_%s' % podcast_info['service_id']
    else:
        return None
    # the number is where the search in the feed starts: from the top, positions only grow
    parameter = '%s_%s_1_%s' % (
        show, sha256(unique.encode('utf-8')).hexdigest()[:maxPodcastDateCallDataHexLen], SHARE_MARK)
    return parameter if len(parameter) <= START_CHARS else None


def _cut(text, limit) -> str:
    text = telegram_html.plain_text(text or '').strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def share_url(podcast_info, language_code) -> str | None:
    """The share sheet's link for a button; None when there is none. Never fails a delivery."""
    try:
        parameter = start_parameter(podcast_info)
        if parameter is None:
            return None
        text = get_message('shareEpisodeText', language_code).format(
            title=_cut(podcast_info.get('title'), TITLE_CHARS), show=_cut(podcast_info.get('chName'), SHOW_CHARS))
        return 'https://t.me/share/url?url=%s&text=%s' % (
            quote('https://t.me/%s?start=%s' % (botName, parameter), safe=''), quote(text, safe=''))
    except Exception as e:
        logger.warn("share link:", type(e).__name__)
        return None
