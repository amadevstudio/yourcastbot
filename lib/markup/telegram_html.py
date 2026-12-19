"""Untrusted text inside Telegram messages: the one way in.

Feed titles, show names and descriptions are data, not markup. Reduce them
to plain text, measure and trim that text, then escape it on the way into
our own tags. Our tags stay balanced by construction, so nothing ever has to
close a foreign tag or slice a string that contains markup.

Every message, button and inline result takes feed text through here:
plain_text() for plain fields (buttons, audio title and performer, inline
result titles), text() between our tags, escape() for text that is already
plain (a Telegram channel title, a URL shown as text), href() for links.
Stored data (job payloads) keeps the raw feed text and is decoded once, when
shown. Only this module uses lib.markup.cleaner.
Lock: app/service/podcast/test_card.py.
"""
import bisect
import html
import re

from lib.markup.cleaner import html_cleaner, markdown_cleaner

# Percent-encoding keeps a feed URL inside href="...". Telegram decodes
# &lt &gt &amp &quot in attribute values even without ';', so a query like
# ?a=1&gt=2 would turn into ?a=1>=2: '&' goes in as &amp;.
_HREF_UNSAFE = {'"': '%22', '<': '%3C', '>': '%3E', ' ': '%20', '&': '&amp;'}


def plain_text(raw: str | None) -> str:
    """What the reader sees: tags and broken tag tails gone, entities decoded."""
    if raw is None:
        return ''
    return markdown_cleaner(html.unescape(html_cleaner(str(raw))))


def escape(text: str) -> str:
    return html.escape(text, quote=False)


def text(raw: str | None) -> str:
    """A feed field ready to sit between our tags."""
    return escape(plain_text(raw))


def href(url: str | None) -> str:
    """Escape a URL for href="...". Non-http(s) schemes (tg://, javascript:, data:) return ''."""
    cleaned = str(url or '').strip()
    if not re.match(r'https?://', cleaned, re.IGNORECASE):
        return ''
    return ''.join(_HREF_UNSAFE.get(ch, ch) for ch in cleaned)


def visible_length(markup: str) -> int:
    """Characters Telegram counts against the caption limit."""
    return len(plain_text(markup))


# An anchor is its opening tag and the first `</a>` after it. Found in two linear scans and a
# bisect: one regex over the whole anchor ((.*?) twice, DOTALL) took 7 s for 500 unclosed anchors
# in a feed's description and grew with the cube of their number.
_ANCHOR_OPEN = re.compile(r'<a\s[^<>]*?href\s*=\s*(?:"([^"]*)"|\'([^\']*)\')[^<>]*>', re.IGNORECASE)
_ANCHOR_CLOSE = re.compile(r'</a\s*>', re.IGNORECASE)
_LINK_OPEN, _LINK_CLOSE = '\ue000', '\ue001'
_LINK_TOKEN = re.compile(_LINK_OPEN + r'(\d+)' + _LINK_CLOSE)


def protect_links(raw: str) -> tuple[str, list[str]]:
    """For text that keeps its links (a rich message): every http(s) anchor of the feed becomes
    a token holding its visible text, so plain_text() and trimming cannot touch it.
    Returns the text and the finished '<a href>' tags; restore_links() puts them back
    into the escaped text. Other schemes and empty anchors stay plain text."""
    links: list[str] = []
    raw = str(raw)

    def take(raw_url, raw_label):
        url = html.unescape(raw_url).strip()
        label = escape(plain_text(raw_label).strip())
        if not re.match(r'https?://', url, re.IGNORECASE) or not label:
            return raw_label
        links.append('<a href="' + href(url) + '">' + label + '</a>')
        return _LINK_OPEN + str(len(links) - 1) + _LINK_CLOSE

    closes = [(m.start(), m.end()) for m in _ANCHOR_CLOSE.finditer(raw)]
    close_starts = [start for start, _ in closes]
    out, position = [], 0
    for opening in _ANCHOR_OPEN.finditer(raw):
        if opening.start() < position:
            continue  # inside an anchor already taken
        index = bisect.bisect_left(close_starts, opening.end())
        if index == len(closes):
            break  # no `</a>` after it: neither after any later one
        close_start, close_end = closes[index]
        url = opening.group(1) if opening.group(1) is not None else opening.group(2)
        out.append(raw[position:opening.start()])
        out.append(take(url, raw[opening.end():close_start]))
        position = close_end
    out.append(raw[position:])
    return ''.join(out), links


def restore_links(escaped: str, links: list[str]) -> str:
    """Tokens back to their anchors; a token cut by trimming is dropped."""
    escaped = _LINK_TOKEN.sub(lambda m: links[int(m.group(1))] if int(m.group(1)) < len(links) else '', escaped)
    return escaped.replace(_LINK_OPEN, '').replace(_LINK_CLOSE, '')
