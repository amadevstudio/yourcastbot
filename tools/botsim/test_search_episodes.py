# -*- coding: utf-8 -*-
"""Search end to end in botsim: a topic typed by a newcomer brings the shows and, under them, the episodes about
it; a tap on one sends its audio; "More episodes" is the same message and Podcasts brings the shows back; a query with
episodes only shows those; a Spotify episode link opens its show and sends the episode; one the catalog does not
have by that name is a search by the name, one Spotify does not explain says why; a text typed on a screen with
no input of its own (a podcast's page, settings) is a search, never silence.

Needs the bot's and botsim's requirements. Run from the repo root: python tools/botsim/test_search_episodes.py
"""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

USER = 8501
SPOTIFY = 'https://open.spotify.com/episode/a1B2c3D4e5F6g7H8i9J0k1?si=x'
FEED = """<channel><title>Sim Show</title><link>https://show.example.com</link>
<item><title>Newest</title><guid>g3</guid><pubDate>Wed, 16 Dec 2026 10:00:00 GMT</pubDate>
<enclosure url="https://cdn.example.com/3.mp3" length="9000000" type="audio/mpeg"/></item>
<item><title>Episode 2</title><guid>g2</guid><pubDate>Wed, 09 Dec 2026 10:00:00 GMT</pubDate>
<enclosure url="https://cdn.example.com/2.mp3" length="9000000" type="audio/mpeg"/></item></channel>"""


def show(cid, name):
    return {'collectionId': cid, 'collectionName': name, 'feedUrl': 'https://feed.example/%s' % cid, 'trackCount': 3,
            'collectionViewUrl': 'https://podcasts.apple.com/us/podcast/id%s' % cid, 'releaseDate': '2026-12-16T10:00:00Z'}


def episode(n):
    return {'trackId': 10 ** 12 + n, 'trackName': 'Episode %d' % n, 'episodeGuid': 'g%d' % n, 'collectionId': 4242,
            'collectionName': 'Sim Show'}


