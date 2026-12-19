# -*- coding: utf-8 -*-
"""The text a podcast is made from (app/service/studio/source.py): a page's article without its menus
and scripts; files by type (PDF in a process of its own, DOCX, EPUB, TXT in any encoding); a local
address refused, redirects and size capped, other content types not read; XML entities never
resolved; a zip bomb refused before it is unpacked; a broken PDF fails itself; too little text is
nothing to make, too much is cut at a paragraph.

Run from the repo root: python app/service/studio/test_source.py
"""
import http.server
import io
import os
import sys
import tempfile
import threading
import zipfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service.studio import source  # noqa: E402
from lib.net import public_only  # noqa: E402

PARAGRAPH = 'The quick brown fox jumps over the lazy dog near the quiet river bank today. ' * 3


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _reason(call):
    try:
        call()
    except source.Unreadable as e:
        return e.reason
    return None


ARTICLE = ('<html><head><title>Site title</title><meta property="og:title" content="The &amp; Article">'
           '<script>var secret = "SCRIPTTEXT";</script></head><body><nav>MENUITEM Home About</nav>'
           '<article><h1>Heading</h1>' + ''.join('<p>%s %d</p>' % (PARAGRAPH, i) for i in range(5)) +
           '<ul><li><p>nested once</p></li></ul></article><footer>FOOTERTEXT</footer></body></html>')


def _docx(xml, title=None):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('word/document.xml', xml)
        if title:
            archive.writestr('docProps/core.xml', '<cp:coreProperties xmlns:cp="x" xmlns:dc="http://purl.org/dc/elements/1.1/">'
                                                  '<dc:title>%s</dc:title></cp:coreProperties>' % title)
    return buffer.getvalue()


W_DOC = ('<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>%s'
         '</w:body></w:document>')


