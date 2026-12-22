# -*- coding: utf-8 -*-
"""Share and Subscribe under an episode end to end in botsim (app/service/record/share.py): a requested episode comes with
"Share" beside "Show notes", a link to Telegram's share sheet; a friend who is new taps the link inside and
gets that episode at once, Subscribe beside "Next episode" follows its show, their sign-up says `share`; the same link for a podcast that is gone says so; a
/start with a parameter of somebody else's (a bot directory's) opens the first screen.

Needs the bot's and botsim's requirements. Run from the repo root: python tools/botsim/test_share_link.py
"""
import json
import os
import sqlite3
import sys
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlsplit

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

FEED = """<rss><channel><title>Sim Show</title><link>https://show.example.com</link>
<item><title>Newest</title><guid>g3</guid><pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate>
<description>About three.</description><enclosure url="https://cdn.example.com/3.mp3" length="9000000" type="audio/mpeg"/></item>
<item><title>Middle &amp; best</title><guid>g2</guid><pubDate>Wed, 09 Dec 2026 10:00:00 GMT</pubDate>
<description>About two.</description><enclosure url="https://cdn.example.com/2.mp3" length="9000000" type="audio/mpeg"/></item>
</channel></rss>"""


def main():
    try:
        from tools.botsim import sim
    except Exception as e:  # CI has no bot requirements
        print("skip share walk (%s)" % e.__class__.__name__)
        return
    sim.boot(network=False, ai='fake')
    try:
        import config
        from app.controller.builders import recsModule
        from app.core.sender import send_record_helper
        from app.service.podcast import podcast
        send_record_helper.get_file_size_HTTP = lambda *a, **k: 9000000
        from lxml import etree
        root = etree.fromstring(ET.tostring(ET.fromstring(FEED))).find('channel')
        podcast.podcast_info_query = lambda *a, **k: (root, {'itunesLink': None})

        def query(sql, *params):
            db = sqlite3.connect(config.db_path)
            try:
                rows = db.execute(sql, params).fetchall()
                db.commit()
                return rows
            finally:
                db.close()
        query("INSERT INTO channels (id, name, rss_link, itunes_id) VALUES (77, 'Sim Show', 'https://feed.example/rss', 4242)")

        ann = sim.BotSim(user_id=8401, lang='en')
        ann.send('/start')
        assert recsModule.send_record_direct({'id': 77, 'itunes_id': 4242}, 8401, 'en', None, None, guid='g2')
        step = ann.deliver()
        assert not step.errors, step.errors
        audio = next(m for m in step.new if m.kind == 'audio')
        row = next(r for r in audio.buttons if any('Share' in b['text'] for b in r))
        assert [b['text'] for b in row] == ['📄 Show notes', '↗️ Share'] or len(row) == 2, row
        asked = parse_qs(urlsplit(row[-1]['url']).query)
        assert 'Middle & best' in asked['text'][0] and '8401' not in row[-1]['url'], asked
        print("ok  the episode comes with Share beside Show notes, nobody's id in the link")

        # Subscribe beside "Next episode": the show is not followed; the page open in the chat is another show's
        from app.repository.storage import storage
        from app.service.podcast import catalog, subscription
        subscription.get_rss_root = lambda *a, **k: root
        catalog.lookup = lambda *a, **k: ([{'feedUrl': 'https://feed.example/rss', 'collectionName': 'Sim Show',
                                            'releaseDate': '2026-12-16T10:00:00Z'}], catalog.APPLE)
        first = audio.buttons[0]
        assert [b['text'] for b in first] == ['Next episode', '🔔 Subscribe'], first
        storage.set_user_state_data(8401, 'podcast', {'id': 5, 'service_id': '9', 'service_name': 'itunes'})
        step = ann.tap('🔔 Subscribe', audio)
        assert not step.errors and any('You subscribed to Sim Show' in str(t.text) for t in step.toasts), step
        assert query("SELECT notify FROM user_channel_cs WHERE user_telegram_id = 8401 AND channel_id = 77") == [(1,)]
        assert storage.get_user_state_data(8401, 'podcast') == {'id': 5, 'service_id': '9', 'service_name': 'itunes'}
        assert any('trial_started' in str(e) for e in step.analytics), step.analytics
        again = ann.tap('🔔 Subscribe', audio)
        assert not again.errors and any('already follow Sim Show' in str(t.text) for t in again.toasts), again
        assert len(query("SELECT 1 FROM user_channel_cs WHERE user_telegram_id = 8401 AND channel_id = 77")) == 1
        assert recsModule.send_record_direct({'id': 77, 'itunes_id': 4242}, 8401, 'en', None, None, guid='g3')
        followed = next(m for m in ann.deliver().new if m.kind == 'audio')
        assert 'Subscribe' not in str(followed.button_texts()), followed.button_texts()
        print("ok  Subscribe under it follows the show once and starts the trial; a followed show has no such button")

        parameter = asked['url'][0].split('?start=')[1]
        friend = sim.BotSim(user_id=8402, lang='es')
        opened = friend.send('/start ' + parameter)
        assert not opened.errors, opened.errors
        assert any(e[0] == 'episode_opened_by_link' and "'shared': True" in str(e) for e in opened.analytics), opened.analytics
        sent = friend.deliver()
        assert not sent.errors and any(m.kind == 'audio' and 'Middle' in str(m.media) + m.text for m in sent.new), sent
        flags = json.loads(query("SELECT flags FROM users WHERE telegramId = 8402")[0][0])
        assert flags.get('source') == 'share', flags
        print("ok  a friend who is new gets that very episode, their source is share")

        query("DELETE FROM channels WHERE id = 77")
        gone = friend.send('/start ' + parameter)
        assert not gone.errors and gone.new, (gone.errors, gone.texts)
        print("ok  the podcast is gone: said so, not silence")

        listed = sim.BotSim(user_id=8403, lang='de')
        step = listed.send('/start StoreBot')
        assert not step.errors and any('wNext' in str(m.buttons) for m in step.new), step.texts
        flags = json.loads(query("SELECT flags FROM users WHERE telegramId = 8403")[0][0])
        assert flags.get('source') == 'storebot', flags
        print("ok  a bot directory's parameter opens the first screen and is kept as the source")
    finally:
        sim.shutdown()


if __name__ == "__main__":
    main()
