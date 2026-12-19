"""A GitHub repository as the text of a podcast: walked file by file, nothing downloaded whole.

A link to a repository (`github.com/<owner>/<repo>`, or a folder of it: `/tree/<ref>/<path>`) is read
through GitHub's API: the repository (its description, default branch) and its tree in one request
each, then the files that tell what the project is, fetched one by one from raw.githubusercontent.com
(a few at a time, PARALLEL), until MAX_CHARS: the README first, then docs, manifests, entry points and
the main modules, shallow before deep; vendored code, builds, lock files, minified and binary files
never. The text starts with the layout (the tree's folders), then each file under its path. A link to
one file (`/blob/...`) is that file's raw text.

Every fetch goes through lib/net/public_only (no proxy from the environment); a file over FILE_BYTES is
skipped, the walk stops at DEADLINE seconds with what it has. GitHub's API answers 60 requests an hour
to one address without a token (two per repository here); constants.py `githubToken` (optional, sent
to api.github.com only) raises that. A private or missing repository and a spent rate limit are
"unreachable", never a guess.
Lock: python app/service/studio/test_github.py
"""
import concurrent.futures
import posixpath
import re
import threading
import time
from urllib.parse import quote, urlsplit

API_BASE = 'https://api.github.com'
RAW_BASE = 'https://raw.githubusercontent.com'
TIMEOUT = (5, 10)
DEADLINE = 25
PARALLEL = 6
FILE_BYTES = 300 * 1024  # a source file bigger than this is generated, vendored or data
FILE_CHARS = 15_000  # what one file may take of the text (the README: README_CHARS)
README_CHARS = 30_000
MAX_FILES = 40
LAYOUT_LINES = 120

_PATH = re.compile(r'^/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:/(tree|blob)/([^/]+)(?:/(.*))?)?/?$')
SKIP_DIRS = {'node_modules', 'vendor', 'vendors', 'dist', 'build', 'out', 'target', 'obj', '.git',
             '.github', '.gitlab', '.circleci', '.idea', '.vscode', '__pycache__', '.venv', 'venv', 'env',
             'site-packages', 'third_party', 'third-party', 'external', 'deps', 'Pods', 'coverage', '.next',
             '.nuxt', 'public', 'static', 'assets', 'fixtures', 'testdata', 'migrations', 'locale', 'locales',
             'i18n', '.yarn', '.cache'}
TEST_DIRS = {'test', 'tests', '__tests__', 'spec', 'specs', 'e2e', 'benchmarks', 'examples', 'example', 'samples'}
LOCK_FILES = {'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'cargo.lock', 'poetry.lock', 'gemfile.lock',
              'go.sum', 'composer.lock', 'pipfile.lock', 'uv.lock', 'bun.lockb', 'flake.lock'}
MANIFESTS = {'package.json', 'pyproject.toml', 'setup.py', 'setup.cfg', 'cargo.toml', 'go.mod', 'gemfile',
             'composer.json', 'pom.xml', 'build.gradle', 'build.gradle.kts', 'requirements.txt', 'makefile',
             'dockerfile', 'docker-compose.yml', 'compose.yaml', 'mix.exs', 'package.swift', 'cmakelists.txt',
             'deno.json', 'pubspec.yaml', 'tsconfig.json'}
DOCS = {'.md', '.rst', '.adoc', '.txt'}
SOURCES = {'.py', '.js', '.mjs', '.ts', '.tsx', '.jsx', '.go', '.rs', '.java', '.kt', '.kts', '.swift', '.rb',
           '.php', '.c', '.h', '.cc', '.cpp', '.hpp', '.cs', '.scala', '.ex', '.exs', '.clj', '.hs', '.ml', '.lua',
           '.dart', '.sh', '.sql', '.vue', '.svelte', '.m', '.mm', '.r', '.jl', '.zig', '.nim', '.erl', '.fs',
           '.proto', '.graphql', '.tf'}
ENTRY_STEMS = {'main', 'index', 'app', 'cli', 'server', '__main__', 'lib', 'mod', 'core', 'api', 'application',
               'program', 'bot', 'manage', 'run'}


class Repo:
    def __init__(self, owner, name, kind=None, ref=None, path=''):
        self.owner, self.name, self.kind, self.ref, self.path = owner, name, kind, ref, (path or '').strip('/')

    @property
    def slug(self) -> str:
        return '%s/%s' % (self.owner, self.name)


def parse(url) -> Repo | None:
    """The repository a github.com link names, or None (not github.com, or a page that is no repository's
    code: issues, pull requests, settings...)."""
    parts = urlsplit(str(url or '').strip())
    if parts.scheme not in ('http', 'https') or (parts.hostname or '').lower() not in ('github.com', 'www.github.com'):
        return None
    found = _PATH.match(parts.path or '')
    if not found or found.group(1).lower() in ('orgs', 'settings', 'marketplace', 'topics', 'collections',
                                               'sponsors', 'features', 'about', 'login', 'explore'):
        return None
    if any(part and not part.strip('.') for part in (found.group(1), found.group(2), found.group(4))) or \
            '..' in (found.group(5) or '').split('/'):
        return None  # "." and "..": /repos/../user asked the API for the token's own account
    return Repo(found.group(1), found.group(2), found.group(3), found.group(4), found.group(5))


