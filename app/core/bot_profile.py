# -*- coding: utf-8 -*-
"""The bot's page in Telegram in its users' languages (app/i18n/bot_profile.py).

Newcomers come from Telegram's own search: of 451 in 60 days (December 2026) 6 came by a podcast's link and
none by a friend's. That page (the name, the profile's line, the text above Start, the command menu) was
English for everyone, though the bot speaks seven languages, and did not name summaries or transcripts.

At every start of the supervisor, on the server only, in a thread of its own: each text that differs from
what this code set last is sent once (`bot_runtime_kv` `bot_profile`, a digest per language and part), so an
ordinary deploy asks Telegram nothing. The default language is never touched: it is the owner's, in
BotFather. A command's description is translated only for the commands the default menu has, in its order.
A refusal (setMyName has a flood limit of hours) is a WARN and goes again at the next start.
Taking it back: an empty text for a language gives it the default again.
Lock: python app/core/test_bot_profile.py
"""
import hashlib
import json
import threading

from lib.tools.logger import logger

KV_KEY = 'bot_profile'
TIMEOUT = 15
NAME_CHARS, SHORT_CHARS, ABOUT_CHARS, COMMAND_CHARS = 64, 120, 512, 256


class Refused(Exception):
    """Telegram did not take a call; its own words, never the URL (it holds the token)."""


def call_api(method, params):
    import config
    import requests
    try:
        answer = requests.post("https://api.telegram.org/bot%s/%s" % (config.token, method), json=params,
                               timeout=TIMEOUT).json()
    except (requests.RequestException, ValueError) as e:
        raise Refused(type(e).__name__) from None
    if not answer.get('ok'):
        raise Refused(str(answer.get('description')))
    return answer.get('result')


def _parts(texts, menu):
    """(part, method, params) to send for a language."""
    yield 'name', 'setMyName', {'name': texts['name']}
    yield 'short', 'setMyShortDescription', {'short_description': texts['short']}
    yield 'about', 'setMyDescription', {'description': texts['about']}
    if menu:
        yield 'commands', 'setMyCommands', {'commands': [
            {'command': item['command'],
             'description': texts['commands'].get(item['command'], item['description'])} for item in menu]}


def _digest(params) -> str:
    return hashlib.sha256(json.dumps(params, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def sync(api=call_api, profile=None, database=None) -> int:
    """Send what changed since the last time; how many texts Telegram took."""
    from db import runtime_kv
    if profile is None:
        from app.i18n.bot_profile import PROFILE as profile
    try:
        done = json.loads(runtime_kv.get_kv(KV_KEY, database=database) or '{}')
    except ValueError:
        done = {}
    try:
        menu = api('getMyCommands', {})
    except Refused as e:
        logger.warn("Bot profile: the command menu is unknown:", e)
        menu = []
    sent = 0
    for language, texts in profile.items():
        for part, method, params in _parts(texts, menu):
            key, digest = '%s/%s' % (language, part), _digest(params)
            if done.get(key) == digest:
                continue
            try:
                api(method, {**params, 'language_code': language})
            except Refused as e:
                logger.warn("Bot profile:", key, "not set:", e)
                continue
            done[key] = digest
            sent += 1
            runtime_kv.set_kv(KV_KEY, json.dumps(done), database=database)
    return sent


def start_sync():
    """Off the start path, on the server only: it never delays or fails a start."""
    import config
    if not config.server or config.test:
        return

    def run():
        try:
            sent = sync()
            if sent:
                logger.log("Bot profile: texts set", sent)
        except Exception as e:
            logger.err("Bot profile:", e)

    threading.Thread(target=run, name="Bot profile", daemon=True).start()
