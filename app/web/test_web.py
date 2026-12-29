# -*- coding: utf-8 -*-
"""The web app: sign-in, accounts and their merging, the library over two stores, the bot's limits, the page.

Run from the repo root (the bot's requirements): python app/web/test_web.py
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from app.web import fixture  # noqa: E402

os.environ['YOURCAST_ROLE'] = 'web'  # as the supervisor starts it: what only the bot may do is refused here too
FOLDER = tempfile.mkdtemp(prefix='yc-web-test-')
config = fixture.prepare(FOLDER)

from fastapi.testclient import TestClient  # noqa: E402

from app.repository.storage import storage as bot_state  # noqa: E402
from app.service.ai import summary  # noqa: E402
from app.service.plan import features  # noqa: E402
from app.service.podcast import catalog, subscription  # noqa: E402
from app.service.record import request as record_request  # noqa: E402
from app.web import ask, latest, library, links, rich, server, shows, signin, site, throttle, top  # noqa: E402
from db import ai, usage  # noqa: E402
from db import web as storage  # noqa: E402
from db.connection import connect_sqlite  # noqa: E402
from lib.markup import safe_xml  # noqa: E402

GOOGLE, TELEGRAM = 'https://accounts.google.com', 'https://oauth.telegram.org'
PROVIDER = fixture.Provider()
FEEDS = {'https://feeds.example/one.xml': fixture.feed('one', 'One &amp;amp; Only'),
         'https://feeds.example/two.xml': fixture.feed('two', 'Two', 3),
         'https://feeds.example/private.xml': fixture.feed('private', 'Private', 2)}
SHOWS = {500: ('One & Only', 'https://feeds.example/one.xml'), 501: ('Two', 'https://feeds.example/two.xml')}
down = set()
looked = []  # the lookups of the show without a feed
sent = []


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print('ok  %s' % label)


def sql(query, *params):
    conn = connect_sqlite(config.db_path)
    try:
        with conn:
            return conn.execute(query, params).fetchall()
    finally:
        conn.close()


def apple(number):
    name, feed_url = SHOWS.get(number, ('Show %d' % number, 'https://feeds.example/two.xml'))
    return {'collectionId': number, 'collectionName': name, 'artistName': 'Ann & Bob', 'feedUrl': feed_url,
            'collectionViewUrl': 'https://podcasts.apple.com/podcast/id%d' % number, 'trackCount': 3,
            'releaseDate': '2026-12-01T00:00:00Z', 'artworkUrl600': 'https://img.example/%d.jpg' % number,
            'genres': ['Podcasts', 'Comedy'], 'primaryGenreName': 'Comedy'}


def _again(url):
    raise AssertionError('following downloads the feed the page has just read: %s' % url)


def fake_network():
    def results(url, params, get=None):
        if 'catalog' in down:
            raise ConnectionError('made up')
        if params.get('entity') == 'podcastEpisode':
            return [{'trackId': 9001, 'trackName': 'Episode 64', 'episodeGuid': 'one-64', 'collectionId': 500,
                     'collectionName': 'One & Only'}]
        if 'term' in params:
            return [apple(500), apple(501)] if url == catalog.APPLE_SEARCH else []
        if str(params['id']) == '888':  # a show made for Apple alone
            looked.append(url)
            if url == catalog.INDEX_LOOKUP and 'index' in down:
                raise ConnectionError('made up')
            return [{key: value for key, value in apple(888).items() if key != 'feedUrl'}] if url == catalog.APPLE_LOOKUP else []
        return [apple(int(number)) for number in str(params['id']).split(',')]

    from app.service.podcast import podcast

    def feed(url, *args, **kwargs):
        body = None if url in down else FEEDS.get(url if '://' in url else 'https://' + url)
        if body is None:
            return False, podcast.FEED_STATUS_UNAVAILABLE, {}
        return safe_xml.feed(body).find('channel'), 'ok', {}

    catalog._results = results
    podcast.get_rss_root_with_status = feed
    subscription.get_rss_root = lambda url, cached=False: feed(url)[0] if cached else _again(url)
    record_request.outbox.enqueue_user_rec = lambda job: sent.append(job)


def init_data(user_id, at=None, token=fixture.TOKEN, **changes):
    fields = {'auth_date': str(int(time.time() if at is None else at)), 'query_id': 'q%s' % time.time_ns(),
              'user': json.dumps({'id': user_id, 'first_name': 'Ann', 'username': 'ann', 'language_code': 'ru'}), **changes}
    secret = hmac.new(b'WebAppData', token.encode(), hashlib.sha256).digest()
    check = '\n'.join('%s=%s' % item for item in sorted(fields.items()))
    return urlencode({**fields, 'hash': hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()})


class Browser:
    """A browser at the app: its cookies, its Origin."""

    def __init__(self, base='https://listen.example', dist=None, main=None):
        """`main`: the app's main address when this browser came to another of its own."""
        self.base, self.site = base, site.parse(base)
        app = server.create(main or base, dist or os.path.join(FOLDER, 'dist'), others=(base,) if main else ())
        self.http = TestClient(app, base_url=self.site.origin,
                               follow_redirects=False)

    def ask(self, method, path, body=None, origin=True, token=None):
        headers = {'Origin': self.site.origin} if origin is True else {'Origin': origin} if origin else {}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        return self.http.request(method, self.site.path + '/api' + path, json=body, headers=headers)

    def get(self, path, **kwargs):
        return self.ask('GET', path, **kwargs)

    def start(self, provider, add=False, return_to='/library'):
        answer = self.ask('POST', '/auth/%s/start' % provider, {'add': add, 'return_to': return_to})
        assert answer.status_code == 200, answer.text
        return {key: value[0] for key, value in parse_qs(urlsplit(answer.json()['url']).query).items()}

    def finish(self, provider, asked, claims, code='code', state=None):
        """The provider's redirect back, its token endpoint answering with these claims."""
        issuer = GOOGLE if provider == 'google' else TELEGRAM

        class Answer:
            status_code = 200

            @staticmethod
            def json():
                return {'id_token': claims if isinstance(claims, str) else PROVIDER.token(
                    issuer, **{'nonce': asked['nonce'], **claims})}

        posted = {}

        def post(url, timeout, auth, data):
            posted.update(data)
            return Answer
        finish = signin.finish
        server.signin.finish = lambda *args: finish(*args, post=post, get=keys)
        try:
            answer = self.http.get('%s/api/auth/%s/callback' % (self.site.path, provider),
                                   params={'state': state or asked['state'], 'code': code})
        finally:
            server.signin.finish = finish
        self.posted = posted
        return answer

    def sign_in(self, provider, add=False, **claims):
        return self.finish(provider, self.start(provider, add), claims)


def keys(url, timeout):
    class Answer:
        @staticmethod
        def raise_for_status():
            pass

        @staticmethod
        def json():
            return PROVIDER.keys
    return Answer


def refused(call) -> bool:
    try:
        call()
    except signin.SignInError:
        return True
    return False


