# -*- coding: utf-8 -*-
"""The bot's page in Telegram per language: every language the bot speaks, within Telegram's limits, sent
once and again only when a text changed; a refusal is tried at the next start; the default is not touched.

Run: python app/core/test_bot_profile.py
"""
import copy
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.core import bot_profile  # noqa: E402
from app.i18n.bot_profile import CHANNEL, PROFILE  # noqa: E402

MENU = [{'command': 'start', 'description': 'Welcome message'}, {'command': 'top', 'description': 'Best podcasts'},
        {'command': 'brand_new', 'description': 'New one'}]


def _assert(condition, label):
    if not condition:
        raise AssertionError(label)
    print("ok ", label)


def utf16(text):
    return len(text.encode('utf-16-le')) // 2


def test_texts():
    _assert(set(PROFILE) == {'ru', 'en', 'pt', 'es', 'de', 'he', 'fa'}, "every language the bot speaks, two letters")
    keys = set(PROFILE['en']['commands'])
    for language, texts in PROFILE.items():
        sizes = (utf16(texts['name']), utf16(texts['short']), utf16(texts['about']))
        assert sizes[0] <= bot_profile.NAME_CHARS and 0 < sizes[1] <= bot_profile.SHORT_CHARS \
            and 0 < sizes[2] <= bot_profile.ABOUT_CHARS, (language, sizes)
        assert set(texts['commands']) == keys, language
        assert all(0 < utf16(text) <= bot_profile.COMMAND_CHARS for text in texts['commands'].values()), language
        assert texts['short'].endswith(CHANNEL), language
        assert '—' not in str(texts), language
    print("ok  each within Telegram's limits, the same commands, the channel named")


def test_sync():
    calls, refuse = [], set()

    def api(method, params):
        if method == 'getMyCommands':
            assert params == {}, "the default menu"
            return MENU
        if (method, params['language_code']) in refuse:
            raise bot_profile.Refused('Too Many Requests: retry after 80000')
        calls.append((method, params))

    with tempfile.TemporaryDirectory() as folder:
        database = os.path.join(folder, 'kv.db')
        refuse.add(('setMyName', 'ru'))
        sent = bot_profile.sync(api, database=database)
        _assert(sent == len(PROFILE) * 4 - 1 == len(calls), "every text of every language, a refused one left out")
        _assert(all(params.get('language_code') for _, params in calls), "the default language is never set")
        russian = next(p for m, p in calls if m == 'setMyCommands' and p['language_code'] == 'ru')['commands']
        _assert([c['command'] for c in russian] == ['start', 'top', 'brand_new']
                and russian[1]['description'] == PROFILE['ru']['commands']['top']
                and russian[2]['description'] == 'New one', "the default menu's commands, in its order, a new one as it is")
        calls.clear()
        refuse.clear()
        _assert(bot_profile.sync(api, database=database) == 1 and calls[0][0] == 'setMyName',
                "the next start sends what was refused, nothing else")
        calls.clear()
        _assert(bot_profile.sync(api, database=database) == 0 and not calls, "nothing changed: nothing sent")
        changed = copy.deepcopy(PROFILE)
        changed['es']['short'] = 'x'
        _assert(bot_profile.sync(api, changed, database=database) == 1
                and calls == [('setMyShortDescription', {'short_description': 'x', 'language_code': 'es'})],
                "a changed text goes alone")


def test_token_never_told():
    import requests
    saved = requests.post

    def broken(url, **_):
        raise requests.ConnectionError("no route to " + url)
    requests.post = broken
    try:
        bot_profile.call_api('setMyName', {})
    except bot_profile.Refused as e:
        _assert('api.telegram.org' not in str(e) and e.__cause__ is None, "an error never names the URL")
    else:
        raise AssertionError("no error")
    finally:
        requests.post = saved


if __name__ == "__main__":
    test_texts()
    test_sync()
    test_token_never_told()
