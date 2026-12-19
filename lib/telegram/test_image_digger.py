# -*- coding: utf-8 -*-
"""A cover is a web address or the placeholder shipped in static/, never a local path a feed names.

A feed's `<image><url>/home/.../constants.py</url>` reached `image_digger`, which read any file
that existed and sent it to Telegram (audit 2026-12-18).

Run: python lib/telegram/test_image_digger.py
"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from lib.requests.url import is_web_url  # noqa: E402


def main():
    for url in ('https://a.org/c.jpg', 'HTTP://a.org/c.jpg', ' https://x/y '):
        assert is_web_url(url), url
    for url in ('/etc/passwd', 'file:///etc/passwd', 'static/no_podcast_cover.png', '', None, 'ftp://a/b', 'data:x'):
        assert not is_web_url(url), url
    print('ok  only http(s) is a web address')
    try:
        from lib.telegram.general import message_master
    except ImportError as e:
        print('skip  image_digger: %s' % e)
        return
    fd, secret = tempfile.mkstemp(suffix='.png')
    os.write(fd, b'SECRET')
    os.close(fd)
    try:
        assert message_master.image_digger({'image': secret}) == secret, 'a local file outside static/ was read'
        placeholder = os.path.join(_ROOT, 'static', 'no_podcast_cover.png')
        name, data = message_master.image_digger({'image': placeholder})
        assert name == 'no_podcast_cover.png' and data
        sneaky = os.path.join(_ROOT, 'static', '..', 'constants.py')
        assert message_master.image_digger({'image': sneaky}) == sneaky, 'a path out of static/ was read'
        assert message_master.image_digger({'image': 'https://a.org/c.jpg'}) == 'https://a.org/c.jpg'
    finally:
        os.remove(secret)
    print('ok  only the placeholder in static/ is read from disk; other paths and URLs go as they are')


if __name__ == '__main__':
    main()