def _pdf(text):
    """A one-page PDF with `text` (Helvetica), xref offsets computed."""
    stream = b'BT /F1 11 Tf 40 800 Td 14 TL ' + b' '.join(b'(%s) Tj T*' % line.encode('latin-1')
                                                           for line in text) + b' ET'
    objects = [b'<< /Type /Catalog /Pages 2 0 R >>', b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
               b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R '
               b'/Resources << /Font << /F1 5 0 R >> >> >>',
               b'<< /Length %d >>\nstream\n' % len(stream) + stream + b'\nendstream',
               b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    out, offsets = bytearray(b'%PDF-1.4\n'), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b'%d 0 obj\n' % number + body + b'\nendobj\n'
    xref = len(out)
    out += b'xref\n0 %d\n0000000000 65535 f \n' % (len(objects) + 1)
    out += b''.join(b'%010d 00000 n \n' % offset for offset in offsets)
    out += b'trailer\n<< /Size %d /Root 1 0 R /Info << /Title (Fox notes) >> >>\nstartxref\n%d\n%%%%EOF\n' % (
        len(objects) + 1, xref)
    return bytes(out)


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/article':
            body, kind = ARTICLE.encode('utf-8'), 'text/html; charset=utf-8'
        elif self.path == '/image':
            body, kind = b'\x89PNG' + b'0' * 2000, 'image/png'
        elif self.path == '/huge':
            body, kind = b'<p>' + b'a' * (source.MAX_PAGE_BYTES + 10) + b'</p>', 'text/html'
        elif self.path.startswith('/loop'):
            self.send_response(302)
            self.send_header('Location', '/loop%d' % (len(self.path) + 1))
            self.end_headers()
            return
        elif self.path in ('/401', '/403', '/404', '/410', '/429', '/503'):
            self.send_response(int(self.path[1:]))
            self.end_headers()
            return
        else:
            body, kind = _pdf(['Fox line %d about the river and the dog' % i for i in range(40)]), 'application/pdf'
        self.send_response(200)
        self.send_header('Content-Type', kind)
        self.end_headers()
        self.wfile.write(body)


def html_cases():
    title, text = source.html_text(ARTICLE.encode('utf-8'))
    _assert(title == 'The & Article', "the title is og:title, entities decoded")
    _assert('Heading' in text and 'quick brown fox' in text, "the article's headings and paragraphs are read")
    _assert(not any(word in text for word in ('SCRIPTTEXT', 'MENUITEM', 'FOOTERTEXT')),
            "scripts, menus and footers are left out")
    _assert(text.count('nested once') == 1, "a paragraph inside a list item is read once")
    _assert(source.file_type('Report.PDF') == source.PDF and source.file_type('x', 'text/markdown') == source.TEXT
            and source.file_type('a.exe', 'application/octet-stream') is None, "file types by extension, then MIME")


def file_cases():
    russian = ('Это тестовый текст о подкастах и лисах. ' * 30).encode('cp1251')
    found = source.from_file(russian, 'notes.txt', 'text/plain')
    _assert('подкастах' in found.text and found.title == 'notes', "a TXT file in cp1251 is decoded, its name the title")
    _assert(_reason(lambda: source.from_file(b'short', 'a.txt')) == source.EMPTY, "too little text: nothing to make")
    long_text = '\n\n'.join(PARAGRAPH for _ in range(600)).encode()
    cut = source.from_file(long_text, 'long.md')
    _assert(cut.truncated and len(cut.text) <= source.MAX_CHARS and cut.text.endswith('today.'),
            "too much text is cut at a paragraph")
    _assert(_reason(lambda: source.from_file(b'x' * (source.MAX_FILE_BYTES + 1), 'big.txt')) == source.TOO_BIG,
            "a file over the limit is not read")

    doc = _docx(W_DOC % ''.join('<w:p><w:r><w:t>%s</w:t></w:r></w:p>' % PARAGRAPH for _ in range(4)), 'Doc title')
    found = source.from_file(doc, 'report.docx')
    _assert(found.title == 'Doc title' and found.text.count('quick brown fox') == 12, "DOCX: paragraphs and title")
    xxe = ('<?xml version="1.0"?><!DOCTYPE d [<!ENTITY x SYSTEM "file:///etc/passwd">]>' +
           W_DOC % ('<w:p><w:r><w:t>&x;%s</w:t></w:r></w:p>' % (PARAGRAPH * 4)))
    found = source.from_file(_docx(xxe), 'x.docx')
    _assert('root:' not in found.text, "an external entity is never resolved")
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('word/document.xml', b'\0' * (source.ZIP_MAX_TOTAL + 1))
    _assert(_reason(lambda: source.from_file(bomb.getvalue(), 'bomb.docx')) == source.TOO_BIG,
            "a zip bomb is refused before it is unpacked")
    _assert(_reason(lambda: source.from_file(b'PK not a zip', 'x.docx')) == source.BROKEN, "a broken DOCX: broken")

    epub = io.BytesIO()
    with zipfile.ZipFile(epub, 'w') as archive:
        archive.writestr('META-INF/container.xml', '<container><rootfiles><rootfile full-path="OEBPS/book.opf"/>'
                                                   '</rootfiles></container>')
        archive.writestr('OEBPS/book.opf', '<package xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata>'
                                           '<dc:title>Book</dc:title></metadata><manifest><item id="c1" href="c1.xhtml"/>'
                                           '</manifest><spine><itemref idref="c1"/></spine></package>')
        archive.writestr('OEBPS/c1.xhtml', '<html><body>' + '<p>%s</p>' % PARAGRAPH * 4 + '</body></html>')
    found = source.from_file(epub.getvalue(), 'book.epub')
    _assert(found.title == 'Book' and 'quick brown fox' in found.text, "EPUB: chapters in spine order, its title")

    many = io.BytesIO()
    count = source.ZIP_MAX_READS + 100
    with zipfile.ZipFile(many, 'w', zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('META-INF/container.xml', '<container><rootfiles><rootfile full-path="b.opf"/>'
                                                   '</rootfiles></container>')
        archive.writestr('b.opf', '<package><manifest>%s</manifest><spine>%s</spine></package>' % (
            ''.join('<item id="c%d" href="c%d.xhtml"/>' % (i, i) for i in range(count)),
            ''.join('<itemref idref="c%d"/>' % i for i in range(count))))
        for i in range(count):
            archive.writestr('c%d.xhtml' % i, '<html><body><!-- %s --></body></html>' % ('x' * 2000))
    parsed = []
    real_html_text = source.html_text
    source.html_text = lambda data, *args: parsed.append(1) or real_html_text(data, *args)
    try:
        _reason(lambda: source.from_file(many.getvalue(), 'many.epub'))
    finally:
        source.html_text = real_html_text
    _assert(len(parsed) <= source.ZIP_MAX_READS, "an EPUB of %d empty chapters is read %d entries at most (%d)"
            % (count, source.ZIP_MAX_READS, len(parsed)))

    found = source.from_file(_pdf(['Fox line %d about the river and the dog' % i for i in range(40)]), 'notes.pdf')
    _assert(found.title == 'Fox notes' and 'Fox line 39' in found.text, "PDF: read in a process of its own")
    _assert(_reason(lambda: source.from_file(b'%PDF-1.4 garbage' * 50, 'x.pdf')) == source.BROKEN,
            "a broken PDF fails itself")
    _assert(_reason(lambda: source.from_file(b'<html>' * 50, 'x.pdf')) == source.BROKEN, "not a PDF: broken")


def link_cases():
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = 'http://127.0.0.1:%d' % server.server_address[1]
    try:
        _assert(_reason(lambda: source.from_link(base + '/article')) == source.UNREACHABLE,
                "a local address is refused")
        public_only.allow_private(True)
        found = source.from_link(base + '/article')
        _assert(found.kind == 'link' and found.title == 'The & Article', "a page is read by its link")
        _assert(_reason(lambda: source.from_link(base + '/image')) == source.UNSUPPORTED, "an image is not read")
        _assert(_reason(lambda: source.from_link(base + '/huge')) == source.TOO_BIG, "a page over the limit is not read")
        _assert(_reason(lambda: source.from_link(base + '/loop')) == source.UNREACHABLE, "endless redirects stop")
        for status, reason in [(401, source.ACCESS_DENIED), (403, source.ACCESS_DENIED), (404, source.NOT_FOUND),
                               (410, source.NOT_FOUND), (429, source.RATE_LIMITED)]:
            _assert(_reason(lambda: source.from_link(f'{base}/{status}')) == reason,
                    f'a {status} has a specific reason')
        _assert(_reason(lambda: source.from_link(base + '/503')) == source.UNREACHABLE,
                "a server failure is unreachable")
        _assert('Fox line 3' in source.from_link(base + '/doc.pdf').text, "a link to a PDF is read as a PDF")
        _assert(_reason(lambda: source.from_link('ftp://example.com/x')) == source.UNSUPPORTED, "only http(s)")
        _assert(_reason(lambda: source.from_link('file:///etc/passwd')) == source.UNSUPPORTED, "never a local file")
    finally:
        public_only.allow_private(False)
        server.shutdown()


def main():
    with tempfile.TemporaryDirectory():
        html_cases()
        file_cases()
        link_cases()
    print("all studio source tests passed")


if __name__ == "__main__":
    main()
