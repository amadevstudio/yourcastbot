# -*- coding: utf-8 -*-
"""Podcasts advised to a person, walked in the bot (app/controller/builders/recommendModule.py): the menu's row says how
many are new; the list has them on top and brings an episode by its number; "not interested" removes one for good;
"pick more" adds; a podcast's page leads to the ones like it, two deep, and Back retraces every step; nobody the
section is closed to sees any of it.

Needs the bot's and botsim's requirements. Run from the repo root: python tools/botsim/test_recommendations.py
"""
import json
import os
import sys
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

USER, SHOWS = 8501, 30
FEED = """<rss><channel><title>Show %(n)d &amp; Co</title><link>https://show.example.com</link>
<item><title>Newest of %(n)d</title><guid>g%(n)d</guid><pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate>
<description>About it.</description><enclosure url="https://cdn.example.com/%(n)d.mp3" length="9000000" type="audio/mpeg"/></item>
</channel></rss>"""


def _assert(condition, label):
    if not condition:
        raise AssertionError(label)
    print('ok  ' + label)


def main():
    try:
        from tools.botsim import sim
    except Exception as e:  # CI has no bot requirements
        print("skip recommendations walk (%s)" % e.__class__.__name__)
        return
    sim.boot(network=False, ai='fake')
    try:
        walk(sim)
    finally:
        sim.shutdown()
    print("all recommendation walks passed")


def world(sim):
    """Thirty shows with an episode each, forty people who follow a few of them, a night's count over it."""
    import config
    from lxml import etree
    from app.controller.builders import podcastModule
    from app.core.sender import send_record_helper
    from app.jobs import recommendations as job
    from app.service.podcast import listening, podcast
    from app.service.recommend import catalogue
    from db.connection import connect_sqlite

    feeds = {n: etree.fromstring((FEED % {'n': n}).encode()).find('channel') for n in range(1, SHOWS + 1)}

    def answer(query, *args, **kwargs):
        number = int(query.get('id') or str(query.get('rss_link')).rsplit('/', 1)[-1]) % 1000
        return feeds[number], {'itunesLink': None, 'lastDate': '2026-12-16', 'itunesData': {'genres': ['Technology']}, 'feedUrl': 'https://feed.example/%d' % number}

    podcast.podcast_info_query = answer
    podcastModule.app.service.podcast.podcast.podcast_info_query = answer
    send_record_helper.get_file_size_HTTP = lambda *a, **k: 9000000
    c = connect_sqlite(config.db_path)
    with c:
        c.execute("INSERT OR IGNORE INTO genres (id, name) VALUES (1,'technology'),(2,'news'),(3,'history')")
        for n in feeds:
            c.execute("INSERT INTO channels (id, itunes_id, name, rss_link, last_date) VALUES (?,?,?,?,?)",
                      (n + 100, 1000 + n, 'Show %d & Co' % n, 'https://feed.example/%d' % n, datetime.now().isoformat()))
            c.execute('INSERT INTO genre_to_podcast (podcast_id, genre_id) VALUES (?,?)', (n + 100, n % 3 + 1))
        for person in range(9000, 9040):
            c.execute("INSERT INTO users (telegramId, lang) VALUES (?, 'en')", (person,))
            for show in {1, person % SHOWS + 1, person * 7 % SHOWS + 1, person * 3 % SHOWS + 1}:
                c.execute('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (?,?,1)', (person, show + 100))
    c.close()
    for n, feed_root in feeds.items():
        listening.remember_latest(feed_root, {'id': n + 100, 'name': 'Show %d' % n})
    config.creatorId, config.recommendations = USER, 'creator'
    catalogue.forget()
    job.night()


def texts(message):
    return [b['text'] for row in message.buttons for b in row]


