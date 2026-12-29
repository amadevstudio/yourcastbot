# -*- coding: utf-8 -*-
"""The web app on this machine, with nothing of production: a fresh database, made-up people, the real catalog.

    cd web && npm ci && npm run build && cd ..
    python tools/webdemo.py                                # http://localhost:8766/
    python tools/webdemo.py http://127.0.0.1:8770/listen   # another address, the same build

Telegram and Google are played by a page of this script (port + 100): it signs its own tokens and asks who to be.
Nothing is sent to Telegram: a sent episode stays a row of the outbox. The first lines printed have a Mini App link.
Needs the bot's requirements.
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
import threading
import time
from html import escape
from urllib.parse import urlencode, urlsplit

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ['YOURCAST_ROLE'] = 'web'  # as the supervisor starts it: what only the bot may do is refused here too
from app.web import fixture  # noqa: E402

PEOPLE = {'ann': {'telegram': 5001, 'google': 'g-ann', 'name': 'Ann Demo', 'note': 'has a chat with the bot, no plan'},
          'bob': {'telegram': 5002, 'google': 'g-bob', 'name': 'Bob Demo', 'note': 'has a chat with the bot and a plan'},
          'eve': {'telegram': 5003, 'google': 'g-eve', 'name': 'Eve Demo', 'note': 'never opened the bot'}}
POPULAR = (1200361736, 160904630, 863897795, 1296350485, 1434243584, 1222114325, 1050462261, 1528594034, 1567659047, 1291423644,
           1545953110, 1502871393, 1192761536, 1119389968)


def init_data(person) -> str:
    fields = {'auth_date': str(int(time.time())), 'query_id': 'demo%d' % time.time_ns(), 'signature': 'demo', 'user': json.dumps(
        {'id': person['telegram'], 'first_name': person['name'], 'username': person['name'].split()[0].lower(),
         'language_code': 'en'})}
    secret = hmac.new(b'WebAppData', fixture.TOKEN.encode(), hashlib.sha256).digest()
    check = '\n'.join('%s=%s' % item for item in sorted(fields.items()))
    return urlencode({**fields, 'hash': hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()})


def provider_app(keys):
    """What oauth.telegram.org and accounts.google.com do, for made-up people."""
    from fastapi import FastAPI, Form
    from fastapi.responses import HTMLResponse, RedirectResponse
    app, codes = FastAPI(), {}

    @app.get('/{name}/auth')
    def ask(name: str, redirect_uri: str, state: str, nonce: str, code_challenge: str, who: str = ''):
        if who:
            code = '%s-%d' % (who, time.time_ns())
            codes[code] = (name, who, nonce, code_challenge)
            return RedirectResponse(redirect_uri + '?' + urlencode({'code': code, 'state': state}))
        here = urlencode({'redirect_uri': redirect_uri, 'state': state, 'nonce': nonce, 'code_challenge': code_challenge})
        rows = ''.join('<p><a href="?%s&who=%s">%s</a>: %s</p>' % (escape(here), key, person['name'], person['note'])
                       for key, person in PEOPLE.items())
        return HTMLResponse('<meta name="viewport" content="width=device-width"><h1>Demo %s</h1>%s' % (escape(name), rows))

    @app.post('/{name}/token')
    def token(name: str, code: str = Form(), code_verifier: str = Form()):
        from app.web.signin import _b64
        kept, who, nonce, challenge = codes.pop(code)
        assert kept == name and _b64(hashlib.sha256(code_verifier.encode()).digest()) == challenge
        person = PEOPLE[who]
        claims = ({'sub': 'x' + who, 'id': person['telegram'], 'preferred_username': who} if name == 'telegram'
                  else {'sub': person['google'], 'email': who + '@mail.example'})
        return {'id_token': keys.token('https://demo.example', name=person['name'], nonce=nonce, **claims)}

    @app.get('/keys')
    def published():
        return keys.keys
    return app


def advised_podcasts(server):
    """What the updater and the night do in production: the shows' newest episodes, then who listens to what together."""
    from app.jobs import recommendations
    from app.web import shows
    for number in POPULAR:
        try:
            show = shows.load('i%d' % number)
            server._remember_opened(show, show.episodes[0], latest=True)
        except (shows.NotFound, shows.Unavailable, IndexError):
            print('no episodes of', number, flush=True)
    print('advice', recommendations.night(), flush=True)


