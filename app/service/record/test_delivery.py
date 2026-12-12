# -*- coding: utf-8 -*-
"""Delivery policy by file size and podcast source. No network, no Telegram.

Run from the repo root: python app/service/record/test_delivery.py
"""
import ast
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service.record.delivery import Upload, fetch_by_url_first, may_download, upload_order  # noqa: E402
from lib.telegram import limits  # noqa: E402


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


def _check_media():
    from xml.etree import ElementTree
    from app.service.record.media import MediaEvidence, item_media

    url = 'https://cdn.example/ep.mp3?edition=2'
    def read(elements, page='https://show.example/episode/first'):
        item = ElementTree.fromstring(
            '<item xmlns:m="http://search.yahoo.com/mrss/"><link>' + page + '</link>'
            '<enclosure url="' + url + '"/>' + elements + '</item>')
        return item_media(item, url, 'https://show.example/')

    sample = '<m:content url="' + url + '" expression="sample"/>'
    info = read('<m:group>' + sample + '</m:group>')
    _assert_eq(info, {'page': 'https://show.example/episode/first', 'sample': True}, 'exact Media RSS sample')
    for bad in [sample.replace('edition=2', 'edition=1'), sample.replace('m:content', 'content'),
                sample + sample.replace('sample', 'full'), '<m:content expression="sample"/>']:
        assert not read(bad)['sample']
    for page in ['javascript:evil', 'https://show.example/123?token=secret', 'https://user@show.example/path',
                 'https://other.example/episode', 'https://show.example/ep.mp3', 'https://show.example/']:
        assert not read(sample, page)['page'], page
    assert MediaEvidence(url, info, 3600).notice().kind == 'sample'
    media = MediaEvidence(url, read(''), 3600)
    assert media.notice() is None
    assert media.notice(3340) is None
    assert media.notice(0) is None
    assert media.notice(180).kind == 'short'
    assert MediaEvidence(url, read(''), 100).notice(70) is None

    enclosure = 'https://www.ivoox.com/story_mf_123_feed_1.mp3?d=123'
    item = ElementTree.fromstring('<item><link>https://www.ivoox.com/story_rf_123_1.html</link></item>')
    feed = item_media(item, enclosure)
    assert feed['page'] == item[0].text
    assert not item_media(item, enclosure.replace('_123_', '_124_'))['page']
    cdn = 'https://audio.ivoox.com/audio/0/1/preview-1234567890_story-ivoox123.mp3?token=no'
    for final in [cdn, cdn.replace('audio.', 'podcastcdn-19.')]:
        media = MediaEvidence(enclosure, feed, 3600)
        media.observe(final)
        assert media.notice().kind == 'sample'
        assert media.notice(3599) is None
        assert 'token' not in repr(media.notice(300))
    for final in [cdn.replace('audio.', 'evil.'), cdn.replace('.com/', '.com.bad/'),
                  cdn.replace('123.mp3', '987.mp3'), cdn.replace('https:', 'http:'),
                  cdn.replace('preview-', 'episode-preview-'), cdn.replace('audio.', 'person@audio.')]:
        media = MediaEvidence(enclosure, feed, 3600)
        media.observe(final)
        assert media.notice() is None, final
    media = MediaEvidence(enclosure, feed, 3600)
    media.observe('https://audio.ivoox.com/spot-show-ivoox222.mp3')
    assert media.notice() is None and media.notice(83).kind == 'short'
    print('ok  source checks, no promo guesses, no weak markers, no duration-only preview')


def main():
    _check_media()
    _assert_eq(fetch_by_url_first(12), True, "12 MB: Telegram fetches the URL")
    _assert_eq(fetch_by_url_first(limits.URL_FETCH_MB), True, "exactly the URL limit still fetches")
    _assert_eq(fetch_by_url_first(20.9), False, "just over 20 MB: we download")

    _assert_eq(upload_order(12), (Upload.BOT_API, Upload.AGENT), "small: Bot API, agent as fallback")
    _assert_eq(upload_order(limits.BOT_UPLOAD_MB), (Upload.BOT_API, Upload.AGENT), "50 MB still Bot API")
    _assert_eq(upload_order(389), (Upload.AGENT, Upload.BOT_API), "389 MB: agent, then its file_id")
    _assert_eq(upload_order(limits.MTPROTO_UPLOAD_MB), (Upload.AGENT, Upload.BOT_API), "2 GB: agent")
    _assert_eq(upload_order(2100), (), "over 2 GB: nothing can take it")

    _assert_eq(may_download(itunes_listed=True, trust_rss_podcasts=False), True, "iTunes-listed: download")
    _assert_eq(may_download(itunes_listed=False, trust_rss_podcasts=False), False, "RSS-only: not by default")
    _assert_eq(may_download(itunes_listed=False, trust_rss_podcasts=True), True, "RSS-only: flag on")

    # Every podcast_info that reaches Sender says where the podcast came from.
    # Without the key a listed podcast silently falls back to RSS-only rules.
    for rel in ("app/jobs/podcastsUpdater.py", "app/controller/builders/recsModule.py"):
        tree = ast.parse(open(os.path.join(_ROOT, rel), encoding="utf-8").read())
        literals = [node for node in ast.walk(tree) if isinstance(node, ast.Dict)
                    and any(isinstance(k, ast.Constant) and k.value == 'recordUniqId' for k in node.keys)
                    and any(isinstance(k, ast.Constant) and k.value == 'service_name' for k in node.keys)]
        _assert_eq(bool(literals), True, "%s builds podcast_info" % rel)
        for node in literals:
            keys = {k.value for k in node.keys if isinstance(k, ast.Constant)}
            _assert_eq('itunes_listed' in keys, True, "%s podcast_info line %d has itunes_listed" % (rel, node.lineno))

    print("all delivery policy checks passed")


if __name__ == "__main__":
    main()
