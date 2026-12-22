# -*- coding: utf-8 -*-
"""The Bot API's connections (lib/telegram/bot_session.py): one that does not open is tried again at once,
a request that was sent is never repeated, every session of the client connects so.

Run from the repo root: python lib/telegram/test_bot_session.py
"""
import os
import socket
import sys
import threading
import time
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import requests  # noqa: E402
from urllib3.util import connection  # noqa: E402

from lib.telegram import bot_session  # noqa: E402


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


class _Api(BaseHTTPRequestHandler):
    got = []
    silent = False

    def do_POST(self):
        _Api.got.append(self.rfile.read(int(self.headers.get('Content-Length') or 0)))
        if _Api.silent:
            time.sleep(0.6)
        try:
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'{}')
        except OSError:
            pass  # the client left

    def log_message(self, *args):
        pass


def main():
    server = ThreadingHTTPServer(('127.0.0.1', 0), _Api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = 'http://127.0.0.1:%d/' % server.server_port
    opened, timeouts, lost = connection.create_connection, [], [0]

    def flaky(address, timeout=None, *args, **kwargs):
        timeouts.append(timeout)
        if lost[0] > 0:
            lost[0] -= 1
            raise socket.timeout('timed out')
        return opened(address, timeout, *args, **kwargs)

    def post(timeout):
        with requests.Session() as session:
            session.mount('http://', bot_session.QuickConnect())
            return session.post(url, data=b'text', timeout=timeout)

    connection.create_connection = flaky
    try:
        lost[0] = 2
        _assert(post((15, 30)).status_code == 200 and _Api.got == [b'text'],
                "two connections that did not open: the third delivers the request, once")
        _assert(timeouts == [bot_session.CONNECT_TIMEOUT] * 3, "each waits the short time, not the client's 15 s")

        _Api.got.clear()
        timeouts.clear()
        lost[0] = 99
        try:
            post((15, 30))
            failed = False
        except requests.exceptions.ConnectionError:
            failed = True
        _assert(failed and not _Api.got and len(timeouts) == bot_session.CONNECT_RETRIES + 1,
                "no network: it gives up after its tries, with the client's usual error")

        lost[0] = 0
        _Api.silent = True
        try:
            post((15, 0.2))
            failed = False
        except requests.exceptions.ReadTimeout:
            failed = True
        time.sleep(0.6)
        _assert(failed and _Api.got == [b'text'], "sent and not answered: never sent again (a message would go twice)")
    finally:
        connection.create_connection = opened
        server.shutdown()

    # a connection that opens and never answers the TLS handshake
    mute = socket.create_server(('127.0.0.1', 0))
    accepted = []
    threading.Thread(target=lambda: [accepted.append(mute.accept()) for _ in range(bot_session.CONNECT_RETRIES + 1)],
                     daemon=True).start()
    usual, bot_session.CONNECT_TIMEOUT = bot_session.CONNECT_TIMEOUT, 0.1
    try:
        with requests.Session() as session:
            session.mount('https://', bot_session.QuickConnect())
            session.post('https://127.0.0.1:%d/' % mute.getsockname()[1], data=b'text', timeout=(15, 30))
        failed = False
    except requests.exceptions.ConnectTimeout:
        failed = True
    finally:
        bot_session.CONNECT_TIMEOUT = usual
    _assert(failed and len(accepted) == bot_session.CONNECT_RETRIES + 1,
            "a handshake with no answer is a connection that did not open: tried again too")
    mute.close()

    made = []
    api = types.SimpleNamespace(_get_req_session=lambda reset=False: made.append(requests.Session()) or made[-1])
    bot_session.install(api)
    bot_session.install(api)
    _assert(isinstance(api._get_req_session().adapters['https://'], bot_session.QuickConnect)
            and isinstance(api._get_req_session(True).adapters['https://'], bot_session.QuickConnect) and len(made) == 2,
            "every session of the client connects so, a new one too; installed once")
    for path in ('agent/bot_telebot.py', 'app/admin_web/mailer.py'):
        with open(os.path.join(_ROOT, path), encoding='utf-8') as source:
            _assert('bot_session.install(' in source.read(), "%s installs it" % path)
    print("all bot session checks passed")


if __name__ == "__main__":
    main()