def raw_url(repo: Repo) -> str:
    """The raw text of the file a `/blob/` link shows."""
    return '%s/%s/%s/%s/%s' % (RAW_BASE, quote(repo.owner), quote(repo.name), quote(repo.ref, safe=''),
                               quote(repo.path))


README, MANIFEST, DOC, SOURCE = 'readme', 'manifest', 'doc', 'source'
# characters of the text each kind may take, in this order; what one leaves goes to the code
QUOTAS = ((README, 25_000), (MANIFEST, 8_000), (DOC, 20_000), (SOURCE, None))
ASIDE_DOCS = {'faq', 'support', 'out-there', 'updates', 'release-process', 'vulnerabilities', 'recommended',
              'sponsors', 'security', 'contributing', 'governance', 'roadmap', 'maintainers', 'funding'}


def score(path, size) -> tuple | None:
    """(kind, how much the file tells: higher first), or None: never read."""
    parts = path.split('/')
    name = parts[-1].lower()
    stem, extension = posixpath.splitext(name)
    folders = [part.lower() for part in parts[:-1]]
    depth = len(folders)
    if any(part in SKIP_DIRS or part.startswith(('.', '_')) for part in folders) or name in LOCK_FILES:
        return None
    if name.startswith('.') or '.min.' in name or extension in ('.map', '.lock', '.snap', '.svg'):
        return None
    if size > FILE_BYTES:
        return None
    tests = any(part in TEST_DIRS for part in folders) or stem.startswith('test_') or stem.endswith(('_test', '.test', '.spec'))
    if re.fullmatch(r'readme[-_.][a-z]{2}([-_][a-z]{2,4})?', stem):
        return None  # a translation of the README
    if stem == 'readme' and extension in DOCS | {''}:
        return None if tests else (README, 1000 - depth * 300)
    if name in MANIFESTS:
        docs = bool(folders) and folders[0] in ('doc', 'docs', 'example', 'examples')
        return None if tests or docs else (MANIFEST, 400 - depth * 150)
    if extension in DOCS:
        if tests or stem in ('license', 'licence', 'changelog', 'changes', 'history', 'code_of_conduct', 'authors',
                             'notice') or extension == '.txt':
            return None
        docs = bool(folders) and folders[0] in ('doc', 'docs', 'documentation', 'guide', 'guides')
        value = (500 if depth == 0 else 350 if docs else 150) - depth * 30
        return DOC, value - (250 if stem in ASIDE_DOCS else 0)
    if extension not in SOURCES or (folders and folders[0] in ('doc', 'docs')):
        return None
    value = 300 + min(size / 1000.0, 60) - depth * 25
    if stem in ENTRY_STEMS:
        value += 100
    if stem == '__init__' and size < 300:
        value -= 200  # an empty package marker
    if tests:
        value -= 250
    return SOURCE, value


def choose(files, budget) -> list:
    """The paths to read, in the order they go into the text: each kind within its quota."""
    ranked = {}
    for path, size in files:
        found = score(path, size)
        if found is not None:
            ranked.setdefault(found[0], []).append((-found[1], path, size))
    chosen, used = [], 0
    for kind, quota in QUOTAS:
        room = budget - used if quota is None else min(quota, budget - used)
        taken = 0
        for _, path, size in sorted(ranked.get(kind, [])):
            if len(chosen) >= MAX_FILES or taken >= room:
                break
            chosen.append(path)
            taken += min(size, README_CHARS if kind == README else FILE_CHARS)
        used += taken
    return chosen


def layout(paths, limit=LAYOUT_LINES) -> str:
    """The repository's folders (two levels) and its top files: what the model gets as its map."""
    lines = []
    folders = sorted({'/'.join(path.split('/')[:depth]) for path in paths for depth in (1, 2)
                      if len(path.split('/')) > depth})
    for folder in folders:
        if not any(part in SKIP_DIRS or part.startswith('.') for part in folder.lower().split('/')):
            lines.append('  ' * folder.count('/') + folder.split('/')[-1] + '/')
    lines += [path for path in sorted(paths) if '/' not in path]
    return '\n'.join(lines[:limit]) + ('\n...' if len(lines) > limit else '')


def _get(session, url, api=False):
    import config
    headers = {'User-Agent': _user_agent()}
    if api:
        headers['Accept'] = 'application/vnd.github+json'
        token = getattr(config, 'github_token', '')
        if token:
            headers['Authorization'] = 'Bearer ' + token
    return session.get(url, timeout=TIMEOUT, headers=headers, allow_redirects=True, stream=True)


