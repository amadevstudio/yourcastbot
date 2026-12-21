# -*- coding: utf-8 -*-
"""Share under an episode: a link that /start reads as that episode, within Telegram's 64 characters, feed
text encoded, nobody's id in it; no button for an episode a link cannot name.

Run: python app/service/record/test_share.py
"""
import os
import sys
from hashlib import sha256
from urllib.parse import parse_qs, urlsplit

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service.record import share  # noqa: E402
from config import maxPodcastDateCallDataHexLen  # noqa: E402

EPISODE = {'id': 21, 'service_name': 'itunes', 'service_id': 160904630, 'recordUniqId': 'guid&1',
           'title': 'Rock &amp; <b>Roll</b> ' + 'я' * 300, 'chName': 'Show & Co'}


def _assert(condition, label):
    if not condition:
        raise AssertionError(label)
    print("ok ", label)


def main():
    digest = sha256(b'guid&1').hexdigest()[:maxPodcastDateCallDataHexLen]
    _assert(share.start_parameter(EPISODE) == 'episode_21_%s_1_s' % digest, "a podcast of ours by its id")
    _assert(share.start_parameter({**EPISODE, 'id': None}) == 'episodeItunes_160904630_%s_1_s' % digest,
            "a podcast from the catalog by its Apple id")
    _assert(share.start_parameter({**EPISODE, 'id': None, 'service_name': 'rss', 'service_id': 'https://x'}) is None
            and share.start_parameter({**EPISODE, 'recordUniqId': ''}) is None, "an episode no link can name: none")
    _assert(len(share.start_parameter({**EPISODE, 'id': 10 ** 12})) <= 64, "within a /start parameter")
    url = share.share_url(EPISODE, 'ru')
    asked = parse_qs(urlsplit(url).query)
    _assert(url.startswith('https://t.me/share/url?') and asked['url'][0].endswith('?start=episode_21_%s_1_s' % digest),
            "the share sheet with the episode's link")
    _assert('Rock & Roll' in asked['text'][0] and '<b>' not in asked['text'][0] and 'Show & Co' in asked['text'][0],
            "the title and the show as plain text")
    _assert(len(url) < 2048, "a long title is cut: the button's URL stays short")
    _assert(share.share_url({}, 'en') is None and share.share_url({**EPISODE, 'title': None}, 'xx') is not None,
            "never an exception")


if __name__ == "__main__":
    main()
