# -*- coding: utf-8 -*-
"""XML from someone else never reads a local file or the network, and a user's file has no DTD.

Run: python lib/markup/test_safe_xml.py
"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from lib.markup import safe_xml  # noqa: E402


def main():
    fd, secret = tempfile.mkstemp()
    os.write(fd, b'SECRET-LINE')
    os.close(fd)
    try:
        external = ('<?xml version="1.0"?><!DOCTYPE rss [<!ENTITY x SYSTEM "file://%s">]>'
                    '<rss><channel><title>&x;</title></channel></rss>' % secret).encode()
        try:
            root = safe_xml.feed(external)
            text = ''.join(root.itertext())
        except safe_xml.XMLSyntaxError:
            text = ''
        assert 'SECRET' not in text, 'a feed read a local file through an entity'
        print('ok  a feed\'s external entity reads no local file')

        inline = b'<!DOCTYPE rss [<!ENTITY nb "&#160;">]><rss><channel><title>a&nb;b</title></channel></rss>'
        assert safe_xml.feed(inline).findtext('channel/title') == 'a\xa0b'
        print('ok  an entity a feed defines inline still reads as before')

        laughs = ('<!DOCTYPE r [<!ENTITY a "aaaaaaaaaa">' + ''.join(
            '<!ENTITY %s "%s">' % (chr(98 + i), ('&%s;' % chr(97 + i)) * 10) for i in range(9))
            + ']><r>&j;</r>').encode()
        try:
            size = len(''.join(safe_xml.feed(laughs).itertext()))
        except safe_xml.XMLSyntaxError:
            size = 0
        assert size < 10 ** 7, 'billion laughs expanded to %d characters' % size
        print('ok  nested entities do not expand without bound')

        for data in (external, inline, '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE opml><opml/>'.encode('utf-16')):
            try:
                safe_xml.strict(data)
            except (safe_xml.HasDtd, safe_xml.XMLSyntaxError):
                continue
            raise AssertionError('a user file with a DTD was taken: %r' % data[:40])
        assert safe_xml.strict(b'<opml><body><outline xmlUrl="https://a/"/></body></opml>').tag == 'opml'
        print('ok  a user\'s file with a DTD is refused in any encoding, one without is read')
    finally:
        os.remove(secret)


if __name__ == '__main__':
    main()
