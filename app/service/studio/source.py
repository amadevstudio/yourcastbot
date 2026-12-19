"""The text a podcast is made from: a web page by its link, or a file sent to the bot.

Everything here is user data from the open internet, so every reader has a limit:

- A GitHub repository (or a folder of it) is walked file by file through GitHub's API (github.py);
  a link to one file there is its raw text.
- A link: http(s) only, fetched through lib/net/public_only (a local service or a cloud's metadata
  address is refused on the connected socket, every redirect included; no proxy from the
  environment), at most MAX_REDIRECTS hops, PAGE_DEADLINE seconds in all and MAX_PAGE_BYTES. An HTML
  page, plain text or a PDF; anything else is not read.
- A file: at most MAX_FILE_BYTES. A PDF is parsed in a process of its own with limits on memory and
  CPU (pdf_text.py: a crafted file loops or eats memory there, not in the bot). DOCX and EPUB are zip
  archives: their entries' sizes are checked before anything is unpacked (a zip bomb is refused), and
  their XML is parsed without entities, DTDs or the network.
- The text: whitespace collapsed, at most MAX_CHARS (cut at a paragraph, `truncated`); under
  MIN_CHARS there is nothing to make a podcast of.

Titles are data too: plain text here (entities decoded), they reach a message only escaped
(telegram_html.escape: never plain_text, which would read "<b>" in a title as markup).
Lock: python app/service/studio/test_source.py
"""
import io
import json
import os
import posixpath
import re
import subprocess
import sys
import time
import zipfile
from typing import NamedTuple
from urllib.parse import urlsplit

from requests.exceptions import Timeout

MAX_PAGE_BYTES = 3 * 1024 * 1024
MAX_FILE_BYTES = 15 * 1024 * 1024
MAX_REDIRECTS = 5
PAGE_TIMEOUT = (5, 10)
PAGE_DEADLINE = 20
MAX_CHARS = 100_000
MIN_CHARS = 600
# zip archives (DOCX, EPUB): what may be unpacked
ZIP_MAX_READS = 400  # entries read from one archive: an EPUB's chapters, a DOCX's two parts
ZIP_MAX_TOTAL = 60 * 1024 * 1024
ZIP_MAX_ENTRIES = 3000
ZIP_MAX_RATIO = 150
# one XML or XHTML entry parsed: a tree takes several times its size, and the server has ~600 MB free
ZIP_MAX_ENTRY = 20 * 1024 * 1024
# the PDF process
PDF_MEMORY_BYTES = 384 * 1024 * 1024
PDF_CPU_SECONDS = 30
PDF_TIMEOUT = 45
USER_AGENT = 'Mozilla/5.0 (compatible; YourcastBot/1.0; +https://t.me/yourcastbot)'

PDF, DOCX, EPUB, TEXT, HTML = 'pdf', 'docx', 'epub', 'text', 'html'
EXTENSIONS = {'.pdf': PDF, '.docx': DOCX, '.epub': EPUB, '.txt': TEXT, '.md': TEXT, '.markdown': TEXT,
              '.html': HTML, '.htm': HTML}
MIME_TYPES = {'application/pdf': PDF, 'application/epub+zip': EPUB, 'text/plain': TEXT, 'text/markdown': TEXT,
              'text/html': HTML, 'application/xhtml+xml': HTML,
              'application/vnd.openxmlformats-officedocument.wordprocessingml.document': DOCX}
# Unreadable.reason: what the user hears
EMPTY, TOO_BIG, UNSUPPORTED, UNREACHABLE, BROKEN, ENCRYPTED = (
    'empty', 'too_big', 'unsupported', 'unreachable', 'broken', 'encrypted')
ACCESS_DENIED, NOT_FOUND, TIMED_OUT, RATE_LIMITED = (
    'access_denied', 'not_found', 'timed_out', 'rate_limited')
HTTP_REASONS = {401: ACCESS_DENIED, 403: ACCESS_DENIED, 404: NOT_FOUND, 410: NOT_FOUND, 429: RATE_LIMITED}


class Source(NamedTuple):
    kind: str  # 'link' or 'file'
    origin: str  # the URL, or the file's name
    title: str
    text: str
    truncated: bool = False

    @property
    def words(self) -> int:
        return len(self.text.split())


class Unreadable(Exception):
    def __init__(self, reason, detail=''):
        super().__init__('%s %s' % (reason, detail))
        self.reason = reason


