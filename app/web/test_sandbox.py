# -*- coding: utf-8 -*-
"""The web process after it gave up root: it serves, and cannot read the keys or write what root runs.

Needs root (CI: sudo); skipped without it. Run from the repo root: sudo python app/web/test_sandbox.py
"""
import os
import pwd
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from app.web import fixture  # noqa: E402

USER = 'nobody'  # on every machine; the server's is sandbox.USER


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print('ok  %s' % label)


def refused(call) -> bool:
    try:
        call()
    except OSError:
        return True
    return False


def main():
    if os.geteuid() != 0:
        from app.web import sandbox
        _assert(sandbox.enter() is False, "not root: nothing to give up")
        print('skip  the rest needs root')
        return
    home = tempfile.mkdtemp(prefix='yc-sandbox-')
    os.chmod(home, 0o755)
    os.mkdir(os.path.join(home, 'db'))
    os.mkdir(os.path.join(home, 'log'))
    config = fixture.prepare(home)
    os.rename(config.db_path, os.path.join(home, 'db', 'web.db'))
    for end in ('-wal', '-shm'):
        if os.path.exists(config.db_path + end):
            os.remove(config.db_path + end)
    config.db_path = os.path.join(home, 'db', 'web.db')
    code, secret = os.path.join(home, 'db', 'module.py'), os.path.join(home, 'constants.py')
    for path, mode in ((code, 0o644), (secret, 0o600)):
        open(path, 'w').write('x = 1\n')
        os.chmod(path, mode)

    from app.service.podcast import feed_cache
    from app.web import sandbox, server
    from db import web as storage
    from lib.tools import private_files
    os.chmod(home, 0o777)
    os.chmod(config.db_path, 0o666)
    private_files.close(home, config.db_path)
    mode = lambda path: os.stat(path).st_mode & 0o777  # noqa: E731
    _assert(mode(home) == 0o775 and mode(config.db_path) == 0o660 and mode(os.path.join(home, 'db')) == 0o750,
            "at a start the code's folder, the database and the logs are closed to others")

    missing = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, %r)\nfrom app.web import sandbox\n'
                              'sandbox.enter("no-such-user-here")' % os.getcwd()], capture_output=True, text=True)
    _assert(missing.returncode != 0 and 'no user' in missing.stderr, "without its user it does not start")

    fixture.person(config, 7700)
    _assert(sandbox.enter(USER) is True and os.getuid() == pwd.getpwnam(USER).pw_uid and os.getgroups() in ([], [os.getgid()]),
            "root is given up")
    _assert(refused(lambda: os.setuid(0)), "for good")

    class Unlisted:
        """The server's db/ is closed to listing, so nothing new is found in it; the repo's own is not."""
        @staticmethod
        def find_spec(name, path=None, target=None):
            if name.startswith('db.'):
                raise ImportError('%s is imported after root was given up' % name)
    sys.meta_path.insert(0, Unlisted)
    account = storage.sign_in('google', 'one', 'Ann')
    _assert(storage.account(account)['name'] == 'Ann', "the database is read and written")
    sandbox._kept[0].execute('SELECT 1')
    _assert(all(os.path.exists(config.db_path + end) for end in ('-wal', '-shm')), "with its journal always there")
    _assert(refused(lambda: open(secret).read()), "the keys are closed")
    _assert(refused(lambda: open(code, 'a')) and refused(lambda: os.remove(code))
            and refused(lambda: open(os.path.join(home, 'db', 'new.py'), 'w'))
            and refused(lambda: os.mkdir(os.path.join(home, 'db', 'module')))
            and refused(lambda: open(os.path.join(home, 'new.py'), 'w')), "what root runs is not written")
    _assert(refused(lambda: open(os.path.join(home, 'log', 'out.log'), 'w')) and refused(lambda: os.listdir(os.path.join(home, 'db'))),
            "nor the logs")
    _assert(feed_cache.put('https://feeds.example/one.xml', b'<rss/>', disk_free=lambda: 10 ** 12)
            and feed_cache.get('https://feeds.example/one.xml').content == b'<rss/>'
            and os.listdir(os.path.join(home, 'web_data', 'feed_cache')), "feeds are kept in a folder of its own")

    from fastapi.testclient import TestClient
    page = TestClient(server.create('https://listen.example'), base_url='https://listen.example')
    _assert(page.get('/api/me').json()['signed_in'] is False and page.get('/api/settings').status_code == 200, "and it serves")
    from app.service.ai import summary
    summary.enabled = lambda: True
    storage.open_session('made-up', storage.sign_in('telegram', '7700', 'Bob'))
    ai = page.get('/api/me/ai', headers={'Authorization': 'Bearer made-up'})
    _assert(ai.status_code == 200, "what imports the bot's code late (the AI choices) answers too")
    from lib.tools.logger import Logger
    _assert(Logger.to_files is False, "every logger prints: none tries to write in log/")
    print('all sandbox checks passed')


if __name__ == '__main__':
    main()