def test_address():
    _assert(site.parse('https://a.example/listen/').base == 'https://a.example/listen/'
            and site.parse('https://a.example').base == 'https://a.example/', "an address with a path and without")
    for bad in ('listen.example', 'http://a.example', 'https://a.example/?x=1', 'https://u:p@a.example', ''):
        try:
            site.parse(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
    print("ok  a wrong address does not start the app, http is for localhost")
    _assert([site.local_path(path) for path in ('/show/i5', '//evil.example', 'https://evil.example', '/\\evil.example',
                                                '/a\nb', '')] == ['/show/i5', '/', '/', '/', '/', '/'],
            "after a sign-in only a path of the app is opened")


def test_mini_app_proof():
    now = time.time()
    person = signin.mini_app_person(init_data(7001), fixture.TOKEN)
    _assert(person == signin.Person('7001', 'Ann', '@ann', 'ru'), "the person Telegram signed")
    good = init_data(7001)
    _assert(refused(lambda: signin.mini_app_person(good.replace('7001', '7002'), fixture.TOKEN))
            and refused(lambda: signin.mini_app_person(init_data(7001, token='2:other'), fixture.TOKEN))
            and refused(lambda: signin.mini_app_person(good.split('&hash=')[0], fixture.TOKEN))
            and refused(lambda: signin.mini_app_person(good, '')), "forged: another id, another bot, no signature, no token")
    _assert(refused(lambda: signin.mini_app_person(good + '&user=%7B%22id%22%3A1%7D', fixture.TOKEN)), "a field given twice")
    _assert(refused(lambda: signin.mini_app_person(init_data(7001, at=now - signin.INIT_DATA_SECONDS - 5), fixture.TOKEN))
            and refused(lambda: signin.mini_app_person(init_data(7001, at=now + 600), fixture.TOKEN)), "too old, from the future")


def test_id_token():
    google = signin.providers(config)['google']
    telegram = signin.providers(config)['telegram']

    def read(provider=google, issuer=GOOGLE, **claims):
        return signin.read_id_token(provider, PROVIDER.token(issuer, **{'sub': 's', 'nonce': 'n', **claims}), 'n', get=keys)

    now = int(time.time())
    _assert(read()['sub'] == 's', "a token of the provider's key for us")
    _assert(refused(lambda: read(aud='other')) and refused(lambda: read(issuer='https://evil.example'))
            and refused(lambda: read(nonce='x')) and refused(lambda: read(nonce=None))
            and refused(lambda: read(exp=now - 120, iat=now - 900)) and refused(lambda: read(azp='other')),
            "refused: for another app, by another issuer, another attempt's, without a nonce, expired")
    other = fixture.Provider()
    _assert(refused(lambda: signin.read_id_token(google, other.token(GOOGLE, sub='s', nonce='n'), 'n', get=keys)),
            "refused: signed by another key")
    shared = PROVIDER.token(GOOGLE, key='a' * 40, algorithm='HS256', sub='s', nonce='n')
    _assert(refused(lambda: signin.read_id_token(google, shared, 'n', get=keys)), "refused: a shared secret for a key")
    _assert(read(telegram, TELEGRAM, nonce=None, id=7)['id'] == 7
            and refused(lambda: read(telegram, TELEGRAM, nonce='x', id=7)), "Telegram without a nonce, never with another's")
    _assert(signin.person_of(telegram, {'sub': '999', 'id': 7001, 'name': 'Ann'}).subject == '7001'
            and refused(lambda: signin.person_of(telegram, {'sub': '999'})), "Telegram's `id` is the chat, never its `sub`")
    _assert(signin.person_of(google, {'sub': '1', 'email': 'ann@mail.example'}).label == 'a***@mail.example',
            "an address is kept masked")


def test_browser_sign_in():
    browser = Browser()
    asked = browser.start('google')
    _assert(asked['redirect_uri'] == 'https://listen.example/api/auth/google/callback' and asked['code_challenge_method'] == 'S256'
            and asked['response_type'] == 'code', "the provider is asked for a code, with PKCE")
    answer = browser.finish('google', asked, {'sub': 'g1', 'name': 'Ann', 'email': 'ann@mail.example'})
    _assert(answer.status_code == 303 and answer.headers['location'] == 'https://listen.example/library', "back where it began")
    challenge = signin._b64(hashlib.sha256(browser.posted['code_verifier'].encode()).digest())
    _assert(challenge == asked['code_challenge'], "the verifier matches the challenge")
    cookie = next(value for value in answer.headers.get_list('set-cookie') if 'yc_session' in value)
    _assert(all(part in cookie for part in ('__Secure-', 'HttpOnly', 'Secure', 'SameSite=lax', 'Path=/')), "the cookie's rules")
    me = browser.get('/me').json()
    _assert(me['signed_in'] and me['identities'] == {'google': 'a***@mail.example'} and not me['chat'], "signed in, no chat")
    _assert(sql("SELECT COUNT(*) FROM users WHERE telegramId NOT IN (SELECT 0)")[0][0] == 0,
            "a person from Google is no user of the bot: its jobs never write to them")

    again = browser.finish('google', asked, {'sub': 'g1'})
    _assert('signin=expired' in again.headers['location'], "the same answer a second time signs nobody in")
    asked = browser.start('google')
    stranger = Browser()
    _assert('signin=expired' in stranger.finish('google', asked, {'sub': 'g1'}).headers['location']
            and not stranger.get('/me').json()['signed_in'], "an answer opened in another browser signs nobody in")
    _assert('signin=expired' in browser.finish('google', asked, {'sub': 'g1'}).headers['location'], "and is spent by that")
    asked = browser.start('google')
    sql('UPDATE web_logins SET created_at=created_at-?', storage.LOGIN_SECONDS + 5)
    _assert('signin=expired' in browser.finish('google', asked, {'sub': 'g1'}).headers['location'], "an answer too late")
    asked = browser.start('google')
    _assert('signin=expired' in browser.finish('telegram', asked, {'sub': 'g1'}).headers['location'], "another provider's answer")
    asked = browser.start('google')
    _assert('signin=cancelled' in browser.finish('google', asked, {}, code='').headers['location'], "refused at the provider")
    asked = browser.start('google')
    _assert('signin=failed' in browser.finish('google', asked, 'not.a.token').headers['location'], "a token that is none")

    _assert('Max-Age=%d' % storage.SESSION_SECONDS in browser.get('/me').headers.get('set-cookie', '')
            and 'set-cookie' not in Browser().get('/me').headers, "a visit renews the cookie, a guest has none")
    copy = browser.http.cookies.get('__Secure-yc_session')
    _assert(copy and not sql('SELECT 1 FROM web_sessions WHERE token_hash=?', copy), "the database keeps no token, its hash only")
    browser.ask('POST', '/auth/sign-out')
    browser.http.cookies.set('__Secure-yc_session', copy, domain='listen.example')
    _assert(not browser.get('/me').json()['signed_in'], "signed out: a copy of the cookie is dead too")


def test_mini_app_sign_in():
    browser = Browser()
    data = init_data(7100)
    answer = browser.ask('POST', '/auth/miniapp', {'init_data': data})
    token = answer.json()['token']
    _assert(answer.status_code == 200 and answer.json()['me']['identities'] == {'telegram': '@ann'}, "a Mini App signs in")
    _assert(browser.get('/me', token=token).json()['signed_in'] and not browser.get('/me').json()['signed_in'],
            "by its token, no cookie")
    _assert(browser.ask('POST', '/auth/miniapp', {'init_data': data}).status_code == 200, "an answer lost on the way: once more")
    sql('UPDATE web_init_data SET at=at-?', server.INIT_DATA_GRACE + 5)
    _assert(browser.ask('POST', '/auth/miniapp', {'init_data': data}).status_code == 401, "replayed later: refused")
    _assert(browser.ask('POST', '/auth/miniapp', {'init_data': data.replace('7100', '7101')}).status_code == 401, "forged: refused")
    sql('UPDATE web_sessions SET expires_at=1 WHERE token_hash=?', storage.digest(token))
    _assert(not browser.get('/me', token=token).json()['signed_in'], "a session past its time is none")


def test_origin():
    browser = Browser()
    browser.sign_in('google', sub='origin')
    body = {'lang': 'ru'}
    _assert(browser.ask('PATCH', '/me', body, origin='https://evil.example').status_code == 403
            and browser.ask('PATCH', '/me', body, origin=None).status_code == 403
            and browser.ask('PATCH', '/me', body).json()['lang'] == 'ru', "a write comes from the app's own origin only")
    _assert(Browser().ask('PUT', '/library/i500').status_code == 401, "a guest follows nothing")


def test_downloads_limit():
    """The number is the plan's; the app holds to it (web/src/lib/downloads.ts): the files never pass our server."""
    guest = Browser()
    _assert(guest.get('/me').json()['downloads'] == 3, "a guest keeps 3 episodes in the app")
    fixture.person(config, 7333)
    token = guest.ask('POST', '/auth/miniapp', {'init_data': init_data(7333)}).json()['token']

    def limit():
        return guest.get('/me', token=token).json()['downloads']

    def plan(tariff, hours):
        sql('UPDATE user_tariff_cs SET tariff_id=?, time_left=? WHERE uid=(SELECT id FROM users WHERE telegramId=7333)', tariff, hours)
    plan(0, 0)
    _assert(limit() == 3, "so does a chat without a plan")
    plan(3, 100)
    _assert(limit() is None, "a running plan: any number")
    features.save(features.TRIAL, {'web_downloads': 5})
    _assert(limit() == 5, "the admin's edit of a plan counts")
    features.save(features.TRIAL, {})
    plan(0, 0)
    _assert(limit() == 3, "the plan is over: 3 again")


def test_ai_choices():
    from app.service.ai import paid_models, preferences
    from app.service.studio import screens as studio
    browser = Browser()
    _assert(browser.get('/me/ai').status_code == 401, "a guest has no AI choices")
    browser.sign_in('google', sub='ai-choices')
    with patch.object(summary, 'enabled', lambda: True), patch.object(studio, 'enabled', lambda: True):
        _assert(browser.get('/me/ai').status_code == 404, "nor a person without a chat: they are the chat's")
        fixture.person(config, 7444)
        token = Browser().ask('POST', '/auth/miniapp', {'init_data': init_data(7444)}).json()['token']

        def ask(method, body=None):
            return browser.ask(method, '/me/ai', body, token=token)
        original = {'episodes': 'original', 'voice': 'original', 'studio': 'original'}
        _assert(ask('GET').json() == {'languages': original, 'auto': False, 'length': 'brief', 'models': None, 'plan': False},
                "nothing chosen: as the bot has it")
        changed = ask('PATCH', {'languages': {'voice': 'mine'}, 'auto': True, 'models': True}).json()
        flags = json.loads(sql('SELECT flags FROM users WHERE telegramId=7444')[0][0])
        _assert(changed['languages'] == {**original, 'voice': 'mine'} and changed['auto'] and changed['models'] is None
                and flags == {'voice_summary_language': 'mine', 'auto_summary': 1},
                "only what is sent changes, in the bot's own flags; no switch of better models without a paid plan")
        _assert(ask('PATCH', {'languages': {'voice': 'klingon'}}).status_code == 422
                and ask('PATCH', {'languages': {'nope': 'mine'}}).status_code == 422, "an unknown choice is refused")
        _assert(ask('PATCH', {'length': 'detailed'}).json()['length'] == 'detailed' and ask('PATCH', {'auto': True}).json()['length'] == 'detailed'
                and ask('PATCH', {'length': 'endless'}).status_code == 422, "an episode summary's length, the same way")
        with patch.object(paid_models, 'standing', lambda chat_id, database=None: paid_models.ON):
            _assert(ask('GET').json()['models'] is True and ask('PATCH', {'models': False}).status_code == 200, "a payer has it")
        _assert(json.loads(sql('SELECT flags FROM users WHERE telegramId=7444')[0][0])['paid_models'] == 0, "and turns it off")
        with patch.object(studio, 'enabled', lambda: False):
            _assert(list(preferences.read(7444).languages) == ['episodes', 'voice'], "links and files off: no such line")
    with patch.object(summary, 'enabled', lambda: False):
        _assert(browser.ask('GET', '/me/ai', token=token).status_code == 404, "AI off: none")


def test_two_addresses():
    main, second = 'https://listen.example', 'https://second.example'
    browser = Browser(second, main=main)
    _assert(browser.ask('POST', '/auth/miniapp', {'init_data': init_data(7200)}).status_code == 200,
            "the Mini App signs in at the app's second address")
    asked = browser.start('google')
    _assert(asked['redirect_uri'] == second + '/api/auth/google/callback', "a sign-in comes back to the address it left")
    answer = browser.finish('google', asked, {'sub': 'second'})
    body = {'lang': 'ru'}
    _assert(answer.headers['location'].startswith(second + '/') and browser.get('/me').json()['signed_in']
            and browser.ask('PATCH', '/me', body).status_code == 200, "and its session writes there")
    _assert(all(browser.ask('PATCH', '/me', body, origin=origin).status_code == 403
                for origin in (main, 'https://evil.example', second + '.evil.example', None)),
            "a page of any other address does not, the app's main one too")
    sites = site.parse_all(main, (second, main + '/'))
    _assert(site.for_browser(sites, second + '/') == [second + '/', main + '/']
            and site.for_browser(sites, '') == [main + '/', second + '/'],
            "a browser is sent to the address the settings prefer, the others stay a way in")
    _assert(len(sites) == 2 and site.at_host(sites, 'SECOND.example').origin == second
            and site.at_host(sites, 'evil.example').origin == main and site.at_host(sites, None).origin == main,
            "a host that is none of ours is taken for the main one")
    for others in (second, (second + '/listen',), ('http://localhost',), ('second.example',)):
        try:
            site.parse_all(main, others)
        except ValueError:
            continue
        raise AssertionError('taken: %r' % (others,))
    print("ok  another address has the main one's scheme and path")


def test_one_person_one_account():
    fixture.person(config, 7200, 'ru')
    browser = Browser()
    browser.sign_in('google', sub='both', name='Ann')
    for key in ('i500', 'i501'):
        _assert(browser.ask('PUT', '/library/' + key).json() == {'result': 'added'}, "followed on the web: %s" % key)
    first = browser.get('/shows/i500/episodes').json()['episodes'][0]['id']
    browser.ask('PUT', '/progress/i500/' + first, {'position': 10, 'duration': 600})
    phone = Browser()
    token = phone.ask('POST', '/auth/miniapp', {'init_data': init_data(7200)}).json()['token']
    phone.ask('PUT', '/progress/i500/' + first, {'position': 90, 'duration': 600}, token=token)
    _assert(phone.get('/library', token=token).json()['shows'] == [], "two accounts so far")

    moved = library.move_to_chat_later
    library.move_to_chat_later = lambda account_id: None
    answer = browser.sign_in('telegram', add=True, sub='x', id=7200, name='Ann', preferred_username='ann')
    library.move_to_chat_later = moved
    _assert('signin' not in answer.headers['location'], "Telegram added to the account signed in")
    me = browser.get('/me').json()
    _assert(set(me['identities']) == {'google', 'telegram'} and me['chat'], "one account, both ways in, the chat known")
    _assert(phone.get('/me', token=token).json() == me, "the phone stays signed in, to the same account")
    _assert(len(sql("SELECT DISTINCT account_id FROM web_identities WHERE subject IN ('both','7200')")) == 1
            and browser.get('/progress').json()[0]['position'] == 90, "merged: the newer listening position stays")
    account_id = sql("SELECT account_id FROM web_identities WHERE subject='both'")[0][0]
    _assert(library.move_to_chat(account_id) == 2 and storage.subs(account_id) == [], "its shows move into the chat")
    _assert(sorted(row['show_key'] for row in storage.chat_shows(7200)) == ['i500', 'i501']
            and len(browser.get('/library').json()['shows']) == 2, "they are the bot's subscriptions now, none twice")
    _assert(library.move_to_chat(account_id) == 0, "a second time moves nothing")

    other = Browser()
    other.sign_in('google', sub='both')
    _assert(other.get('/me').json() == me, "Google alone opens the same account")
    stranger = Browser()
    stranger.ask('POST', '/auth/miniapp', {'init_data': init_data(7201)})
    third = Browser()
    third.sign_in('telegram', sub='y', id=7201)
    _assert('signin=conflict' in third.sign_in('google', add=True, sub='both').headers['location']
            and third.get('/me').json()['identities'].keys() == {'telegram'}, "two Telegram accounts are never made one")
    same = Browser()
    same.sign_in('google', sub='same-mail', email='ann@mail.example')
    _assert(same.get('/me').json()['identities'].keys() == {'google'}, "an address in common merges nothing")


def test_shows():
    guest = Browser()
    show = guest.get('/shows/i500').json()
    _assert(show['title'] == 'One & Only' and show['author'] == 'Ann & Bob' and show['count'] == 65
            and show['genres'] == ['Comedy'] and show['followed'] is False, "a show's page for a guest")
    _assert(shows._image('http://img.example/a b.jpg') == 'https://img.example/a%20b.jpg' and shows._image('data:x') == '',
            "a cover is asked over https")
    _assert(show['description'] == [[{'text': 'About ', 'href': None}, {'text': 'us', 'href': 'https://show.example/x'}]],
            "its text and links, no script")
    listed = guest.get('/shows/i500/episodes').json()
    _assert(len(listed['episodes']) == shows.PAGE and listed['pages'] == 3 and listed['episodes'][0]['title'] == 'Episode 65'
            and listed['episodes'][0]['seconds'] == 605, "episodes, newest first, a page at a time")
    _assert(guest.get('/shows/i500/episodes?oldest_first=true').json()['episodes'][0]['title'] == 'Episode 1'
            and guest.get('/shows/i500/episodes?q=episode%2064').json()['count'] == 1, "oldest first, found by a word")
    episode = guest.get('/shows/i500/episodes/' + listed['episodes'][1]['id']).json()
    _assert(episode['title'] == 'Episode 64' and episode['next'] == listed['episodes'][0]['id']
            and all('javascript' not in str(span.get('href')) for line in episode['description'] for span in line),
            "an episode, the one after it, no javascript: link")
    from hashlib import sha256
    from app.service.record.helpers import get_record_uniq_id
    raw = safe_xml.feed(FEEDS['https://feeds.example/one.xml']).find('channel').find('item')
    _assert(listed['episodes'][0]['id'] == sha256(get_record_uniq_id(
        raw.findtext('guid'), raw.findtext('pubDate'), raw.findtext('title')).encode()).hexdigest()[
        :config.maxPodcastDateCallDataHexLen], "an episode is named as the bot's buttons name it")
    shows.DESCRIBED, described = 1, shows.DESCRIBED
    shows._shows.clear()
    try:
        _assert(guest.get('/shows/i500/episodes/' + listed['episodes'][1]['id']).json()['description'] == episode['description'],
                "an old episode's notes are read again")
    finally:
        shows.DESCRIBED = described
    found = guest.get('/search?q=one').json()
    _assert([item['show_key'] for item in found['shows']] == ['i500', 'i501']
            and found['episodes'][0]['episode'] == 'apple-9001', "search: shows and episodes")
    _assert(guest.get('/shows/i500/episodes/apple-9001').json()['title'] == 'Episode 64', "a found episode opens")
    _assert(guest.get('/search?q=https://podcasts.apple.com/us/podcast/x/id500').json()['open']
            == {'show': 'i500', 'episode': None}, "a link opens its show")
    _assert(guest.get('/shows/i500/episodes/' + '0' * 15).status_code == 404 and guest.get('/shows/x9').status_code == 422
            and guest.get('/nothing').status_code == 404, "what is not there")
    down.update({'catalog', 'https://feeds.example/two.xml'})
    _assert(guest.get('/shows/i777').status_code == 503, "a show that does not answer says so")
    down.clear()
    down.add('index')
    _assert(guest.get('/shows/i888').status_code == 503, "no feed at Apple, the other directory down: not said for sure")
    down.clear()
    _assert(guest.get('/shows/i888').status_code == 410 and guest.get('/shows/i888/episodes').status_code == 410,
            "a show without a public feed: 410, there is nothing to try again")
    before = len(looked)
    _assert(guest.get('/shows/i888').status_code == 410 and len(looked) == before, "kept: the catalogs are not asked again")
    sql("INSERT INTO channels (id, itunes_id, name, rss_link) VALUES (88, 888, 'Ours', 'https://feeds.example/gone.xml')")
    _assert(guest.get('/shows/i888').status_code == 503, "a feed we know that is silent: its host is down, not closed")
    sql('DELETE FROM channels WHERE id=88')


def test_private_show():
    sql("INSERT INTO channels (id, name, rss_link) VALUES (77, 'Private', 'https://feeds.example/private.xml')")
    fixture.person(config, 7300)
    sql('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (7300, 77, 1)')
    guest, owner, other = Browser(), Browser(), Browser()
    owner.sign_in('telegram', sub='a', id=7300)
    other.sign_in('google', sub='curious')
    _assert(owner.get('/shows/c77').json()['title'] == 'Private', "a show added by its feed opens for who follows it")
    _assert(guest.get('/shows/c77').status_code == 404 and other.get('/shows/c77').status_code == 404
            and other.ask('PUT', '/library/c77').status_code == 404, "and for nobody else, read already or not")
    _assert(not sql("SELECT 1 FROM web_shows WHERE show_key='c77'"), "its name is in no shared list")
    _assert(owner.get('/library').json()['shows'][0]['title'] == 'Private', "its owner sees it")


def test_feed_link():
    private, one = 'https://feeds.example/private.xml', 'https://feeds.example/one.xml'
    FEEDS['https://feeds.example/new.xml'] = fixture.feed('new', 'New', 2)
    fixture.person(config, 7310)
    guest, web, google = Browser(), Browser(), Browser()
    web.sign_in('telegram', sub='feed', id=7310)
    google.sign_in('google', sub='feed')
    _assert(guest.get('/search?q=' + one).json()['open'] == {'show': 'i500', 'episode': None},
            "a feed the catalog has opens the catalog's show")
    found = web.get('/search?q=https://feeds.example/new.xml').json()
    _assert(found['open'] is None and found['feed']['title'] == 'New' and guest.get(
        '/search?q=https://feeds.example/new.xml').json()['feed'] == found['feed'], "another one says what it is")
    _assert(guest.get('/search?q=https://feeds.example/nothing.xml').json()['feed'] is None, "no feed there: nothing")
    follow = lambda who, url: who.ask('POST', '/library/feed', {'url': url})
    _assert(follow(guest, private).status_code == 401 and follow(google, private).json()['result'] == 'no_chat'
            and follow(web, 'file:///etc/passwd').status_code == 422, "followed by a person with a chat, by a web address")
    added = follow(web, 'https://feeds.example/new.xml').json()
    _assert(added['result'] == 'added' and web.get('/shows/' + added['show_key']).json()['title'] == 'New'
            and guest.get('/shows/' + added['show_key']).status_code == 404, "followed, it opens, for its follower only")
    _assert(web.get('/search?q=https://feeds.example/new.xml').json()['open'] == {'show': added['show_key'], 'episode': None}
            and guest.get('/search?q=https://feeds.example/new.xml').json()['open'] is None, "the link opens it from then on")
    _assert(follow(web, private).json() == {'result': 'added', 'show_key': 'c77'}
            and len(sql("SELECT 1 FROM channels WHERE rss_link LIKE '%private.xml'")) == 1, "a channel we poll is not made twice")
    _assert(follow(web, one).json() == {'result': 'added', 'show_key': 'i500'}, "the catalog's show is followed as itself")
    number = config.max_subscriptions_without_tariff
    for more in range(number):
        sql('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (7310, ?, 1)', 9100 + more)
    FEEDS['https://feeds.example/more.xml'] = fixture.feed('more', 'More', 2)
    _assert(follow(web, 'https://feeds.example/more.xml').json() == {'result': 'limit', 'show_key': None}, "the free limit holds")


def test_trial_starts():
    """A newcomer's trial waits for a show of its own, wherever it is followed."""
    fixture.person(config, 7450, 'ru')
    sql("UPDATE users SET flags='{\"trial_pending\": 336}' WHERE telegramId=7450")
    chat = Browser()
    chat.sign_in('telegram', sub='t', id=7450)
    told = []
    with patch('lib.telegram.general.message_master.outer_sender', lambda chat_id, messages, *args: told.append((chat_id, messages))):
        _assert(chat.ask('PUT', '/library/i501').json() == {'result': 'added'}, "a newcomer follows a show on the web")
    hours = sql('SELECT time_left FROM user_tariff_cs WHERE tariff_id>0 AND uid=(SELECT id FROM users WHERE telegramId=7450)')
    _assert([row[0] for row in hours] == [336] and [chat_id for chat_id, _ in told] == [7450],
            "its trial starts there and the chat hears it")


def test_limits():
    limit = config.max_subscriptions_without_tariff
    web = Browser()
    web.sign_in('google', sub='many')
    account_id = sql("SELECT account_id FROM web_identities WHERE subject='many'")[0][0]
    for number in range(limit):
        storage.add_sub(account_id, 'i%d' % (6000 + number), limit)
    _assert(web.ask('PUT', '/library/i500').json() == {'result': 'limit'}, "the free number of shows, on the web too")

    fixture.person(config, 7400)
    chat = Browser()
    chat.sign_in('telegram', sub='b', id=7400)
    for number in range(limit + 1):
        sql('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (7400, ?, 1)', 8000 + number)
        sql('INSERT INTO channels (id, itunes_id, name) VALUES (?, ?, ?)', 8000 + number, 8000 + number, 'S%d' % number)
    _assert(chat.ask('PUT', '/library/i500').json() == {'result': 'limit'}, "a chat's limit is the bot's")
    sql('UPDATE user_tariff_cs SET tariff_id=3, time_left=100 WHERE uid=(SELECT id FROM users WHERE telegramId=7400)')
    with patch.dict(os.environ, YOURCAST_ROLE='bot'):
        bot_state.set_user_state_data(7400, 'podcast', {'id': 1, 'title': 'open in the chat'})
    _assert(chat.ask('PUT', '/library/i500').json() == {'result': 'added'}, "a plan lifts it, as in the bot")
    with patch.dict(os.environ, YOURCAST_ROLE='bot'):
        _assert(bot_state.get_user_state_data(7400, 'podcast')['title'] == 'open in the chat', "the page open in the chat stays")
    _assert(chat.ask('DELETE', '/library/i500').status_code == 204
            and 'i500' not in [row['show_key'] for row in storage.chat_shows(7400)], "and unfollowed")


def test_send():
    fixture.person(config, 7500, 'ru')
    web, chat = Browser(), Browser()
    web.sign_in('google', sub='no-chat')
    chat.sign_in('telegram', sub='c', id=7500)
    episodes = chat.get('/shows/i500/episodes').json()['episodes']
    path = '/shows/i500/episodes/%s/send'
    _assert(web.ask('POST', path % episodes[0]['id']).json()['result'] == 'no_chat' and not sent, "no chat: nowhere to send")
    _assert(chat.ask('POST', path % episodes[0]['id']).json()['result'] == 'queued', "an episode goes to the chat")
    job = sent[-1]
    _assert(job['action'] == 'rec' and job['user_id'] == 7500 and job['func_params']['link'] == episodes[0]['audio']
            and job['func_params']['utglangs'] == {7500: 'ru'} and job['func_params']['podcastInfo']['itunes_listed'],
            "as a click on it in the bot")
    for number in range(config.free_rec_per_week):
        usage.record_deliveries([7500], 'rec', 'https://cdn.example/made-up-%d.mp3' % number, 0)
    before = len(sent)
    answer = chat.ask('POST', path % episodes[1]['id']).json()
    _assert(answer['result'] == 'limit' and answer['limit'] == 'week' and answer['count'] == config.free_rec_per_week
            and answer['wait_seconds'] > 0 and len(sent) == before, "the free week is one for the bot and the web")


def questions_of(guest, web, chat, path, ref):
    asked, body = [], {'question': 'What about tea?'}
    answers = summary.answer, ask.show_ask.answer
    summary.answer = lambda text, title, show, question, model=None: asked.append(question) or ('Hot, 1:05.', 0.01)
    ask.show_ask.answer = lambda context, show, question, model=None: ('Tea [E3], more [E1].', 0.02)
    try:
        limit = config.ai_questions_per_day[3]
        sql("INSERT INTO payment_history (user_id, amount, status, service_type, invoice_id) "
            "SELECT id, 500, 'paid', 'telegramStars', 'web-ask' FROM users WHERE telegramId=7600")
        _assert(guest.ask('POST', path, body).status_code == 401 and web.ask('POST', path, body).json()['state'] == 'no_chat'
                and not asked and chat.ask('POST', path, {'question': ''}).status_code == 422, "a question: signed in, with a chat")
        may = chat.get('/questions').json()
        _assert(may['state'] == 'ok' and may['left'] == may['limit'] == limit, "as many a day as in the bot")
        answer = chat.ask('POST', path, body).json()
        _assert(answer['text'] == 'Hot, 1:05.' and answer['left'] == limit - 1 and asked == ['What about tea?']
                and usage.count_since(7600, 'ask', 0) == 1, "answered from the transcript and counted once, the bot's count")
        about = chat.ask('POST', '/shows/i500/ask', body).json()
        listed = [item['id'] for item in chat.get('/shows/i500/episodes').json()['episodes']]
        _assert(about['text'] == 'Tea [1], more [2].' and [item['id'] for item in about['cited']] == [listed[2], listed[0]]
                and about['transcripts'] == 2 and about['descriptions'] > 0, "about the whole show: the episodes it is from")
        other = path.replace(path.split('/')[4], listed[5])
        _assert(chat.ask('POST', other, body).json()['state'] == 'no_transcript', "an episode without a transcript: made first")

        def broken(*args, **kwargs):
            raise ConnectionError('made up')
        summary.answer = broken
        _assert(chat.ask('POST', path, body).json()['state'] == 'failed' and usage.count_since(7600, 'ask', 0) == 2
                and not ask._asking, "no answer: not counted, and the next one can be asked")
        ask._asking.add(7600)
        _assert(chat.ask('POST', path, body).json()['state'] == 'failed', "one question of a chat at a time")
        ask._asking.clear()
        for _ in range(limit):
            usage.record_ask(7600, ref, 0)
        _assert(chat.ask('POST', path, body).json()['state'] == 'limit' and chat.get('/questions').json() == {
            'state': 'limit', 'left': 0, 'limit': limit}, "past the day's questions: refused")
        _assert(web.ask('POST', '/shows/c1/ask', body).status_code == 404, "a show that is not theirs: no questions either")
    finally:
        summary.answer, ask.show_ask.answer = answers


def test_choices():
    fixture.person(config, 7990)
    web, chat = Browser(), Browser()
    web.sign_in('google', sub='chooser')
    chat.sign_in('telegram', sub='e', id=7990)
    _assert(chat.get('/shows/i500').json()['in_chat'] is None and chat.ask('PATCH', '/library/i500', {'mark': 5}).status_code == 404,
            "no mark for a show that is not followed")
    chat.ask('PUT', '/library/i500')
    web.ask('PUT', '/library/i500')
    _assert(chat.get('/shows/i500').json()['in_chat'] == {'files': True, 'mark': None} and web.get('/shows/i500').json()['in_chat'] is None,
            "followed in the chat: its choices are here")
    _assert(chat.ask('PATCH', '/library/i500', {'mark': 5}).json() == {'files': True, 'mark': 5}
            and chat.ask('PATCH', '/library/i500', {'files': False}).json() == {'files': False, 'mark': 5}
            and [tuple(row) for row in sql('SELECT notify, rate FROM user_channel_cs WHERE user_telegram_id=7990')] == [(0, 5)],
            "the bot's own mark and switch, each by itself")
    _assert(chat.ask('PATCH', '/library/i500', {'mark': 0}).json()['mark'] is None
            and chat.ask('PATCH', '/library/i500', {'mark': 6}).status_code == 422, "a mark taken back; six is none")


def test_ai():
    enabled, summary.enabled = summary.enabled, lambda: True
    try:
        fixture.person(config, 7600)
        guest, web, chat = Browser(), Browser(), Browser()
        web.sign_in('google', sub='reader')
        chat.sign_in('telegram', sub='d', id=7600)
        episode = chat.get('/shows/i500/episodes').json()['episodes'][2]
        path = '/shows/i500/episodes/%s/ai' % episode['id']
        ref = usage.episode_ref(episode['audio'])
        _assert(guest.get(path).status_code == 401 and web.ask('POST', path).json()['summary_state'] == 'no_chat'
                and chat.ask('POST', path).json()['summary_state'] == 'no_plan', "a new summary: signed in, with a chat, with a plan")
        sql('UPDATE user_tariff_cs SET tariff_id=3, time_left=100 WHERE uid=(SELECT id FROM users WHERE telegramId=7600)')
        _assert(chat.ask('POST', path).json()['summary_state'] == 'working' and chat.get(path).json()['summary_state'] == 'working'
                and chat.ask('POST', path).json()['summary_state'] == 'working', "asked for once")
        rows = sql('SELECT chat_id, seconds, kind FROM ai_requests WHERE ref=?', ref)
        _assert([tuple(row) for row in rows] == [(7600, episode['seconds'], ai.SUMMARY)], "charged its length to the plan's hours")
        ai.enqueue(7601, 'later', summary.ORIGINAL, 60)
        _assert(chat.get(path).json()['summary_progress'] == {'stage': 'queued', 'done': 0, 'total': 0, 'can_cancel': True}
                and ai.request_progress(7601, 'later', summary.ORIGINAL)['total'] == 1, "in the queue: how many are before it")
        from app.jobs import ai_watcher
        claimed = ai.claim()
        ai.begin(claimed['id'])
        ai_watcher.status_updater(claimed)('transcribe', 2, 5)
        _assert(chat.get(path).json()['summary_progress'] == {'stage': 'transcribe', 'done': 2, 'total': 5, 'can_cancel': False},
                "being made: part 2 of 5, as the chat's status line says")
        _assert(chat.ask('DELETE', path).json()['summary_state'] == 'working', "a model was asked: cancelled no more")
        sql('DELETE FROM ai_requests')
        chat.ask('POST', path)
        _assert(guest.ask('DELETE', path).status_code == 401 and web.ask('DELETE', path).status_code == 200
                and chat.get(path).json()['summary_state'] == 'working', "nobody else's to cancel")
        _assert(chat.ask('DELETE', path + '?kind=transcript').json()['summary_state'] == 'working', "nor by the other tab")
        _assert(chat.ask('DELETE', path).json()['summary_state'] == 'none' and ai.seconds_used(7600, 0) == 0
                and chat.ask('POST', path).json()['summary_state'] == 'working', "cancelled before that: no hours, and asked for again")
        sql('UPDATE ai_requests SET status_message=5 WHERE status="pending"')
        _assert(not chat.get(path).json()['summary_progress']['can_cancel'], "one with a line in the chat is cancelled there")
        sql('DELETE FROM ai_requests')
        ai.enqueue(7600, 'long', summary.ORIGINAL, 40 * 3600)
        other = '/shows/i500/episodes/%s/ai' % chat.get('/shows/i500/episodes').json()['episodes'][3]['id']
        _assert(chat.ask('POST', other).json()['summary_state'] == 'no_hours', "past the plan's hours: refused")
        sql('DELETE FROM ai_requests')
        published, server.library.summaryModule._feed_transcript = server.library.summaryModule._feed_transcript, lambda known: None
        _assert(chat.get(other).json()['transcript_state'] == 'none' and web.ask('POST', other + '?kind=transcript').json()['transcript_state'] == 'no_chat'
                and chat.ask('POST', other + '?kind=transcript').json()['transcript_state'] == 'working',
                "a transcript is asked for by itself, no summary with it")
        _assert(chat.get(other).json()['summary_state'] == 'none'
                and [tuple(row) for row in sql('SELECT kind, lang FROM ai_requests')] == [(ai.TRANSCRIPT, '')], "as the bot's button asks")
        server.library.summaryModule._feed_transcript = lambda known: ai.save_transcript(known['ref'], 'From the feed.', 'feed', 0.0) or known
        third = '/shows/i500/episodes/%s/ai?kind=transcript' % chat.get('/shows/i500/episodes').json()['episodes'][4]['id']
        _assert(web.ask('POST', third).json()['transcript_state'] == 'ready', "one the feed publishes is free and here at once")
        server.library.summaryModule._feed_transcript = published
        ai.save_summary(ref, summary.ORIGINAL, 'It is about tea.', 0.0)
        ai.save_transcript(ref, '[0:00] Hello. [1:05] Tea.', 'whisper', 0.0)
        _assert({key: value for key, value in web.get(path).json().items() if value} == {
                    'summary_state': 'ready', 'summary': 'It is about tea.', 'length': 'brief', 'transcript_state': 'ready'}
                and web.get(path.replace('/ai', '/transcript')).json()['text'].startswith('[0:00]'),
                "made already: free for anyone signed in, as in the bot")
        long = path + '?length=detailed'
        _assert(chat.get(long).json()['summary_state'] == 'none' and chat.ask('POST', long).json()['summary_state'] == 'working'
                and [tuple(row) for row in sql('SELECT lang FROM ai_requests WHERE ref=?', ref)] == [('original+detailed',)]
                and chat.get(path).json()['summary_state'] == 'ready', "the detailed one is asked for apart, the short one stays")
        ai.save_summary(ref, 'original+detailed', 'All about tea.', 0.0)
        sql('UPDATE users SET flags=json_set(COALESCE(flags, "{}"), "$.summary_length", "detailed") WHERE telegramId=7600')
        _assert(chat.get(path).json()['summary'] == 'All about tea.' and chat.get(path).json()['length'] == 'detailed'
                and chat.get(path + '?length=brief').json()['summary'] == 'It is about tea.', "the chat's choice first, the other when asked")
        sql('UPDATE users SET flags=json_remove(flags, "$.summary_length") WHERE telegramId=7600')
        sql('DELETE FROM ai_requests')
        redo = path + '?redo=true'
        _assert(chat.ask('POST', redo).json()['summary_state'] == 'ready' and not sql('SELECT 1 FROM ai_requests'),
                "made by today's code: nothing to make anew")
        for table in ('ai_summaries', 'ai_transcripts'):
            sql('UPDATE %s SET created_at=1 WHERE ref=?' % table, ref)
        state = chat.get(path).json()
        _assert(state['summary_old'] and state['transcript_old'] and state['summary'] == 'It is about tea.',
                "made by older code: here as before, and it says so")
        _assert(web.ask('POST', redo).json()['summary_state'] == 'no_chat', "made anew in a chat with a plan only")
        state = chat.ask('POST', redo).json()
        _assert(state['summary_state'] == 'ready' and state['summary'] and state['summary_progress']['stage'] == 'queued'
                and chat.ask('POST', redo).json()['summary_state'] == 'ready'
                and [tuple(row) for row in sql('SELECT kind, seconds FROM ai_requests')] == [(ai.SUMMARY, 0)],
                "made anew once, for no hours, the old one there meanwhile")
        published, server.library.summaryModule._feed_transcript = server.library.summaryModule._feed_transcript, lambda known: 1 / 0
        sql('DELETE FROM ai_requests')
        state = chat.ask('POST', redo + '&kind=transcript').json()
        _assert(state['transcript_state'] == 'ready' and state['transcript_progress'] and not state['transcript_published']
                and [tuple(row) for row in sql('SELECT kind, seconds FROM ai_requests')] == [(ai.TRANSCRIPT, episode['seconds'])],
                "a transcript is charged as a new one")
        sql('DELETE FROM ai_requests')
        sql('UPDATE ai_transcripts SET source="feed" WHERE ref=?', ref)
        server.library.summaryModule._feed_transcript = lambda known: None
        _assert(chat.ask('POST', redo + '&kind=transcript').json()['transcript_state'] == 'failed' and not sql('SELECT 1 FROM ai_requests'),
                "the show's own is read from its feed again, never transcribed for hours")
        server.library.summaryModule._feed_transcript = published
        _assert(guest.get(path.replace('/ai', '/transcript')).status_code == 401, "not for a guest")
        named = web.get(path.replace('/ai', '/transcript.txt'))
        _assert(named.headers['content-disposition'].startswith('attachment;') and '[1:05] Tea.' in named.text.split('\n')
                and episode['audio'] in named.text and guest.get(path.replace('/ai', '/transcript.txt')).status_code == 401,
                "the transcript as the bot's file")
        files, real_send = [], library.summaryModule.send_document
        library.summaryModule.send_document = lambda chat_id, name, body, *args, **more: files.append((chat_id, name)) or True
        to_chat = path.replace('/ai', '/transcript/send')
        _assert(chat.ask('POST', to_chat).json()['sent'] and not web.ask('POST', to_chat).json()['sent']
                and [chat_id for chat_id, _ in files] == [7600], "the same file to the chat")
        library.summaryModule.send_document = real_send
        questions_of(guest, web, chat, path.replace('/ai', '/ask'), ref)
    finally:
        summary.enabled = enabled


def test_limits_in_turn():
    """Several requests at once never pass on the same last hour, click or free show."""
    enabled, summary.enabled = summary.enabled, lambda: True
    slow, pause = [], 0.05

    def slowly(module, name):
        real = getattr(module, name)
        slow.append((module, name, real))

        def checked(*args, **kwargs):
            found = real(*args, **kwargs)
            time.sleep(pause)  # between the check and what it allowed
            return found
        setattr(module, name, checked)

    def at_once(method, paths, state):
        with ThreadPoolExecutor(8) as pool:
            return [answer.json()[state] for answer in pool.map(lambda path: chat.ask(method, path), paths)]
    fixture.person(config, 7660)
    chat = Browser()
    chat.sign_in('telegram', sub='t', id=7660)
    episodes = chat.get('/shows/i501/episodes').json()['episodes'][:8]
    try:
        slowly(library.summaryModule, '_quota')
        slowly(record_request.free_limit, 'limit_hit')
        slowly(library.summaryModule, '_feed_transcript')
        sql('UPDATE user_tariff_cs SET tariff_id=3, time_left=100 WHERE uid=(SELECT id FROM users WHERE telegramId=7660)')
        hours = library.summaryModule.ai_quota.check(7660, 0).limit
        ai.enqueue(7660, 'before', summary.ORIGINAL, hours - max(item['seconds'] or 3600 for item in episodes))
        states = at_once('POST', ['/shows/i501/episodes/%s/ai' % item['id'] for item in episodes], 'summary_state')
        _assert(states.count('working') == 1 and states.count('no_hours') == len(episodes) - 1, "one summary on the last hour")
        sql('UPDATE user_tariff_cs SET tariff_id=0, time_left=0 WHERE uid=(SELECT id FROM users WHERE telegramId=7660)')
        usage_before = config.free_rec_per_week - 1
        for number in range(usage_before):
            usage.record_deliveries([7660], 'rec', 'https://cdn.example/click%d.mp3' % number, 0)
        real_queue = record_request.outbox.enqueue_user_rec
        slow.append((record_request.outbox, 'enqueue_user_rec', real_queue))
        record_request.outbox.enqueue_user_rec = lambda job: usage.record_deliveries([7660], 'rec', job['func_params']['link'], 0)
        results = at_once('POST', ['/shows/i501/episodes/%s/send' % item['id'] for item in episodes], 'result')
        _assert(results.count('queued') == 1 and results.count('limit') == len(episodes) - 1, "one episode on the week's last click")
    finally:
        summary.enabled = enabled
        for module, name, real in slow:
            setattr(module, name, real)
        sql('DELETE FROM ai_requests')


def test_share():
    """A Mini App shares a message of ours through Telegram's own dialog, for the person who asked only."""
    fixture.person(config, 7650)
    chat, web, guest, asked = Browser(), Browser(), Browser(), []
    chat.sign_in('telegram', sub='s', id=7650)
    web.sign_in('google', sub='sharer')
    real = server.links.apihelper._make_request
    server.links.apihelper._make_request = lambda token, method, **kwargs: asked.append((method, kwargs['params'])) or {'id': 'p1'}
    try:
        item = chat.get('/shows/i500/episodes').json()['episodes'][0]
        page = chat.get('/shows/i500/episodes/' + item['id']).json()
        path = '/shows/i500/share?episode=' + item['id']
        _assert(chat.ask('POST', path).json() == {'id': 'p1'} and chat.ask('POST', '/shows/i500/share').json() == {'id': 'p1'},
                "an episode and a show")
        (method, params), (_, of_show) = asked
        sent, show = json.loads(params['result']), json.loads(of_show['result'])
        _assert(method == 'savePreparedInlineMessage' and params['user_id'] == 7650
                and sent['reply_markup']['inline_keyboard'][0][0]['url'] == page['share']
                and '?start=podcastItunes_500' in show['reply_markup']['inline_keyboard'][0][0]['url'], "its button is the link shared before")
        named = server.links.message(server.shows.Show('i1', {'itunes_id': 1}, 'A <b>&amp; B', 'C<', '', '', '', [], []), None, 'fa')
        _assert(named['input_message_content']['message_text'].count('<b>') == 1
                and named['input_message_content']['link_preview_options'] == {'is_disabled': True}, "a feed's text is text")
        _assert(guest.ask('POST', path).status_code == 401 and web.ask('POST', path).json() == {'id': None} and len(asked) == 2,
                "not for a guest, nor without Telegram")

        def refuse(*args, **kwargs):
            raise RuntimeError('refused')
        server.links.apihelper._make_request = refuse
        _assert(chat.ask('POST', path).json() == {'id': None}, "Telegram refuses: the page has its link")
    finally:
        server.links.apihelper._make_request = real


def test_progress():
    browser = Browser()
    browser.sign_in('google', sub='listener')
    episode = browser.get('/shows/i501/episodes').json()['episodes'][0]
    path = '/progress/i501/' + episode['id']
    _assert(browser.ask('PUT', path, {'position': 61.5, 'duration': 600}).status_code == 204, "a position is kept")
    kept = browser.get('/progress').json()[0]
    _assert(kept['position'] == 61.5 and kept['title'] == episode['title'] and kept['audio'] == episode['audio']
            and browser.get('/shows/i501/episodes').json()['episodes'][0]['progress']['position'] == 61.5,
            "with what the player needs to go on")
    at = lambda: browser.get('/progress').json()[0]['position']
    browser.ask('PUT', path, {'position': 20, 'duration': 600, 'ago': 3600})
    _assert(at() == 61.5, "heard without a network an hour ago: the later one stays")
    browser.ask('PUT', path, {'position': 20, 'duration': 600, 'guest': True})
    _assert(at() == 61.5, "heard before signing in: the further one stays")
    browser.ask('PUT', path, {'position': 90, 'duration': 600, 'guest': True, 'ago': 3600})
    _assert(at() == 90, "the guest was further")
    browser.ask('PUT', path, {'position': 30, 'duration': 600})
    _assert(at() == 30, "gone back on purpose, now")
    browser.ask('PUT', path, {'position': 599, 'duration': 600, 'done': True})
    browser.ask('PUT', path, {'position': 40, 'duration': 600, 'guest': True})
    _assert(browser.get('/progress').json() == [], "a finished episode is not to go on with")
    _assert(browser.ask('PUT', path, {'position': -1}).status_code == 422
            and browser.ask('PUT', '/progress/i501/' + '0' * 15, {'position': 1}).status_code == 404, "no made-up positions")


def test_latest():
    from app.service.podcast import listening
    fixture.person(config, 7661)
    browser = Browser()
    browser.sign_in('telegram', sub='f', id=7661)
    browser.ask('PUT', '/library/i501')
    row = sql("SELECT id FROM channels WHERE itunes_id=501")[0]
    listening.remember_latest(safe_xml.feed(FEEDS['https://feeds.example/two.xml']).find('channel'), {'id': row[0], 'name': 'Two'})
    latest = browser.get('/library').json()['latest']
    _assert([(item['show_key'], item['title']) for item in latest] == [('i501', 'Episode 3')], "what the updater saw is new here")
    _assert(browser.get('/shows/i501/episodes/' + latest[0]['episode']).json()['title'] == 'Episode 3', "and it opens")


def test_latest_without_a_chat():
    browser = Browser()
    browser.sign_in('google', sub='alone')
    for key in ('i500', 'i501'):
        browser.ask('PUT', '/library/' + key)
    sql("DELETE FROM channel_episode")
    listed = browser.get('/library').json()
    _assert([item['title'] for item in listed['latest']] == ['Episode 65', 'Episode 3'] and not listed['refreshing'],
            "shows no chat follows have their newest episodes too, newest first")
    started, latest.threading.Thread = latest.threading.Thread, lambda target, args, daemon: type(
        'Now', (), {'start': lambda self: target(*args)})()
    try:
        sql('UPDATE web_latest SET checked_at=0')
        FEEDS['https://feeds.example/two.xml'] = fixture.feed('two', 'Two', 4)
        shows._shows.clear()
        _assert(browser.get('/library').json()['refreshing'], "an old one is read again when its follower comes")
        listed = browser.get('/library').json()
        _assert(not listed['refreshing'] and [item['title'] for item in listed['latest']] == ['Episode 65', 'Episode 4'],
                "and the new episode is here")
        storage.add_sub(sql("SELECT account_id FROM web_identities WHERE subject='alone'")[0][0], 'i777', 99)
        down.update({'catalog', 'https://feeds.example/two.xml'})
        browser.get('/library')
        down.clear()
        _assert(not browser.get('/library').json()['refreshing'], "a show that does not answer is not asked at every visit")
    finally:
        latest.threading.Thread = started
    _assert(latest.refresh(['i500']) == 1 and latest._refreshing.acquire(blocking=False) and latest.refresh(['i500']) == 0,
            "one refresh at a time")
    latest._refreshing.release()


def test_for_you():
    """Advised podcasts: the chat's list, the same as in the bot (the rules themselves: app/service/recommend/test_feed.py)."""
    from app.service.recommend import catalogue, feed
    from db import episodes, recommendations as people
    guest, browser = Browser(), Browser()
    fixture.person(config, 7850)
    browser.sign_in('telegram', sub='fy', id=7850)
    _assert(guest.get('/for-you').status_code == 401, "nobody's list for nobody")
    for number in range(8):  # shows people follow, each with an episode; the last has no audio known yet
        sql("INSERT INTO channels (id, itunes_id, name, last_date) VALUES (?,?,?,datetime('now'))", 900 + number, 800 + number, 'Advised %d' % number)
        sql("INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (?,?,1)", 79900 + number % 3, 900 + number)
        episodes.remember('Fresh &amp; new', 'Advised', {'tp': 'rec', 'id': 900 + number, 'dh_n': 'abc%d_1' % number}, channel_id=900 + number,
                          audio='https://cdn.example/%d.mp3' % number if number < 7 else None, latest_cursor='c')
    for person in range(79900, 79903):
        sql("INSERT INTO users (telegramId, lang) VALUES (?, 'en')", person)
    catalogue.forget()
    with patch.object(config, 'recommendations', 'off'):
        _assert(browser.get('/for-you').json() == {'open': False, 'personal': False, 'new': [], 'seen': []} and browser.get('/shows/i800/similar').json() == [],
                "closed: no section")
    with patch.object(config, 'recommendations', 'all'):
        found = browser.get('/for-you').json()
        first = found['new'][0]
        _assert(found['open'] and len(found['new']) == feed.FIRST and not found['seen'], "the first visit: five new ones")
        _assert(not found['personal'], "who follows nothing of their own is told that these are popular")
        _assert(first['title'] == 'Fresh & new' and first['show']['image'].startswith('https://img.example/')
                and first['audio'].startswith('https://cdn.example/') and first['reason'] == 'popular', "a cover, an episode to play, why")
        _assert(feed.unseen(people.chat(7850)) == feed.FIRST, "asked for is not seen")
        keys = [item['show']['show_key'] for item in found['new']]
        browser.ask('POST', '/for-you/seen', {'shows': keys[:3]})
        _assert(feed.unseen(people.chat(7850)) == feed.FIRST - 3, "what stood on the screen is: the bot's menu counts the same")
        browser.ask('PUT', '/for-you/hidden/' + keys[0])
        left = [item['show']['show_key'] for item in browser.get('/for-you').json()['new']]
        _assert(left == keys[1:], "not interested: gone, the others where they were")
        _assert(browser.ask('POST', '/for-you/more').json()['added'] > 0
                and [item['show']['show_key'] for item in browser.get('/for-you').json()['new']][:len(left)] == left, "more, below those")
        alike = [item['show']['show_key'] for item in browser.get('/shows/i%d/similar' % (800 + 5)).json()]
        _assert(keys[0] not in alike and 'i805' not in alike, "similar ones: without itself and what is not wanted")
        with patch.object(server.analytics_events, 'track') as told:
            browser.ask('PUT', '/library/i806?source=similar')
        _assert(('web_follow', {'source': 'similar'}) in [call.args[1:3] for call in told.call_args_list], "a follow says which list it came from")
        _assert(browser.ask('PUT', '/library/i806?source=elsewhere').status_code == 422, "of the lists there are")
        _assert(guest.get('/shows/i805/similar').status_code == 200, "a guest sees them too")
        _assert(browser.ask('PUT', '/for-you/hidden/c900').status_code == 204
                and browser.ask('POST', '/for-you/seen', {'shows': ['c900']}).status_code == 422, "a show by its feed is never here")
    sql('DELETE FROM channels WHERE id BETWEEN 900 AND 907')
    _assert(not people.rows_of(people.chat(7850)), "shows gone, their advice too")


def test_leaving():
    fixture.person(config, 7700)
    browser = Browser()
    browser.sign_in('telegram', sub='e', id=7700)
    browser.ask('PUT', '/library/i500')
    _assert(browser.ask('DELETE', '/me').status_code == 204 and not browser.get('/me').json()['signed_in'], "an account deleted")
    _assert(not sql("SELECT 1 FROM web_identities WHERE subject='7700'") and len(storage.chat_shows(7700)) == 1
            and sql('SELECT deleted_at FROM users WHERE telegramId=7700')[0][0] is None, "the chat and its shows stay")


def test_throttle():
    limiter = throttle.Throttle(2, 60)
    _assert([limiter.allow('a', 0), limiter.allow('a', 1), limiter.allow('a', 2), limiter.allow('b', 2), limiter.allow('a', 61)]
            == [True, True, False, True, True], "so many calls in so long, each visitor apart")
    _assert(throttle.address_key('2001:db8::1') == throttle.address_key('2001:db8::ffff'), "one home of IPv6 is one visitor")
    guests, server.guests = server.guests, throttle.Throttle(1, 60)
    try:
        browser = Browser()
        _assert([browser.get('/me').status_code, browser.get('/me').status_code] == [200, 429], "a guest is slowed down")
    finally:
        server.guests = guests


def test_rich():
    def text(source):
        return [''.join(span['text'] for span in line) for line in rich.paragraphs(source)]
    _assert(text('one\ntwo &amp; three') == ['one', 'two & three'] and text('<p>a<br>b</p><ul><li>c</li></ul>d') == ['a', 'b', 'c', 'd']
            and text(None) == [] and text('None') == [], "plain lines and paragraphs")
    _assert(rich.paragraphs('see https://a.example/x.')[0][1] == {'text': 'https://a.example/x', 'href': 'https://a.example/x'},
            "an address in the text is a link")
    _assert(text('<div>' * 5000 + 'deep' + '</div>' * 5000) in (['deep'], []) and text('<style>x</style><svg>y</svg>z') == ['z'],
            "a nest as deep as it likes, hidden parts left out")


def test_share():
    guest = Browser()
    first = guest.get('/shows/i500/episodes').json()['episodes'][0]['id']
    link = guest.get('/shows/i500/episodes/' + first).json()['share']
    _assert(guest.get('/shows/i500').json()['share'] == 'https://t.me/made_up_bot?start=podcastItunes_500'
            and link == 'https://t.me/made_up_bot?start=episodeItunes_500_%s_1_s' % first and len(link.split('start=')[1]) <= 64,
            "what is shared opens in the bot")
    from app.service.record import share
    own = share.start_parameter({'recordUniqId': 'x', 'id': None, 'service_name': 'itunes', 'service_id': 500})
    theirs, ours = own.split('_'), link.split('start=')[1].split('_')
    _assert(theirs[:2] + theirs[3:] == ours[:2] + ours[3:] and len(theirs[2]) == len(ours[2]),
            "written as the bot's own Share writes it")


def test_top():
    for listener, (one, two) in enumerate(((5, 4), (5, 3), (None, 5))):
        fixture.person(config, 7900 + listener, 'ru' if listener else 'en')
        for itunes, rate in ((500, one), (501, two)):
            sql('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify, rate) SELECT ?, id, 1, ? FROM channels WHERE itunes_id=?',
                7900 + listener, rate, itunes)
    sql('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify, rate) VALUES (7900, 77, 1, 5)')
    sql("INSERT INTO genres (id, name) VALUES (1, 'Comedy'), (2, 'News')")
    sql('INSERT INTO genre_to_podcast (podcast_id, genre_id) SELECT id, 1 FROM channels WHERE itunes_id IN (500, 501) OR id=77')
    sql('INSERT INTO genre_to_podcast (podcast_id, genre_id) SELECT id, 2 FROM channels WHERE itunes_id=501')
    guest = Browser()
    for kept in (top.shows, top.genres):
        kept.forget()
    listed = guest.get('/top').json()
    _assert([(item['show_key'], item['rate'], item['votes']) for item in listed['shows']] == [('i500', 5.0, 2), ('i501', 4.0, 3)]
            and not listed['more'], "the bot's chart by marks, a show added by its feed left out")
    names = {item['name']: item['id'] for item in guest.get('/top/genres?lang=ru').json()}
    _assert(len(names) == 2 and 'Comedy' not in names, "its genres, by their names in the language")
    _assert([item['show_key'] for item in guest.get('/top?genre=2').json()['shows']] == ['i501']
            and guest.get('/top?lang=ru&own=true').json()['shows'][0]['votes'] == 1, "a genre's chart, a language's own")
    _assert(guest.get('/top?page=2').json() == {'shows': [], 'more': False}, "past the end: nothing")


def test_kept_answers():
    asked = []
    many, catalog.lookup_many = catalog.lookup_many, lambda numbers: asked.append(list(numbers)) or [apple(500)]
    try:
        storage.remember_shows([{'show_key': 'i500', 'title': 'Old name', 'author': '', 'image': ''}])
        _assert(shows.cards(['i500'])[0]['title'] == 'Old name' and not asked, "a name and a cover known are not asked for")
        sql('UPDATE web_shows SET updated_at=updated_at-? WHERE show_key="i500"', shows.CARD_SECONDS + 5)
        _assert(shows.cards(['i500', 'i9999'], {'i9999': 'Gone'})[0]['title'] == 'One & Only' and len(asked) == 1, "a month later they are")
        _assert([card['title'] for card in shows.cards(['i500', 'i9999'], {'i9999': 'Gone'})] == ['One & Only', 'Gone'] and len(asked) == 1,
                "a show Apple does not list is not asked for at every visit")
    finally:
        catalog.lookup_many = many
    calls = []

    @shows.kept_for(60, most=2)
    def answer(value):
        calls.append(value)
        return value
    [answer(value) for value in (1, 1, 2, 3, 1)]
    _assert(calls == [1, 2, 3, 1], "an answer for everyone is counted once, the oldest goes when there are many")


def test_file_address():
    asked = []

    class Answer:
        def __init__(self, status, **headers):
            self.status_code, self.headers = status, headers
            self.is_redirect = status == 302

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

    class Session(Answer):
        def __init__(self):
            pass

        def get(self, url, **kwargs):
            asked.append((url, kwargs['headers']['Range'], kwargs['stream'], kwargs['allow_redirects']))
            return {'https://track.example/x.mp3': Answer(302, Location='/real.mp3'),
                    'https://track.example/real.mp3': Answer(206, **{'Content-Range': 'bytes 0-1/5000', 'Access-Control-Allow-Origin': '*'}),
                    'https://closed.example/x.mp3': Answer(200, **{'Content-Length': '70'}),
                    'https://loop.example/x.mp3': Answer(302, Location='/x.mp3')}.get(url, Answer(404))
    real, links.public_only.session = links.public_only.session, Session
    try:
        _assert(links.resolve('https://track.example/x.mp3', 'https://listen.example')
                == {'url': 'https://track.example/real.mp3', 'size': 5000, 'readable': True}
                and all(item[1:] == ('bytes=0-1', True, False) for item in asked), "the file behind a tracker, its first bytes asked only")
        _assert(links.resolve('https://closed.example/x.mp3', 'https://listen.example')['readable'] is False
                and links.resolve('https://loop.example/x.mp3', 'o') is None and links.resolve('https://gone.example/', 'o') is None,
                "a host that forbids reading, a loop, a file that is gone")
        links.SECONDS, seconds = -1, links.SECONDS
        _assert(links.resolve('https://track.example/x.mp3', 'o') is None and links._asking._value == links.AT_ONCE,
                "a chain of slow hosts is left, its place is free again")
        links.SECONDS = seconds
    finally:
        links.public_only.session = real
    guest = Browser()
    first = guest.get('/shows/i500/episodes').json()['episodes'][0]['id']
    resolve, links.resolve = links.resolve, lambda url, origin, agent: {
        'url': url, 'size': 1, 'readable': origin == 'https://listen.example' and bool(agent)}
    try:
        _assert(guest.get('/shows/i500/episodes/%s/file' % first).json() == {
            'url': 'https://cdn.example/one/65.mp3', 'size': 1, 'readable': True}, "an episode's own file, never an address from the request")
    finally:
        links.resolve = resolve


def test_page():
    dist = os.path.join(FOLDER, 'dist')
    os.makedirs(os.path.join(dist, 'assets'))
    open(os.path.join(dist, 'index.html'), 'w').write('<head><!--head--></head>')
    open(os.path.join(dist, 'assets', 'a.js'), 'w').write('1')
    open(os.path.join(FOLDER, 'secret.txt'), 'w').write('secret')
    for base, path in (('https://listen.example', '/'), ('http://localhost:8766/listen', '/listen/')):
        browser = Browser(base, dist)
        answer = browser.http.get(path + 'show/i500')
        _assert(answer.status_code == 200 and '<base href="%s">' % path in answer.text
                and 'One &amp; Only' in answer.text, "one build at %s, a show's name in its link" % base)
        _assert("script-src 'self'" in answer.headers['content-security-policy']
                and 'https://web.telegram.org' in answer.headers['content-security-policy'], "its policy")
        _assert('immutable' in browser.http.get(path + 'assets/a.js').headers['cache-control']
                and browser.http.get(path + 'assets/gone.js').status_code == 404
                and 'secret' not in browser.http.get(path + '..%2fsecret.txt').text, "its files and no others")
        _assert(browser.start('google')['redirect_uri'] == base + '/api/auth/google/callback', "and its sign-in address")
    _assert('Private' not in browser.http.get('/listen/show/c77').text, "a private show's link names nothing")


def test_off_by_default():
    from app.controller.builders import menuModule
    from app.core.process_supervisor import ROLES, roles_to_run
    from app.i18n import web_app
    config.web_base_url = ''
    fixture.person(config, 7800)

    def buttons(chat_id=7800):
        rows = menuModule.construct_menu_message('en', chat_id)[0]['reply_markup']
        return [button.get('web_app') for row in rows for button in row if button.get('web_app')]
    _assert(roles_to_run() == ROLES and buttons() == [], "no address: no process, no button")
    config.web_base_url = 'https://listen.example'
    _assert(roles_to_run() == ROLES + ('web',) and buttons() == ['https://listen.example/'], "an address: both")
    from lib.telegram.general.message_master import build_markup
    sent_markup = json.loads(build_markup(menuModule.construct_menu_message('en', 7800)[0]).to_json())
    _assert({'url': 'https://listen.example/'} in [button.get('web_app') for row in sent_markup['inline_keyboard'] for button in row],
            "the button as Telegram takes it")
    from app.controller.builders import podcastModule

    def in_app(state, chat_id=7800):
        rows = podcastModule.construct_channel_message(chat_id, 'en', {
            'title': 'T', 'descr': '', 'recCount': 1, 'lastDate': '', 'rating': {'value': 0, 'count': 0}, 'genres': [], **state})[1]['reply_markup']
        return [button['web_app'] for row in rows for button in row if button.get('web_app')]
    _assert(in_app({'id': 5, 'service_name': 'itunes', 'service_id': 500}) == ['https://listen.example/show/i500']
            and in_app({'id': 77, 'service_name': 'rss', 'service_id': 'https://x'}) == ['https://listen.example/show/c77']
            and in_app({'id': 5, 'service_name': 'itunes', 'service_id': 500}, -100) == [],
            "a podcast's page in the bot opens the same show in the app, never in a group")
    from app.controller.builders import helpModule
    _assert(all('/menu' in web_app.TRANSLATIONS['helpApp'][lang]['ro_msg']
                and web_app.TRANSLATIONS['helpApp'][lang]['ro_msg'] in helpModule.get_help_message(lang)
                for lang in web_app.LANGS), "/help says how to open the app, in every language")
    with patch.object(config, 'web_browser_url', 'https://desk.example/listen'):
        _assert(all(helpModule.get_help_message(lang).endswith('desk.example/listen') for lang in web_app.LANGS),
                "and where it is in a browser, by the setting")
    with patch.object(config, 'web_browser_url', ''):
        _assert('listen.example' not in helpModule.get_help_message('en'), "no such setting: no word of a browser")
    config.web_base_url = 'http://localhost:8766'
    _assert(buttons() == [], "an address Telegram would refuse is no button")
    config.web_base_url = ''
    _assert(web_app.TRANSLATIONS['helpApp']['en']['ro_msg'] not in helpModule.get_help_message('en'),
            "no app: /help says nothing of it")


def test_no_telegram_client():
    _assert('agent.bot_telethon' not in sys.modules, "the web process never logs in to Telegram")


def main():
    fake_network()
    # one machine asks for all: the throttles have their own test
    for limiter in (server.guests, server.members, server.sign_ins, server.feeds, server.actions):
        limiter.limit = 10_000
    for name, test in list(globals().items()):
        if name.startswith('test_') and callable(test):
            test()
    print('all web app checks passed')


if __name__ == '__main__':
    main()