def file_type(name, mime=None) -> str | None:
    """What a file sent to the bot is (PDF, DOCX, EPUB, TEXT, HTML), or None: not read."""
    extension = os.path.splitext(str(name or '').lower())[1]
    if extension in EXTENSIONS:
        return EXTENSIONS[extension]
    return MIME_TYPES.get(str(mime or '').split(';')[0].strip().lower())


def clean_text(text) -> str:
    """Spaces collapsed, paragraphs kept, no control characters."""
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', ' ', str(text or '')).replace('\r', '\n')
    paragraphs = (' '.join(part.split()) for part in re.split(r'\n\s*\n', text))
    return '\n\n'.join(part for part in paragraphs if part)


def _paragraph_text(text) -> str:
    """A text whose single line breaks are its paragraphs (a PDF's lines, a TXT file's) cleaned."""
    text = re.sub(r'[ \t]*\n[ \t]*', '\n', str(text or ''))
    text = re.sub(r'-\n(?=[a-zа-яё])', '', text)  # a word cut at a line's end
    text = re.sub(r'(?<![.!?:;"»”)\n])\n(?!\n)', ' ', text)  # a line that does not end a sentence goes on
    return clean_text(text)


def _source(kind, origin, title, text) -> Source:
    text = clean_text(text)
    if len(text) < MIN_CHARS:
        raise Unreadable(EMPTY, '%d chars' % len(text))
    truncated = len(text) > MAX_CHARS
    if truncated:
        cut = text.rfind('\n\n', 0, MAX_CHARS)
        text = text[:cut if cut > MAX_CHARS // 2 else MAX_CHARS]
    title = ' '.join(str(title or '').split())[:300]
    return Source(kind, origin, title or origin, text, truncated)


def _decode(data, charset=None) -> str:
    if charset:
        try:
            return data.decode(charset)
        except (LookupError, UnicodeDecodeError):
            pass
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError:
        pass
    try:
        from charset_normalizer import from_bytes
        best = from_bytes(data[:200_000]).best()
        if best is not None:
            return data.decode(best.encoding, errors='replace')
    except Exception:
        pass
    return data.decode('utf-8', errors='replace')


# --- HTML ---

_DROP = ('script', 'style', 'noscript', 'nav', 'header', 'footer', 'aside', 'form', 'svg', 'iframe', 'button',
         'select', 'template', 'menu', 'dialog', 'canvas', 'video', 'audio', 'object', 'embed')
_BLOCKS = ('h1', 'h2', 'h3', 'h4', 'p', 'li', 'blockquote', 'pre', 'dd', 'figcaption')


def html_text(data, charset=None) -> tuple[str, str]:
    """(title, text) of an HTML page: its article (else main, else body), headings and paragraphs."""
    from lxml import etree, html as lxml_html
    if isinstance(data, bytes):
        data = _decode(data, charset)
    data = re.sub(r'^\s*<\?xml[^>]*\?>', '', data)  # lxml refuses a str with an encoding declaration
    parser = lxml_html.HTMLParser(remove_comments=True, remove_pis=True, no_network=True)
    try:
        doc = lxml_html.document_fromstring(data, parser=parser)
    except (etree.ParserError, ValueError):
        raise Unreadable(EMPTY, 'no document')
    title = ''
    for xpath in ('//meta[@property="og:title"]/@content', '//title//text()', '//h1//text()'):
        found = ' '.join(' '.join(doc.xpath(xpath)).split())
        if found:
            title = found
            break
    for element in doc.xpath('//' + ' | //'.join(_DROP)):
        element.drop_tree()
    articles = doc.xpath('//article') or doc.xpath('//main') or doc.xpath('//body') or [doc]
    root = max(articles, key=lambda element: len(element.text_content()))
    blocks = []
    for element in root.iter(*_BLOCKS):
        if any(parent.tag in _BLOCKS for parent in element.iterancestors()):
            continue  # its text is in the block around it
        text = ' '.join(element.text_content().split())
        if text:
            blocks.append(text)
    text = '\n\n'.join(blocks)
    if len(text) < MIN_CHARS:  # a page of divs: all of its text
        text = '\n\n'.join(line for line in (' '.join(part.split()) for part in root.text_content().split('\n')) if line)
    return title, text


# --- zip archives ---

def _zip(data) -> zipfile.ZipFile:
    """The archive, once its entries were checked: a zip bomb is refused before anything is unpacked."""
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise Unreadable(BROKEN, 'not a zip')
    entries = archive.infolist()
    total = sum(entry.file_size for entry in entries)
    if len(entries) > ZIP_MAX_ENTRIES or total > ZIP_MAX_TOTAL:
        raise Unreadable(TOO_BIG, 'zip: %d entries, %d bytes' % (len(entries), total))
    for entry in entries:
        if entry.file_size > 1024 * 1024 and entry.file_size > ZIP_MAX_RATIO * max(entry.compress_size, 1):
            raise Unreadable(TOO_BIG, 'zip: ratio')
    # the sizes above are the archive's own claim: what is unpacked is counted as it is read, all of
    # the entries together (an EPUB of 3000 small entries claiming little unpacked ~57 GB)
    archive.yc_left = ZIP_MAX_TOTAL
    archive.yc_reads = ZIP_MAX_READS
    return archive


def _read_entry(archive, name, limit=ZIP_MAX_ENTRY) -> bytes:
    left = getattr(archive, 'yc_left', ZIP_MAX_TOTAL)
    reads = getattr(archive, 'yc_reads', ZIP_MAX_READS)
    if reads <= 0:
        raise Unreadable(TOO_BIG, 'zip: entries read')
    try:
        with archive.open(name) as entry:
            data = entry.read(min(limit, left) + 1)  # the size in the header is the archive's claim
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, NotImplementedError) as e:
        # zipfile stops at the size an entry claims and then fails its CRC: a lying header is broken
        raise Unreadable(BROKEN, 'zip entry: %s' % type(e).__name__)
    archive.yc_reads = reads - 1
    archive.yc_left = left - len(data)
    if len(data) > limit or len(data) > left:
        raise Unreadable(TOO_BIG, 'zip entry')
    return data