def _user_agent():
    from app.service.studio import source
    return source.USER_AGENT


def _read(response, limit) -> bytes | None:
    body = bytearray()
    for chunk in response.iter_content(64 * 1024):
        body.extend(chunk)
        if len(body) > limit:
            return None
    return bytes(body)


def _api(session, path):
    from app.service.studio import source
    try:
        with _get(session, API_BASE + path, api=True) as response:
            if response.status_code in (403, 429) and response.headers.get('X-RateLimit-Remaining') == '0':
                raise source.Unreadable(source.UNREACHABLE, 'GitHub rate limit')
            if response.status_code != 200:
                raise source.Unreadable(source.UNREACHABLE, 'GitHub %s' % response.status_code)
            data = _read(response, 8 * 1024 * 1024)
    except source.Unreadable:
        raise
    except Exception as e:
        raise source.Unreadable(source.UNREACHABLE, 'GitHub: %s' % type(e).__name__)
    if data is None:
        raise source.Unreadable(source.TOO_BIG, 'GitHub answer')
    import json
    return json.loads(data.decode('utf-8'))


def from_repo(repo: Repo, session_factory=None) -> 'source.Source':
    """The text of a repository (or of a folder of it): the layout, then its telling files."""
    from app.service.studio import source
    from lib.net import public_only
    session_factory = session_factory or public_only.session
    started = time.monotonic()
    session = session_factory()
    session.trust_env = False
    info = _api(session, '/repos/%s/%s' % (quote(repo.owner), quote(repo.name)))
    ref = repo.ref or info.get('default_branch') or 'HEAD'
    tree = _api(session, '/repos/%s/%s/git/trees/%s?recursive=1' % (quote(repo.owner), quote(repo.name),
                                                                    quote(ref, safe='')))
    prefix = repo.path + '/' if repo.path else ''
    files = [(item['path'][len(prefix):], int(item.get('size') or 0)) for item in tree.get('tree', [])
             if item.get('type') == 'blob' and item.get('path', '').startswith(prefix)]
    if not files:
        raise source.Unreadable(source.EMPTY, 'no files')
    chosen = choose(files, source.MAX_CHARS)

    local = threading.local()

    def fetch(path):
        if time.monotonic() - started > DEADLINE:
            return path, None
        if not hasattr(local, 'session'):
            local.session = session_factory()
            local.session.trust_env = False
        url = '%s/%s/%s/%s/%s' % (RAW_BASE, quote(repo.owner), quote(repo.name), quote(ref, safe=''),
                                  quote(prefix + path))
        try:
            with _get(local.session, url) as response:
                if response.status_code != 200:
                    return path, None
                data = _read(response, FILE_BYTES)
        except Exception:
            return path, None
        if data is None or b'\0' in data[:4096]:  # too big, or binary
            return path, None
        return path, data.decode('utf-8', errors='replace')

    texts = {}
    with concurrent.futures.ThreadPoolExecutor(PARALLEL) as pool:
        futures = [pool.submit(fetch, path) for path in chosen]
        try:
            for future in concurrent.futures.as_completed(futures, timeout=max(DEADLINE - (time.monotonic() - started), 1)):
                path, text = future.result()
                if text and text.strip():
                    texts[path] = text
        except concurrent.futures.TimeoutError:
            pass  # what came in time is the text
    parts = ['Repository %s%s%s' % (repo.slug, ('/' + repo.path) if repo.path else '',
                                    (': ' + info['description']) if info.get('description') else ''),
             'Layout:\n' + layout([path for path, _ in files])]
    size = sum(len(part) for part in parts)
    for path in chosen:  # in the order of what they tell, not of arrival
        if path not in texts or size >= source.MAX_CHARS:
            continue
        limit = README_CHARS if path.lower().startswith('readme') else FILE_CHARS
        text = texts[path][:limit] + ('\n[cut]' if len(texts[path]) > limit else '')
        parts.append('=== %s ===\n%s' % (path, text))
        size += len(parts[-1])
    if len(parts) == 2:
        raise source.Unreadable(source.EMPTY, 'no file read')
    # code keeps its lines and indentation: not source.clean_text, which makes a paragraph one line
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', ' ', '\n\n'.join(parts))
    truncated = len(text) > source.MAX_CHARS
    text = text[:source.MAX_CHARS]
    if len(text) < source.MIN_CHARS:
        raise source.Unreadable(source.EMPTY, '%d chars' % len(text))
    where = repo.slug + (('/' + repo.path) if repo.path else '')
    origin = 'https://github.com/%s%s' % (repo.slug, ('/tree/%s/%s' % (ref, repo.path)) if repo.path else '')
    title = where + ((': ' + ' '.join(str(info['description']).split())) if info.get('description') else '')
    return source.Source('repo', origin, title, text, truncated)