def main():
    try:
        from tools.botsim import sim
    except Exception as e:  # CI has no bot requirements
        print("skip search walk (%s)" % e.__class__.__name__)
        return
    sim.boot(network=False, ai='fake')
    try:
        from lxml import etree
        from app.core.sender import send_record_helper
        from app.controller.builders import recsModule, searchModule
        from app.repository.storage import storage
        from app.service.podcast import catalog, podcast, spotify
        send_record_helper.get_file_size_HTTP = lambda *a, **k: 9000000
        root = etree.fromstring(FEED)
        podcast.podcast_info_query = lambda *a, **k: (root, {'itunesLink': None})
        recsModule.Thread = _Now  # the send off the worker, in place
        shows = {'dopamine': [show(4242, 'Sim Show'), show(5, 'Other')], 'Lonely Show': [show(6, 'Lonely Show Extra')]}
        catalog.search = lambda term, *a, **k: {'resultCount': len(shows.get(term, [])), 'results': shows.get(term, [])}
        catalog.search_episodes = lambda term, *a, **k: [episode(n) for n in range(2, 9)] if term in (
            'dopamine', 'rare guest') else []
        opened = []
        real_page = searchModule.channel_query
        searchModule.channel_query = lambda data: opened.append(json.loads(data['message'].text))

        user = sim.BotSim(user_id=USER, lang='en')
        user.send('/start')
        step = user.send('dopamine')
        assert not step.errors, step.errors
        screen = step.new[-1]
        texts = screen.button_texts()
        assert texts[0].startswith('Sim Show') and texts[1].startswith('Other'), texts
        assert texts[2:6] == ['🎧 Episode 2 – Sim Show', '🎧 Episode 3 – Sim Show', '🎧 Episode 4 – Sim Show',
                              '🎧 More episodes'], texts
        assert '🎧 are single episodes' in screen.text and any('Menu' in t for t in texts), (screen.text, texts)
        assert "'shows': 2" in str(step.analytics) and 'dopamine' not in str(step.analytics), step.analytics
        print("ok  a topic: the shows, then three episodes about it; the query itself is not counted anywhere")

        more = user.tap('More episodes', screen)
        assert not more.errors and more.edited and not more.new, (more.errors, more.texts)
        page = more.edited[-1]
        assert len([t for t in page.button_texts() if t.startswith('🎧')]) == 7, page.button_texts()
        back = user.tap('❮ Podcasts', page)
        assert not back.errors and back.edited[-1].button_texts()[0].startswith('Sim Show'), back.texts
        print("ok  more episodes in the same message, and the shows again")

        tap = user.tap('🎧 Episode 2', back.edited[-1])
        assert not tap.errors and tap.toasts, (tap.errors, tap.texts)
        sent = user.deliver()
        assert not sent.errors and any(m.kind == 'audio' and 'Episode 2' in m.text for m in sent.new), sent.texts
        print("ok  a tap on an episode sends that episode")

        only = user.send('rare guest')
        screen = only.new[-1]
        assert not only.errors and screen.button_texts()[0].startswith('🎧') and '❮ Podcasts' not in str(
            screen.button_texts()) and 'Back' in screen.button_texts()[-1], screen.button_texts()
        print("ok  no show by that name: the episodes, not 'nothing found'")
        nothing = user.send('zzzz')
        assert not nothing.errors and 'Nothing found' in str(nothing.texts), nothing.texts
        print("ok  neither: nothing found, as before")

        spotify.describe = lambda link, *a: spotify.Named('Sim Show', 'Episode 2')
        catalog.search = lambda term, *a, **k: {'resultCount': 1, 'results': [show(4242, 'Sim Show')]}
        catalog.episodes = lambda *a, **k: [episode(2)]
        step = user.send(SPOTIFY)
        assert not step.errors and opened == [{'sId': 4242, 'sName': 'itunes'}], (step.errors, opened)
        assert storage.get_user_states(USER)[-1] == 'podcast'
        print("ok  a Spotify episode: its show's page opens")
        again = user.deliver()
        assert not again.errors, again.errors
        assert any('Episode 2' in m.text for m in again.new if m.kind == 'audio'), again.texts
        print("ok  and the episode comes")

        spotify.describe = lambda link, *a: spotify.Named('Lonely Show', 'Pilot')
        catalog.search = lambda term, *a, **k: {'resultCount': len(shows.get(term, [])), 'results': shows.get(term, [])}
        step = user.send(SPOTIFY)
        assert not step.errors and step.new[-1].button_texts()[0].startswith('Lonely Show Extra'), step.texts
        assert storage.get_user_states(USER)[-1] == 'search' and len(opened) == 1
        print("ok  no podcast of exactly that name: a search by it, the person picks")

        spotify.describe = lambda link, *a: None
        step = user.send(SPOTIFY)
        assert not step.errors and 'outside Spotify' in step.new[-1].text and step.new[-1].buttons, step.texts
        print("ok  Spotify does not explain the link: said why, with Back")
        searchModule.channel_query = real_page

        # a text is never without an answer: a screen with no input of its own passes it to search
        from app.routes.routes import RouteMap, takes_text
        catalog.search = lambda term, *a, **k: {'resultCount': 1, 'results': [show(5, 'Other')]}
        screens = [route for route in RouteMap.ROUTES if not takes_text(route)]
        assert 'podcast' in screens and 'setts' in screens and 'recs' not in screens and 'ask' not in screens, screens
        for screen in screens + ['a screen of the old bot', None]:
            storage.clear_user_storage(USER)
            storage.add_user_state(USER, 'menu')
            if screen is None:
                storage.clear_user_storage(USER)
            else:
                storage.add_user_state(USER, screen)
            step = user.send('some name')
            assert not step.errors and any('Other' in str(m.button_texts()) for m in step.new + step.edited), (
                screen, step.errors, step.texts)
        print("ok  a name typed on any of %d screens that ignored it is a search" % len(screens))
    finally:
        sim.shutdown()


class _Now:
    def __init__(self, target, args=(), daemon=None, **_):
        self._run = lambda: target(*args)

    def start(self):
        self._run()


if __name__ == "__main__":
    main()
