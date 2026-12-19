# -*- coding: utf-8 -*-
"""Feed text that is mostly unclosed tags is cleaned in linear time.

A description of 500 unclosed anchors took 7 s (the anchor regex grew with the cube of their
number); a run of '<' made the tag regex quadratic (audit 2026-12-18).

Run: python lib/markup/test_linear_markup.py
"""
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from lib.markup import cleaner, telegram_html  # noqa: E402


def main():
    for text in ('<a href="x">' * 20000, '<a href="' * 20000, '<' * 100000, '<a href="https://a/">x' * 20000):
        started = time.monotonic()
        telegram_html.protect_links(text)
        cleaner.html_regular.sub('', text)
        telegram_html.plain_text(text[:50000])
        took = time.monotonic() - started
        assert took < 3, '%r... took %.1f s' % (text[:20], took)
    print('ok  20k unclosed anchors, 100k "<": linear')
    text, links = telegram_html.protect_links(
        'see <a href="https://x.org/a?b=1&amp;c=2">the <b>site</b></a>, <a href=\'ftp://x\'>ftp</a>, '
        '<A HREF="https://y.org">Y</A> and <a href="https://z"></a>!')
    assert links == ['<a href="https://x.org/a?b=1&amp;c=2">the site</a>', '<a href="https://y.org">Y</a>'], links
    assert telegram_html.restore_links(text, links) == ('see <a href="https://x.org/a?b=1&amp;c=2">the site</a>, ftp, '
                                                         '<a href="https://y.org">Y</a> and !'), text
    print('ok  anchors read as before: http(s) kept, other schemes and empty ones plain text')


if __name__ == '__main__':
    main()