def walk(sim):
    import config
    from app.service.recommend import feed
    from db import recommendations as people
    user = sim.BotSim(user_id=USER, lang='en')
    user.send('/start')
    world(sim)

    menu = user.send('/menu')
    _assert(any(text.startswith('✨ For you') for text in texts(menu.new[-1])), "the menu has the row")
    feed.prepare(people.chat(USER), 'en')
    menu = user.send('/menu')
    _assert('✨ For you · 5 🆕' in texts(menu.new[-1]), "and says how many wait: %s" % feed.FIRST)

    step = user.tap('For you')
    screen = (step.new + step.edited)[-1]
    _assert(not step.errors and not step.new and '🆕 New' in screen.text and 'Seen before' not in screen.text
            and screen.text.count('Newest of') == 5, "the menu becomes the list: five new ones with their episodes")
    _assert('Popular with listeners' in screen.text and 'Show 1 &amp; Co</b>' in screen.text,
            "somebody who follows nothing yet is told the truth, names are text")
    _assert([b['text'] for b in screen.buttons[0]] == ['🎧 %d' % n for n in range(1, 6)] and 'Menu' in screen.buttons[-1][1]['text'], "a number for each, then what else can be done, then the menu")
    _assert(all(len(b['callback_data'].encode()) <= 64 for row in screen.buttons for b in row), "every button within 64 bytes")
    _assert(json.loads(screen.buttons[0][0]['callback_data'])['s'] == 'fy', "a tap says where it was made")
    _assert(feed.unseen(people.chat(USER)) == 0, "drawn is seen")

    played = user.tap('🎧 2')
    _assert(played.handlers == ['action_processor(recs, rec)'] or 'rec' in str(played.handlers), "a number is the ordinary Listen button")
    came = user.deliver()
    _assert(not came.errors and any(m.kind == 'audio' for m in came.new), "the episode comes")

    hiding = user.tap('Not interested', message=screen)
    shown = (hiding.new + hiding.edited)[-1]
    _assert([b['text'] for b in shown.buttons[0]] == ['🙈 %d' % n for n in range(1, 6)], "the numbers remove now")
    gone = json.loads(shown.buttons[0][0]['callback_data'])['i']
    removed = user.tap('🙈 1', message=shown)
    shown = (removed.new + removed.edited)[-1]
    _assert(removed.toasts == ['We will not suggest it again.'] or 'We will not suggest it again.' in str(removed.toasts), "it says so")
    _assert(shown.text.count('Newest of') == 4 and len(shown.buttons[0]) == 4, "and it is gone, four are left")

    done = user.tap('Done', message=shown)
    listed = (done.new + done.edited)[-1]
    more = user.tap('Pick more', message=listed)
    page = (more.new + more.edited)[-1]
    _assert(not more.errors and page.text.count('Newest of') == 5, "more are picked, the page where they begin")
    _assert(gone not in {row['show_id'] for row in people.rows_of(people.chat(USER)) if not row['hidden_at']}, "the removed one is not among them")
    for _ in range(9):
        more = user.tap('Pick more', message=page)
        if not (more.new + more.edited):
            break
        page = (more.new + more.edited)[-1]
    _assert('That is all for now' in str(more.toasts), "when the good ones are over it says so")

    back = user.tap('Menu', message=page)
    _assert(any('✨ For you' in text for text in texts((back.new + back.edited)[-1])), "Back is the menu")

    # a podcast's page, the ones like it, one of them, the ones like that, and all the way back

    def page_of(step):
        assert not step.errors, step.errors
        return next(m for m in reversed(step.new + step.edited) if m.buttons)  # a page is its text and its cover

    user.send('/menu')
    one = page_of(user.tap_data(json.dumps({'tp': 'podcast', 'id': 102})))
    _assert('✨ Similar podcasts' in texts(one), "a podcast's page leads to the ones like it")
    alike = page_of(user.tap('Similar podcasts', message=one))
    _assert('Similar to Show 2 &amp; Co' in alike.text and alike.buttons[-1][0]['text'] == 'Back', "it says like what, and has Back")
    first = json.loads(alike.buttons[0][0]['callback_data'])
    _assert(first['tp'] == 'podcast' and first['id'] not in (102, gone) and first['s'] == 'sim', "each opens its page; not itself, not the removed")
    others = page_of(user.tap('Pick more', message=alike))
    _assert(texts(others)[:5] != texts(alike)[:5] and 'Similar to Show 2 &amp; Co' in others.text, "others of the same")
    two = page_of(user.tap_data(json.dumps(first)))
    plain = 'Show %d & Co' % (first['id'] - 100)
    deeper = page_of(user.tap('Similar podcasts', message=two))
    _assert('Similar to %s' % plain.replace('&', '&amp;') in deeper.text, "and the ones like that one")
    third = json.loads(deeper.buttons[0][0]['callback_data'])
    page_of(user.tap_data(json.dumps(third)))
    seen = [' / '.join(user.tap_data(json.dumps({'tp': 'bck'})).texts) for _ in range(4)]
    for part, label in zip(('Similar to %s' % plain, plain, 'Similar to Show 2 & Co', 'Show 2 & Co'),
                           ("Back: the list of the second", "its podcast", "the list of the first", "the first podcast")):
        _assert(part in seen.pop(0), label)

    other = sim.BotSim(user_id=8502, lang='en')
    other.send('/start')
    menu = other.send('/menu')
    _assert(not any('For you' in text for text in texts(menu.new[-1])), "closed to everybody else: no row in the menu")
    config.recommendations = 'off'
    menu = user.send('/menu')
    _assert(not any('For you' in text for text in texts(menu.new[-1])), "switched off: to nobody at all")


if __name__ == '__main__':
    main()
