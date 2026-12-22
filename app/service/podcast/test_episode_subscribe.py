# -*- coding: utf-8 -*-
"""Subscribe under a requested episode: only for a show the chat does not follow and a button can name.

Run: python app/service/podcast/test_episode_subscribe.py
"""
import json
import os
import sqlite3
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service.podcast import episode_subscribe  # noqa: E402


def _assert(condition, label):
    if not condition:
        raise AssertionError(label)
    print("ok ", label)


def main():
    with tempfile.TemporaryDirectory() as folder:
        database = os.path.join(folder, 'bot.db')
        db = sqlite3.connect(database)
        db.executescript("""
            CREATE TABLE channels (id INTEGER PRIMARY KEY, itunes_id INTEGER, rss_link TEXT, name TEXT);
            CREATE TABLE user_channel_cs (user_telegram_id INTEGER, channel_id INTEGER);
            INSERT INTO channels VALUES (5, 42, 'https://f/5', 'Followed'), (6, 43, 'https://f/6', 'New');
            INSERT INTO user_channel_cs VALUES (1, 5);""")
        db.commit()
        db.close()

        def tap(info, chat=1):
            found = episode_subscribe.button(chat, info, 'en', database)
            return found and json.loads(found[1])
        _assert(episode_subscribe.button(1, {'id': 6}, 'en', database)[0] == '🔔 Subscribe'
                and tap({'id': 6}) == {'tp': 'esub', 'id': 6}, "a show of ours the chat does not follow")
        _assert(tap({'id': 5}) is None and tap({'id': None, 'service_name': 'itunes', 'service_id': 42}) is None,
                "a followed one: none, by our id or by Apple's")
        _assert(tap({'id': 5}, chat=2) == {'tp': 'esub', 'id': 5}, "somebody else's subscription is not ours")
        _assert(tap({'id': None, 'service_name': 'itunes', 'service_id': 99}) == {'tp': 'esub', 'i': 99},
                "a show from the catalog we do not poll yet")
        _assert(tap({'id': None, 'service_name': 'rss', 'service_id': 'https://f/9'}) is None and tap({'id': 77}) is None
                and tap({}) is None, "a feed no button can name, a deleted show: none")
        _assert(episode_subscribe.button(1, {'id': 6}, 'en', os.path.join(folder, 'no', 'such.db')) is None,
                "a broken database: no button, never an exception")


if __name__ == "__main__":
    main()