def _xml(data):
    from lib.markup import safe_xml
    parser = safe_xml.strict_parser()
    from lxml import etree
    try:
        return etree.fromstring(data, parser=parser)
    except etree.XMLSyntaxError:
        raise Unreadable(BROKEN, 'xml')


W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'


def docx_text(data) -> tuple[str, str]:
    archive = _zip(data)
    try:
        body = _xml(_read_entry(archive, 'word/document.xml'))
    except KeyError:
        raise Unreadable(BROKEN, 'no word/document.xml')
    paragraphs = []
    for paragraph in body.iter(W + 'p'):
        # itertext: an entity left unresolved is a node, the text after it its tail
        text = ''.join(''.join(node.itertext()) if node.tag == W + 't' else '\t'
                       for node in paragraph.iter(W + 't', W + 'tab'))
        if text.strip():
            paragraphs.append(text)
    title = ''
    try:
        core = _xml(_read_entry(archive, 'docProps/core.xml'))
        title = ' '.join(core.xpath('string(//*[local-name()="title"])').split())
    except (KeyError, Unreadable):
        pass
    return title, '\n\n'.join(paragraphs)


def epub_text(data) -> tuple[str, str]:
    archive = _zip(data)
    try:
        container = _xml(_read_entry(archive, 'META-INF/container.xml'))
        opf_path = container.xpath('string(//*[local-name()="rootfile"]/@full-path)')
        opf = _xml(_read_entry(archive, opf_path))
    except KeyError:
        raise Unreadable(BROKEN, 'no package')
    title = ' '.join(opf.xpath('string(//*[local-name()="title"])').split())
    items = {item.get('id'): item.get('href') for item in opf.xpath('//*[local-name()="item"]')}
    base = posixpath.dirname(opf_path)
    parts, size = [], 0
    for ref in opf.xpath('//*[local-name()="itemref"]/@idref'):
        href = items.get(ref)
        if size > MAX_CHARS:
            break
        if not href:
            continue
        name = posixpath.normpath(posixpath.join(base, href.split('#')[0]))
        try:
            _, text = html_text(_read_entry(archive, name))
        except KeyError:
            continue
        except Unreadable as e:
            if e.reason == TOO_BIG:
                break  # the archive's budget is spent: what was read is the text
            continue
        parts.append(text)
        size += len(text)
    return title, '\n\n'.join(parts)


# --- PDF ---

