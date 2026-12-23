# -*- coding: utf-8 -*-
"""How the Bot API's client connects.

About one new connection in 40 from the server to api.telegram.org never opens (2026-12-22: 16 of 600, none
of 500 to two other hosts; a second try, from another port, opened 16 of 16). pyTelegramBotAPI waited 15 s for
it and gave up: a tap hung, then its answer was lost. A connection opens in 8 ms, so CONNECT_TIMEOUT is short
and one that did not open is tried again, CONNECT_RETRIES times. Only the connecting: nothing was sent yet, so
no message goes twice. The TLS handshake is a part of it. A request that was sent and got no answer is never repeated here.
urllib3 sends the request under the timeout the connection was opened with, and over TLS that is the time for the whole
body, not for a silence in it (one buffer is one SSL write with one deadline): under 2 s every file past ~30 MB was
refused (9 sends in the first day, 2026-12-22). Once open the connection gets SEND_TIMEOUT; 45 MB take 3-5 s.
Lock: python lib/telegram/test_bot_session.py
"""
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPSConnection
from urllib3.connectionpool import HTTPConnectionPool, HTTPSConnectionPool
from urllib3.exceptions import ConnectTimeoutError
from urllib3.util.retry import Retry

CONNECT_TIMEOUT = 2  # seconds
CONNECT_RETRIES = 4
SEND_TIMEOUT = 15  # seconds for a whole request to be sent, pyTelegramBotAPI's own


class _Connection(HTTPSConnection):
    def connect(self):
        """urllib3 calls a TLS handshake that got no answer a read timeout, as if the request had been sent."""
        try:
            return super().connect()
        except (TimeoutError, ConnectionError) as e:
            raise ConnectTimeoutError(self, "the connection did not open: %s" % e) from e

    def request(self, *args, **kwargs):
        if self.sock is not None:  # open: the pool connects before it sends
            self.timeout = SEND_TIMEOUT
        return super().request(*args, **kwargs)


class _Pool(HTTPSConnectionPool):
    ConnectionCls = _Connection


class QuickConnect(HTTPAdapter):
    def __init__(self):
        super().__init__(max_retries=Retry(
            total=None, connect=CONNECT_RETRIES, read=False, redirect=False, status=0, other=0, backoff_factor=0))

    def init_poolmanager(self, *args, **kwargs):
        super().init_poolmanager(*args, **kwargs)
        self.poolmanager.pool_classes_by_scheme = {'http': HTTPConnectionPool, 'https': _Pool}

    def send(self, request, stream=False, timeout=None, **kwargs):
        connect, read = timeout if isinstance(timeout, tuple) else (timeout, timeout)
        connect = CONNECT_TIMEOUT if connect is None else min(connect, CONNECT_TIMEOUT)
        return super().send(request, stream=stream, timeout=(connect, read), **kwargs)


def install(apihelper) -> None:
    """Every session pyTelegramBotAPI makes (one per thread, a new one each 10 minutes) connects so."""
    original = apihelper._get_req_session
    if getattr(original, 'quick_connect', False):
        return

    def quick_session(reset=False):
        session = original(reset)
        if not isinstance(session.adapters.get('https://'), QuickConnect):
            session.mount('https://', QuickConnect())
        return session

    quick_session.quick_connect = True
    apihelper._get_req_session = quick_session
