# -*- coding: utf-8 -*-
"""A body is read up to a size, inflated bytes counted: a gzip bomb is refused, a feed is read whole.

Run: python lib/net/test_bounded.py
"""
import gzip
import http.server
import os
import sys
import threading

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def main():
    try:
        import requests  # noqa: F401
    except ImportError:
        print('skip  requests is not installed')
        return
    from lib.net import bounded, public_only
    from lib.requests.requesterModule import Requester
    bomb = gzip.compress(b'\0' * (8 * 1024 * 1024))  # 8 KB that inflate to 8 MB
    feed = b'<rss><channel><title>ok</title></channel></rss>'

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body, gz = (bomb, True) if self.path == '/bomb' else (feed, False)
            self.send_response(200)
            self.send_header('Content-Length', str(len(body)))
            if gz:
                self.send_header('Content-Encoding', 'gzip')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    public_only.allow_private(True)
    try:
        base = 'http://127.0.0.1:%d' % server.server_port
        requester = Requester(attempts=0, total_attempts=0)
        response = requester.get(base + '/feed', timeout=5, max_bytes=1024 * 1024)
        assert response.content == feed and response.text.startswith('<rss'), response.content
        print('ok  a body under the size is read whole, .content and .text as before')
        try:
            requester.get(base + '/bomb', timeout=5, max_bytes=1024 * 1024)
        except bounded.TooLarge:
            print('ok  a gzip that inflates past the size is refused (8 KB sent, 8 MB inflated)')
        else:
            raise AssertionError('the gzip bomb was read whole')
        assert len(requester.get(base + '/bomb', timeout=5).content) == 8 * 1024 * 1024
        print('ok  without a size the old read is unchanged')
    finally:
        public_only.allow_private(False)
        server.shutdown()


if __name__ == '__main__':
    main()