def pdf_text(data) -> tuple[str, str]:
    if not data.startswith(b'%PDF'):
        raise Unreadable(BROKEN, 'not a PDF')
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'pdf_text.py')
    try:
        # the child limits its own memory and CPU before pypdf runs (no preexec_fn: the bot has threads)
        done = subprocess.run([sys.executable, '-E', script, str(MAX_CHARS * 2), str(PDF_MEMORY_BYTES),
                               str(PDF_CPU_SECONDS)], input=data, capture_output=True, timeout=PDF_TIMEOUT,
                              env={'PATH': os.environ.get('PATH', '')})
    except subprocess.TimeoutExpired:
        raise Unreadable(BROKEN, 'pdf: timeout')
    try:
        result = json.loads(done.stdout.decode('utf-8') or '{}')
    except ValueError:
        result = {}
    if result.get('error') == 'encrypted':
        raise Unreadable(ENCRYPTED)
    if 'text' not in result:
        raise Unreadable(BROKEN, 'pdf: %s %s' % (done.returncode, result.get('error', '')))
    return result.get('title') or '', _paragraph_text(result['text'])


def from_file(data, name, mime=None) -> Source:
    """The text of a file sent to the bot; Unreadable says why not."""
    kind = file_type(name, mime)
    if kind is None:
        raise Unreadable(UNSUPPORTED, str(mime))
    if len(data) > MAX_FILE_BYTES:
        raise Unreadable(TOO_BIG, '%d bytes' % len(data))
    stem = os.path.splitext(os.path.basename(str(name or '')))[0]
    if kind == PDF:
        title, text = pdf_text(data)
    elif kind == DOCX:
        title, text = docx_text(data)
    elif kind == EPUB:
        title, text = epub_text(data)
    elif kind == HTML:
        title, text = html_text(data)
    else:
        title, text = '', _paragraph_text(_decode(data))
    return _source('file', str(name or stem)[:300], title or stem.replace('_', ' '), text)


def from_link(url, session=None) -> Source:
    """The text of the page a link opens: an HTML page, plain text or a PDF; Unreadable says why not."""
    from lib.net import public_only
    url = str(url or '').strip()
    parts = urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.hostname or len(url) > 2000:
        raise Unreadable(UNSUPPORTED, 'not a web link')
    from app.service.studio import github
    repo = github.parse(url)
    if repo is not None and repo.kind == 'blob' and repo.ref and repo.path:
        url = github.raw_url(repo)  # one file: its raw text
    elif repo is not None and repo.kind != 'blob':
        return github.from_repo(repo, (lambda: session) if session is not None else None)
    session = session or public_only.session()
    session.trust_env = False  # a proxy from the environment would be the address checked
    session.max_redirects = MAX_REDIRECTS
    started = time.monotonic()
    try:
        with session.get(url, stream=True, timeout=PAGE_TIMEOUT, allow_redirects=True,
                         headers={'User-Agent': USER_AGENT, 'Accept': 'text/html,text/plain,application/pdf;q=0.9'}) as response:
            if response.status_code != 200:
                raise Unreadable(HTTP_REASONS.get(response.status_code, UNREACHABLE), 'HTTP %s' % response.status_code)
            content_type = response.headers.get('Content-Type', '').split(';')[0].strip().lower()
            kind = MIME_TYPES.get(content_type)
            if kind not in (HTML, TEXT, PDF):
                raise Unreadable(UNSUPPORTED, content_type)
            declared = int(response.headers.get('Content-Length') or 0)
            if declared > MAX_PAGE_BYTES:
                raise Unreadable(TOO_BIG, '%d bytes' % declared)
            body = bytearray()
            for chunk in response.iter_content(64 * 1024):
                body.extend(chunk)
                if len(body) > MAX_PAGE_BYTES:
                    raise Unreadable(TOO_BIG, 'over %d bytes' % MAX_PAGE_BYTES)
                if time.monotonic() - started > PAGE_DEADLINE:
                    raise Unreadable(TIMED_OUT)
            charset = response.encoding if 'charset' in response.headers.get('Content-Type', '').lower() else None
            final_url = response.url
    except Unreadable:
        raise
    except Timeout as e:
        raise Unreadable(TIMED_OUT) from e
    except Exception as e:  # refused (not public), DNS, timeout, too many redirects, a broken stream
        raise Unreadable(UNREACHABLE, type(e).__name__)
    data = bytes(body)
    name = posixpath.basename(urlsplit(final_url).path) or urlsplit(final_url).hostname or url
    if kind == PDF:
        title, text = pdf_text(data)
        title = title or os.path.splitext(name)[0]
    elif kind == HTML:
        title, text = html_text(data, charset)
    else:
        title, text = name, _paragraph_text(_decode(data, charset))
    return _source('link', url, title, text)
