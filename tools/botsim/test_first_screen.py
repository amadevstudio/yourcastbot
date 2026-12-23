# -*- coding: utf-8 -*-
"""A newcomer's /start in botsim: the podcasts are on the first screen itself, under the intro (a "Next" stood
between them from 11.12 to 22.12.2026: 8% of newcomers picked one on their first day instead of 30%). A tick
subscribes, brings the newest episode and starts the trial; the intro stays over the list through every redraw.

Needs the bot's and botsim's requirements. Run from the repo root: python tools/botsim/test_first_screen.py
"""
import datetime
import os
import sqlite3
import sys
import xml.etree.ElementTree as ET

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

FEED = """<rss><channel><title>Sim Show 1</title><link>https://show.example.com</link>
<item><title>Newest</title><guid>g1</guid><pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate>
<description>About it.</description><enclosure url="https://cdn.example.com/1.mp3" length="9000000" type="audio/mpeg"/></item>
</channel></rss>"""
USER = 8501


def main():
    try:
        from tools.botsim import sim
    except Exception as e:  # CI has no bot requirements
        print("skip first screen walk (%s)" % e.__class__.__name__)
        return
    sim.boot(network=False, ai='fake')
    try:
        import config
        from unittest.mock import patch
        from app.i18n.messages import get_message
        from app.core.sender import send_record_helper
        from tools.botsim import fake_telegram
        from app.service.podcast import catalog, podcast, subscription
        from lxml import etree
        send_record_helper.get_file_size_HTTP = lambda *a, **k: 9000000
        root = etree.fromstring(ET.tostring(ET.fromstring(FEED))).find('channel')
        podcast.podcast_info_query = lambda *a, **k: (root, {'itunesLink': None})
        subscription.get_rss_root = lambda *a, **k: root
        catalog.lookup = lambda *a, **k: ([{'feedUrl': 'https://feed.example/1', 'collectionName': 'Sim Show 1',
                                            'releaseDate': '2026-12-16T10:00:00Z'}], catalog.APPLE)

        def query(sql, *params):
            db = sqlite3.connect(config.db_path)
            try:
                rows = db.execute(sql, params).fetchall()
                db.commit()
                return rows
            finally:
                db.close()
        recent = datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%S+0000')
        for show in (1, 2):  # popular: three listeners and more
            query("INSERT INTO channels (id, name, rss_link, itunes_id, last_date) VALUES (?, ?, ?, ?, ?)",
                  700 + show, 'Sim Show %d' % show, 'https://feed.example/%d' % show, 4000 + show, recent)
            for listener in range(6 - show):
                query("INSERT OR IGNORE INTO users (telegramId, lang) VALUES (?, 'en')", 8600 + listener)
                query("INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (?, ?, 1)",
                      8600 + listener, 700 + show)
        followed = "SELECT count(*) FROM user_channel_cs WHERE user_telegram_id = %d AND channel_id = 701" % USER

        ann = sim.BotSim(user_id=USER, lang='en')
        step = ann.send('/start')
        screen = step.new[-1]
        assert not step.errors and '🪄' in screen.text, (step.errors, screen.text)
        names = screen.button_texts()
        assert 'search' in names[0].lower() and names[1:3] == ['▫️ Sim Show 1', '▫️ Sim Show 2'], names
        assert 'Skip' in names[-1] and len(names) == 4, names
        print("ok  the podcasts are under the intro at once")

        step = ann.tap('Sim Show 1', screen)
        assert not step.errors and step.edited and not step.unanswered_tap, step.errors
        ticked = step.edited[0]
        assert '✅ Sim Show 1' in ticked.button_texts() and any('(1)' in name for name in ticked.button_texts())
        assert '🪄' in ticked.text and query(followed)[0][0] == 1, "the intro stays, the show is followed"
        assert any("'source': 'welcome'" in str(event) for event in step.analytics), step.analytics
        sent = ann.deliver()
        assert not sent.errors and any(message.kind == 'audio' for message in sent.new), sent.texts
        flags = query("SELECT flags FROM users WHERE telegramId = ?", USER)[0][0]
        assert 'trial_pending' not in str(flags) or 'trial_pending": null' in str(flags), flags
        print("ok  a tick follows the show, its newest episode comes, the trial starts")

        step = ann.tap('Sim Show 1', ticked)
        assert not step.errors and query(followed)[0][0] == 0 and '🪄' in step.edited[0].text, step.errors
        step = ann.tap('Sim Show 1', step.edited[0])
        assert query(followed)[0][0] == 1, "a second tap leaves the show, a third follows it again"
        done = ann.tap('(1)', step.edited[0])
        assert not done.errors and 'Sim Show 1' in done.edited[0].text, done.errors
        print("ok  a second tap undoes it, Done names the show")

        # Telegram may send a message or a tap without who sent it: /search had no answer (2026-12-23)
        async def unknown(self):
            return None
        query("UPDATE users SET lang = 'ru' WHERE telegramId = ?", USER)
        with patch.object(fake_telegram.NewMessageEvent, 'get_sender', unknown), \
                patch.object(fake_telegram.CallbackEvent, 'get_sender', unknown), \
                patch.object(fake_telegram.FakeMessage, 'get_sender', unknown):
            step = ann.send('/search')
            assert not step.errors and step.new, step.errors
            russian = get_message('goBack', 'ru')
            assert russian in step.new[-1].button_texts(), step.new[-1].button_texts()
            step = ann.tap(russian, step.new[-1])
            assert not step.errors and step.edited and not step.unanswered_tap, step.errors
        assert query("SELECT lang FROM users WHERE telegramId = ?", USER)[0][0] == 'ru'
        print("ok  a sender Telegram did not name is answered, in the language the chat had")
    finally:
        sim.shutdown()


if __name__ == "__main__":
    main()
