# -*- coding: utf-8 -*-
"""A made-up world for the web app's tests and local runs: a fresh database, two shows, a sign-in provider.

`prepare()` before anything of the bot is imported (config.db_path is read at import). Nothing here runs in production.
"""
import os
import sys
import time

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOKEN = '1001:made-up-token'
CLIENT = 'made-up-client'

FEED = '''<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd"><channel>
<title>%(title)s</title><link>https://show.example/</link><itunes:author>Ann &amp;amp; Bob</itunes:author>
<description>&lt;p&gt;About &lt;a href="https://show.example/x"&gt;us&lt;/a&gt;&lt;/p&gt;&lt;script&gt;alert(1)&lt;/script&gt;</description>
<itunes:image href="https://img.example/%(slug)s.jpg"/>%(items)s</channel></rss>'''
ITEM = '''<item><title>Episode %(n)d</title><guid>%(slug)s-%(n)d</guid><pubDate>%(date)s</pubDate>
<description>Notes of %(n)d: https://show.example/%(n)d and &lt;a href="javascript:alert(1)"&gt;this&lt;/a&gt; at 1:05</description>
<itunes:duration>10:0%(second)d</itunes:duration>
<enclosure url="https://cdn.example/%(slug)s/%(n)d.mp3" type="audio/mpeg" length="1000"/></item>'''


def feed(slug, title, count=65) -> bytes:
    from email.utils import formatdate
    items = ''.join(ITEM % {'n': n, 'slug': slug, 'second': n % 10, 'date': formatdate(1_790_000_000 + n * 86400)}
                    for n in range(count, 0, -1))
    return (FEED % {'title': title, 'slug': slug, 'items': items}).encode()


def prepare(folder):
    """A database of the production schema and the settings of a web app; config is the one imported everywhere."""
    if _ROOT not in sys.path:
        sys.path.insert(0, _ROOT)
    import config
    config.db_path = os.path.join(folder, 'web.db')
    config.work_dir = folder
    config.token = TOKEN
    config.botName = 'made_up_bot'
    config.web_telegram_client_id = config.web_google_client_id = CLIENT
    config.web_telegram_client_secret = config.web_google_client_secret = 'made-up-secret'
    from db.connection import connect_sqlite
    conn = connect_sqlite(config.db_path)
    with open(os.path.join(_ROOT, 'tools', 'botsim', 'schema.sql'), encoding='utf-8') as schema:
        conn.executescript(schema.read())
    conn.commit()
    conn.close()
    from db.migrate import migrate
    migrate(config.db_path)
    return config


def person(config, telegram_id, lang='en'):
    """A chat with the bot, without a plan."""
    from db.connection import connect_sqlite
    conn = connect_sqlite(config.db_path)
    with conn:
        conn.execute('INSERT INTO users (telegramId, lang, created_at) VALUES (?,?,datetime("now"))', (telegram_id, lang))
        conn.execute('INSERT INTO user_tariff_cs (uid, tariff_id, balance, time_left, notify_count) '
                     'SELECT id, 0, 0, 0, 0 FROM users WHERE telegramId=?', (telegram_id,))
    conn.close()


class Provider:
    """Telegram's or Google's OpenID Connect: its key, its tokens."""

    def __init__(self):
        import jwt
        from cryptography.hazmat.primitives.asymmetric import rsa
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.keys = {'keys': [{**jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True),
                               'kid': 'one', 'alg': 'RS256', 'use': 'sig'}]}

    def token(self, issuer, key=None, algorithm='RS256', **claims) -> str:
        import jwt
        now = int(time.time())
        body = {'iss': issuer, 'aud': CLIENT, 'iat': now, 'exp': now + 600, **claims}
        return jwt.encode({name: value for name, value in body.items() if value is not None}, key or self.key,
                          algorithm=algorithm, headers={'kid': 'one'})
