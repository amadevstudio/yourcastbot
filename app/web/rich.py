# -*- coding: utf-8 -*-
"""A feed's HTML as paragraphs of text and links: [[{'text', 'href'?}, ...], ...].

The page builds its own elements from it, so nothing a feed writes is ever markup there: no script, no
style, no image. Links are http(s) only. Lock: python app/web/test_web.py
"""
import re

from lxml import html as lxml_html

MAX_CHARS = 60_000
_BLOCKS = {'p', 'div', 'br', 'li', 'ul', 'ol', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'blockquote', 'tr', 'table',
           'section', 'article', 'hr', 'pre'}
_HIDDEN = {'script', 'style', 'head', 'title', 'template', 'noscript', 'iframe', 'svg', 'object'}
_TAG = re.compile(r'<[a-zA-Z/!]')
_URL = re.compile(r'https?://[^\s<>"\')\]]+')


def _linkified(text) -> list[dict]:
    spans, at = [], 0
    for match in _URL.finditer(text):
        url = match.group(0).rstrip('.,;:!?')
        if match.start() > at:
            spans.append({'text': text[at:match.start()]})
        spans.append({'text': url, 'href': url})
        at = match.start() + len(url)
    if at < len(text):
        spans.append({'text': text[at:]})
    return spans


def paragraphs(source) -> list[list[dict]]:
    source = str(source or '')[:MAX_CHARS].replace('\x00', '')
    if source.strip() in ('', 'None'):
        return []
    result: list[list[dict]] = [[]]

    def add(text, href, keep_lines):
        for index, line in enumerate(text.split('\n') if keep_lines else [text]):
            if index:
                result.append([])
            line = re.sub(r'\s+', ' ', line)
            if line and (line != ' ' or result[-1]):
                result[-1].extend([{'text': line, 'href': href}] if href else _linkified(line))

    if not _TAG.search(source):
        import html
        add(html.unescape(source), None, True)
    else:
        try:
            root = lxml_html.fromstring('<div>%s</div>' % source)
        except Exception:  # lxml refuses some control characters: the text without its tags
            add(re.sub(r'<[^>]*>', ' ', source), None, True)
            root = None
        # an explicit stack: a feed nests as deep as it likes
        stack = [('open', root, None)] if root is not None else []
        while stack:
            step, node, href = stack.pop()
            if step == 'text':
                add(node, href, False)
                continue
            if step == 'break':
                result.append([])
                continue
            tag = node.tag if isinstance(node.tag, str) else ''
            if not tag or tag in _HIDDEN:
                continue
            link = href
            if tag == 'a':
                target = str(node.get('href') or '').strip()
                link = target if re.match(r'https?://[^\s]+$', target) else None
            todo = [('break', None, None)] if tag in _BLOCKS else []
            if node.text:
                todo.append(('text', node.text, link))
            for child in node:
                todo.append(('open', child, link))
                if child.tail:
                    todo.append(('text', child.tail, link))
            if tag in _BLOCKS and tag != 'br':
                todo.append(('break', None, None))
            stack.extend(reversed(todo))

    cleaned = []
    for paragraph in result:
        if paragraph:
            paragraph[0] = {**paragraph[0], 'text': paragraph[0]['text'].lstrip()}
            paragraph[-1] = {**paragraph[-1], 'text': paragraph[-1]['text'].rstrip()}
        paragraph = [span for span in paragraph if span['text']]
        if paragraph:
            cleaned.append(paragraph)
    return cleaned


def plain(source, limit) -> str:
    """One line of it for a list."""
    text = ' '.join(''.join(span['text'] for span in paragraph) for paragraph in paragraphs(str(source or '')[:4000]))
    return text if len(text) <= limit else text[:limit].rsplit(' ', 1)[0].rstrip(' ,.;:-') + '…'
