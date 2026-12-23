# -*- coding: utf-8 -*-
"""The Bot API's connections (lib/telegram/bot_session.py): one that does not open is tried again at once,
a request that was sent is never repeated, every session of the client connects so.

Run from the repo root: python lib/telegram/test_bot_session.py
"""
import os
import socket
import ssl
import subprocess
import sys
import tempfile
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


def check_slow_upload():
    """A file Telegram takes with a stop longer than CONNECT_TIMEOUT: a new connection and one used again."""
    with tempfile.TemporaryDirectory() as folder:
        key, cert = os.path.join(folder, 'key.pem'), os.path.join(folder, 'cert.pem')
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1', '-subj', '/CN=localhost',
                        '-keyout', key, '-out', cert], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
    listener, sizes, accepted = socket.create_server(('127.0.0.1', 0)), [], []

    class Slow(_Api):
        protocol_version = 'HTTP/1.1'

        def do_POST(self):
            time.sleep(0.8)
            sizes.append(len(self.rfile.read(int(self.headers['Content-Length']))))
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'{}')

    def serve():
        while True:
            try:
                raw, address = listener.accept()
                accepted.append(address)
                Slow(context.wrap_socket(raw, server_side=True), address, None)
            except OSError:
                if listener.fileno() < 0:
                    return

    threading.Thread(target=serve, daemon=True).start()
    usual = bot_session.CONNECT_TIMEOUT, bot_session.SEND_TIMEOUT
    body, url = b'x' * (16 << 20), 'https://127.0.0.1:%d/' % listener.getsockname()[1]
    bot_session.CONNECT_TIMEOUT = 0.3

    def post(session):
        try:
            return session.post(url, data=body, timeout=(15, 30), verify=False).status_code
        except requests.exceptions.ConnectionError as e:
            return type(e).__name__

    try:
        with requests.Session() as session:
            session.mount('https://', bot_session.QuickConnect())
            answers = [post(session), post(session)]
        _assert(answers == [200, 200] and sizes == [len(body)] * 2 and len(accepted) == 1,
                "an upload that stands still longer than a connection may take to open goes on, each time")
        bot_session.SEND_TIMEOUT = 0.3
        with requests.Session() as session:
            session.mount('https://', bot_session.QuickConnect())
            _assert(post(session) == 'ConnectionError', "one that never moves again ends by SEND_TIMEOUT")
    finally:
        bot_session.CONNECT_TIMEOUT, bot_session.SEND_TIMEOUT = usual
        listener.close()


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

    check_slow_upload()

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
