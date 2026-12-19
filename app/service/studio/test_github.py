# -*- coding: utf-8 -*-
"""A GitHub repository as a podcast's text (app/service/studio/github.py), GitHub served locally: links
parsed (a repository, a folder, a file; other pages are not repositories); the README first, then
manifests, docs and code, each within its share; vendored code, lock files, minified, binary and big files,
tests' READMEs and translated READMEs never read; the layout on top; a folder is read alone; a private
repository and a spent rate limit are unreachable; the token goes to the API only; a local address is
refused.

Run from the repo root: python app/service/studio/test_github.py
"""
import http.server
import json
import os
import sys
import threading

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import config  # noqa: E402
from app.service.studio import github, source  # noqa: E402
from lib.net import public_only  # noqa: E402

CODE = 'def handler(request):\n    """Serve one request."""\n    return route(request)\n' * 40
FILES = {
    'README.md': '# Foxes\n\nFoxes is a library that routes requests to handlers. ' * 30,
    'README-ja.md': 'translated readme ' * 100,
    'package.json': '{"name": "foxes", "dependencies": {"express": "4"}}',
    'package-lock.json': '{"lockfileVersion": 3}' * 50,
    'docs/guide.md': 'How to use foxes in your app. ' * 60,
    'docs/faq.md': 'Frequently asked. ' * 60,
    'src/index.js': CODE,
    'src/router.js': CODE,
    'src/app.min.js': 'var a=1;' * 500,
    'src/logo.bin': '\0PNG' * 300,
    'src/huge.js': 'x' * (github.FILE_BYTES + 10),
    'node_modules/express/index.js': CODE,
    'tests/README.md': 'how to run tests ' * 50,
    'tests/test_router.js': CODE,
    'lib/sub/deep/module.js': CODE,
}
SEEN = []


class _Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, status, body, headers=None):
        self.send_response(status)
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body if isinstance(body, bytes) else body.encode('utf-8'))

    def do_GET(self):
        SEEN.append((self.path, self.headers.get('Authorization')))
        if self.path.startswith('/api/repos/acme/private'):
            return self._send(404, '{"message": "Not Found"}')
        if self.path.startswith('/api/repos/acme/limited'):
            return self._send(403, '{"message": "API rate limit exceeded"}', {'X-RateLimit-Remaining': '0'})
        if self.path == '/api/repos/acme/foxes':
            return self._send(200, json.dumps({'default_branch': 'main', 'description': 'Routes <requests>'}))
        if self.path == '/api/repos/acme/foxes/git/trees/main?recursive=1':
            tree = [{'path': path, 'type': 'blob', 'size': len(body)} for path, body in FILES.items()]
            tree += [{'path': 'src', 'type': 'tree'}, {'path': 'docs', 'type': 'tree'}]
            return self._send(200, json.dumps({'tree': tree, 'truncated': False}))
        if self.path.startswith('/raw/acme/foxes/main/'):
            path = self.path[len('/raw/acme/foxes/main/'):]
            if path in FILES:
                return self._send(200, FILES[path], {'Content-Type': 'text/plain; charset=utf-8'})
        return self._send(404, 'no')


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



def test_dot_segments():
    """`..` in a link went to the API as /repos/../user: the token's own account."""
    from app.service.studio import github
    for url in ('https://github.com/../user', 'https://github.com/a/..', 'https://github.com/a/b/tree/../x',
                'https://github.com/a/b/blob/main/../../x', 'https://github.com/./b'):
        assert github.parse(url) is None, url
    assert github.parse('https://github.com/a.b/c.d/tree/main/src').slug == 'a.b/c.d'
    print('ok  "." and ".." are no owner, repository, branch or folder')

def main():
    test_dot_segments()
    repo = github.parse('https://github.com/acme/foxes')
    _assert((repo.owner, repo.name, repo.kind, repo.path) == ('acme', 'foxes', None, ''), "a repository link")
    folder = github.parse('https://github.com/acme/foxes/tree/main/docs/')
    _assert((folder.kind, folder.ref, folder.path) == ('tree', 'main', 'docs'), "a folder link")
    blob = github.parse('https://github.com/acme/foxes/blob/main/src/index.js')
    _assert(github.raw_url(blob) == 'https://raw.githubusercontent.com/acme/foxes/main/src/index.js',
            "a file link reads the raw file")
    _assert(github.parse('https://github.com/acme/foxes/issues/3') is None
            and github.parse('https://gitlab.com/acme/foxes') is None
            and github.parse('https://github.com/settings/profile') is None, "other pages are not repositories")

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = 'http://127.0.0.1:%d' % server.server_address[1]
    github.API_BASE, github.RAW_BASE = base + '/api', base + '/raw'
    try:
        _assert(_reason(lambda: github.from_repo(repo)) == source.UNREACHABLE, "a local address is refused")
        public_only.allow_private(True)
        config.github_token = 'gh-test-token'
        found = github.from_repo(repo)
        read = [line[4:-4] for line in found.text.splitlines() if line.startswith('=== ')]
        _assert(found.kind == 'repo' and found.title == 'acme/foxes: Routes <requests>'
                and found.origin == 'https://github.com/acme/foxes', "the repository's title and link")
        _assert(read[0] == 'README.md' and read.index('package.json') < read.index('docs/guide.md') < read.index('src/index.js'),
                "README first, then manifests, docs, code")
        _assert({'src/index.js', 'src/router.js', 'lib/sub/deep/module.js'} <= set(read), "the code is read")
        never = {'README-ja.md', 'package-lock.json', 'src/app.min.js', 'src/logo.bin', 'src/huge.js',
                 'node_modules/express/index.js', 'tests/README.md'}
        _assert(not never & set(read), "vendored, lock, minified, binary, big files, tests' and translated READMEs never")
        _assert(read.index('docs/guide.md') < read.index('docs/faq.md') if 'docs/faq.md' in read else True,
                "a guide before the FAQ")
        _assert(found.text.startswith('Repository acme/foxes: Routes <requests>\n\nLayout:')
                and '  sub/' in found.text and 'deep/' not in found.text.split('===')[0]
                and 'node_modules' not in found.text.split('===')[0], "the layout on top, two levels, no vendored folders")
        _assert('    return route(request)' in found.text, "code keeps its lines and indentation")
        api = [auth for path, auth in SEEN if path.startswith('/api/')]
        raw = [auth for path, auth in SEEN if path.startswith('/raw/')]
        _assert(api and all(auth == 'Bearer gh-test-token' for auth in api) and raw and not any(raw),
                "the token goes to the API only")

        docs = github.from_repo(folder)
        read = [line[4:-4] for line in docs.text.splitlines() if line.startswith('=== ')]
        _assert(set(read) == {'guide.md', 'faq.md'} and docs.origin.endswith('/tree/main/docs'), "a folder is read alone")
        _assert(_reason(lambda: github.from_repo(github.parse('https://github.com/acme/private'))) == source.UNREACHABLE,
                "a private or missing repository is unreachable")
        _assert(_reason(lambda: github.from_repo(github.parse('https://github.com/acme/limited'))) == source.UNREACHABLE,
                "a spent rate limit is unreachable")
    finally:
        public_only.allow_private(False)
        config.github_token = ''
        server.shutdown()
    print("all studio GitHub tests passed")


if __name__ == "__main__":
    main()