def made_up_ai():
    """The summaries asked for, made in a few seconds of nothing (the jobs role and OpenRouter in production)."""
    from app.service.ai import summary
    from db import ai
    while True:
        time.sleep(2)
        asked = ai.claim()
        if not asked:
            continue
        try:
            for stage in (('download', 0, 0), ('transcribe', 1, 3), ('transcribe', 2, 3), ('transcribe', 3, 3), ('write', 0, 0)):
                if stage[0] != 'download':
                    ai.begin(asked['id'])  # as a model is asked: Cancel until then
                ai.set_stage(asked['id'], *stage)
                time.sleep(3)
        except ai.Cancelled:
            continue
        ai.save_transcript(asked['ref'], '[0:00] A made-up transcript. [0:40] Its second minute. [1:30] The end.', 'whisper', 0.0)
        if asked['kind'] == ai.SUMMARY:
            detailed = summary.of_key(asked['lang'])[1] == summary.DETAILED
            points = ''.join('\n%d:%02d – point %d, said at length: what it is about, why, and an example.' % (n // 2, n % 2 * 30, n)
                             for n in range(1, 12)) if detailed else '\n0:40 – the main point\n1:30 – how it ends'
            ai.save_summary(asked['ref'], asked['lang'], 'A made-up summary of the episode.' + points, 0.0)
        ai.finish(asked['id'], 'done')


def main():
    base = sys.argv[1] if len(sys.argv) > 1 else 'http://localhost:8766'
    port = urlsplit(base).port or 80
    folder = tempfile.mkdtemp(prefix='yc-web-demo-')
    config = fixture.prepare(folder)
    config.web_base_url = base

    import uvicorn
    from app.service.ai import show_ask, summary
    from app.web import server, signin
    from db.connection import connect_sqlite

    for limiter in (server.guests, server.members, server.sign_ins, server.feeds, server.actions):
        limiter.limit = 10_000  # one machine plays everyone
    keys, played = fixture.Provider(), 'http://localhost:%d' % (port + 100)
    real = signin.providers
    signin.providers = lambda settings: {name: item._replace(
        issuers=('https://demo.example',), authorize_url='%s/%s/auth' % (played, name),
        token_url='%s/%s/token' % (played, name), keys_url=played + '/keys') for name, item in real(settings).items()}
    fixture.person(config, 5001)
    fixture.person(config, 5002)
    conn = connect_sqlite(config.db_path)
    with conn:
        conn.execute('UPDATE user_tariff_cs SET tariff_id=3, time_left=700 WHERE uid=(SELECT id FROM users WHERE telegramId=5002)')
        conn.execute("INSERT INTO genres (id, name) VALUES (1, 'News'), (2, 'Technology')")
        # listeners of a few shows: what "popular" is counted from
        for index, number in enumerate(POPULAR):
            conn.execute("INSERT INTO channels (id, itunes_id, name, last_date) VALUES (?,?,?,datetime('now'))",
                         (100 + index, number, 'Show %d' % number))
            conn.execute('INSERT INTO genre_to_podcast (podcast_id, genre_id) VALUES (?,?)', (100 + index, 1 + index % 2))
            for listener in {(index * step + step) % 20 for step in range(3 + index)}:
                conn.execute('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify, rate) VALUES (?,?,1,?)',
                             (9000 + listener, 100 + index, 3 + (listener + index) % 3))
        for listener in range(20):
            conn.execute("INSERT INTO users (telegramId, lang) VALUES (?, 'en')", (9000 + listener,))
    conn.close()

    config.recommendations = 'all'
    threading.Thread(target=advised_podcasts, args=(server,), daemon=True).start()
    summary.enabled = lambda: True
    summary.answer = lambda text, title, show, question, model=None: ('A made-up answer. See 0:40 for more.', 0.0)
    show_ask.answer = lambda context, show, question, model=None: ('A made-up answer [E2], and one more [E1].', 0.0)
    threading.Thread(target=made_up_ai, daemon=True).start()
    threading.Thread(target=lambda: uvicorn.run(provider_app(keys), host='127.0.0.1', port=port + 100, log_level='error'),
                     daemon=True).start()
    launch = urlencode({'tgWebAppData': init_data(PEOPLE['bob']), 'tgWebAppVersion': '8.0', 'tgWebAppPlatform': 'tdesktop',
                        'tgWebAppThemeParams': '{}'})
    print('web app   ', base + '/', '\nmini app  ', base + '/#' + launch, '\ndatabase  ', config.db_path, flush=True)
    uvicorn.run(server.create(base), host='127.0.0.1', port=port, log_level='warning')


if __name__ == '__main__':
    main()
