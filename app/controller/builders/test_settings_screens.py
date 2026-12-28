# -*- coding: utf-8 -*-
"""/settings is a short list of sections; each section is its own screen.

The first screen held every setting at once (four episode-text buttons, the
reminders switch and their help text), and every new setting would have made
it longer. Now: /settings -> Episode text, AI (when AI is on), Reminders
(without a plan only); each button names what is set, AI aside: its page holds
every AI choice (the summaries' language of episodes, voice messages, links and
files, a tap switching one; summaries of new episodes; better models), and no
AI choice is anywhere else in /settings. A button that leads nowhere is the
failure to lock: every button of the screens is a route, an action or "back".

Needs the bot's requirements (skips without them).
Run from the repo root: python app/controller/builders/test_settings_screens.py
"""
import os
import sys
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.controller.builders.test_open_recs import import_builder  # noqa: E402
from app.i18n.messages import get_message  # noqa: E402

LANGUAGES = ("ru", "en", "pt-BR", "es", "de", "he", "fa")


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _tps(screen):
    return [button['callback_data']['tp'] for row in screen[0]['reply_markup'] for button in row]


def _texts(screen):
    return [button['text'] for row in screen[0]['reply_markup'] for button in row]


def test_sections(settings):
    user = {'episode_format': None, 'nosub_digest_enabled': 1}
    settings._read_user = lambda chat_id: (user, False)
    free = settings.construct_settings_message('en', 1)
    _assert(_tps(free) == ['settsText', 'settsRem', 'bck'],
            "without a plan: both sections, then Back")
    _assert(get_message("episodeFormatBrief", "en") in _texts(free)[0],
            "the episode text button shows what is set (the default: brief)")
    _assert(_texts(free)[1].endswith(settings.reminders_mark(True)), "the reminders button shows on")

    user['nosub_digest_enabled'] = 0
    user['episode_format'] = 'meta'
    off = settings.construct_settings_message('en', 1)
    _assert(get_message("episodeFormatMeta", "en") in _texts(off)[0], "a changed format is shown")
    _assert(_texts(off)[1].endswith(settings.reminders_mark(False)), "and reminders off")

    settings._read_user = lambda chat_id: (user, True)
    paid = settings.construct_settings_message('en', 1)
    _assert(_tps(paid) == ['settsText', 'bck'], "with a plan: no reminders section")

    settings.ai_summary.enabled = lambda: True
    try:
        ai_on = settings.construct_settings_message('en', 1)
        _assert(_tps(ai_on) == ['settsText', 'settsSum', 'bck'], "AI on: one AI section, no AI line beside it")
        _assert(_texts(ai_on)[1] == get_message('settingsAiTitle', 'en'), "the section is called AI")
    finally:
        settings.ai_summary.enabled = lambda: False


def _ai_lines(page):
    return [(button['callback_data'].get('k'), button['text']) for row in page[0]['reply_markup'] for button in row
            if button['callback_data']['tp'] == 'aiLang']


def test_ai_page(settings):
    user = {'episode_format': None, 'nosub_digest_enabled': 1, 'flags': None}
    settings._read_user = lambda chat_id: (user, False)
    settings.preferences.studio.enabled = lambda: False
    page = settings.construct_ai_message('en', 1)
    _assert(_tps(page) == ['aiLang', 'aiLang', 'sumLen', 'sumAuto', 'bck']
            and '📏 Episode summary · short' in _texts(page),
            "AI: episodes' and voice messages' language, an episode summary's length (short), summaries of new episodes, Back")
    _assert(_ai_lines(page) == [('e', '🎧 Episodes · original language'), ('v', '🎙 Voice messages · original language')],
            "each line names its kind and what is set: the original language by default")
    _assert(get_message('summaryAutoOff', 'en') in _texts(page), "summaries of new episodes: off by default")
    settings.preferences.studio.enabled = lambda: True
    user['flags'] = '{"summary_language": "mine", "studio_language": "mine", "auto_summary": 1}'
    page = settings.construct_ai_message('en', 1)
    _assert(_ai_lines(page) == [('e', '🎧 Episodes · Telegram language'), ('v', '🎙 Voice messages · original language'),
                                ('s', '🔗 Links and files · Telegram language')],
            "with links and files on: their line too; each kind has its own choice")
    _assert(get_message('summaryAutoOn', 'en') in _texts(page), "summaries of new episodes: on")

    flags, toasts, drawn = {}, [], []

    class DB:
        def __init__(self, *_):
            pass

        def set_user_flag(self, chat_id, name, value=1):
            flags[name] = value

        def close(self):
            pass

    saved = (settings.SQLighter, settings.notify, settings._redraw)
    settings.SQLighter = DB
    settings.notify = lambda call, message, text, alert=False: toasts.append(text)
    settings._redraw = lambda data, screen: drawn.append(screen)
    try:
        def tap(key):
            call = types.SimpleNamespace(data='{"tp":"aiLang","k":"%s"}' % key, message=None)
            settings.toggle_ai_language({'chat_id': 5, 'callback': call, 'message': None, 'language_code': 'en'})
        tap('v')
        _assert(flags == {'voice_summary_language': 'mine'} and toasts[-1] == '🎙 Voice messages: Telegram language'
                and drawn, "a tap switches that kind only, says what it is now and redraws the page")
        tap('e')
        _assert(flags['summary_language'] == 'original', "a set language switches back")
        length = {'chat_id': 5, 'callback': None, 'message': None, 'language_code': 'en'}
        settings.toggle_summary_length(length)
        _assert(flags['summary_length'] == 'detailed' and toasts[-1] == '📏 Episode summary · detailed',
                "the length switches to detailed")
        user['flags'] = '{"summary_length": "detailed"}'
        settings.toggle_summary_length(length)
        _assert(flags['summary_length'] == 'brief', "and back")
        flags.clear()
        tap('z')
        _assert(flags == {} and toasts[-1] == get_message('screenOutdated', 'en'), "an unknown line changes nothing")
        settings.set_summary_language_handler('mine')({'chat_id': 5, 'callback': None, 'message': None,
                                                        'language_code': 'en'})
        _assert(flags == {'summary_language': 'mine'} and _tps(drawn[-1])[0] == 'aiLang',
                "an old summaries page's button still sets it, and the AI page is drawn")
    finally:
        settings.SQLighter, settings.notify, settings._redraw = saved
        settings.preferences.studio.enabled = lambda: False


def test_pages(settings):
    user = {'episode_format': 'caption', 'nosub_digest_enabled': 1}
    settings._read_user = lambda chat_id: (user, False)
    page = settings.construct_episode_text_message('en', 1)
    marked = [text for text in _texts(page) if text.startswith('✅')]
    _assert(_tps(page) == ['episodeFormatBrief', 'episodeFormatRich', 'episodeFormatSeparate', 'episodeFormatCaption',
                           'episodeFormatMeta', 'bck'], "episode text: five formats, brief first, Back")
    _assert(len(marked) == 1 and get_message("episodeFormatCaption", "en") in marked[0],
            "episode text: the current format is the marked one")
    _assert(get_message("episodeFormatHelp", "en") in page[0]['text'], "episode text: the explanation is here")
    _assert(get_message("episodeFormatHelp", "en") not in settings.construct_settings_message('en', 1)[0]['text'],
            "and no longer on the first screen")

    page = settings.construct_reminders_message('en', 1)
    _assert(_tps(page) == ['digestToggle', 'bck'], "reminders: the switch, Back")
    _assert(get_message("nosubDigestRemindersHelp", "en") in page[0]['text'], "reminders: the explanation is here")


def test_every_button_leads_somewhere(settings):
    from app.routes.routes import RouteMap
    known = {'bck'} | set(RouteMap.ROUTES)
    for route in RouteMap.ROUTES.values():
        known |= set((route or {}).get('actions', {}))
    settings._read_user = lambda chat_id: ({'episode_format': None, 'nosub_digest_enabled': 1}, False)
    settings.ai_summary.enabled = lambda: True
    settings.preferences.studio.enabled = lambda: True
    try:
        for name in ('construct_settings_message', 'construct_episode_text_message',
                     'construct_ai_message', 'construct_reminders_message'):
            for tp in _tps(getattr(settings, name)('en', 1)):
                _assert(tp in known, "%s: '%s' is a route, an action or Back" % (name, tp))
    finally:
        settings.ai_summary.enabled = lambda: False
        settings.preferences.studio.enabled = lambda: False
    reachable = RouteMap.ROUTES['setts']['routes']
    _assert(set(reachable) == {'settsText', 'settsSum', 'settsRem'}, "/settings lists its sections as routes")
    for route in reachable:
        _assert(RouteMap.ROUTES[route]['method'] and RouteMap.ROUTES[route]['available_from'] == ['call'],
                "%s opens from a button" % route)


def test_languages(settings):
    settings._read_user = lambda chat_id: ({'episode_format': None, 'nosub_digest_enabled': 1}, False)
    for language in LANGUAGES:
        for name in ('construct_settings_message', 'construct_episode_text_message',
                     'construct_ai_message', 'construct_reminders_message'):
            screen = getattr(settings, name)(language, 1)
            _assert(screen[0]['text'].strip() and all(_texts(screen)), "%s %s" % (language, name))


def test_redraw(settings):
    edits, renders = [], []
    settings.message_editor = lambda chat_id, screen, message_id: edits.append(message_id)
    settings.render_messages = lambda chat_id, screen: renders.append(chat_id)
    callback = types.SimpleNamespace(message=types.SimpleNamespace(message_id=77))
    data = {'chat_id': 5, 'callback': callback}
    settings._redraw(data, [{'type': 'text', 'text': 'x'}])
    _assert(edits == [77] and not renders, "a button edits its own screen")

    def cannot_edit(*args):
        raise RuntimeError("message is not modified")
    settings.message_editor = cannot_edit
    settings._redraw(data, [{'type': 'text', 'text': 'x'}])
    _assert(renders == [5], "a screen that cannot be edited is sent again")
    del renders[:]
    settings._redraw({'chat_id': 5, 'callback': None}, [{'type': 'text', 'text': 'x'}])
    _assert(renders == [5], "a command sends a message")


def test_auto_summary_toggle(settings):
    from app.service.plan import entitlements
    flags, toasts = {}, []

    class DB:
        def __init__(self, *_):
            pass

        def get_user_flag(self, chat_id, name):
            return flags.get(name)

        def set_user_flag(self, chat_id, name, value=1):
            flags[name] = value

        def close(self):
            pass

    saved = (settings.SQLighter, settings.notify, settings._redraw, settings.entitlements)
    settings.SQLighter, settings._redraw = DB, lambda data, screen: None
    settings.notify = lambda call, message, text, alert=False: toasts.append((text, alert))
    data = {'chat_id': 5, 'callback': None, 'message': None, 'language_code': 'en'}
    try:
        settings.entitlements = types.SimpleNamespace(of=lambda chat_id, database=None: entitlements.for_plan(0, False))
        settings.toggle_auto_summary(data)
        _assert(flags['auto_summary'] == 1 and toasts[-1] == (get_message('summaryAutoNeedsPlan', 'en'), True),
                "no plan: turned on, and an alert says they come with a plan")
        settings.toggle_auto_summary(data)
        _assert(flags['auto_summary'] == 0 and toasts[-1] == (get_message('summaryAutoOff', 'en'), False), "off")
        settings.entitlements = types.SimpleNamespace(of=lambda chat_id, database=None: entitlements.for_plan(3, False))
        settings.toggle_auto_summary(data)
        _assert(toasts[-1] == (get_message('summaryAutoOn', 'en'), False), "with a plan (a trial too): on, a toast")
    finally:
        settings.SQLighter, settings.notify, settings._redraw, settings.entitlements = saved


def test_paid_models_switch(settings):
    """Better models: only a chat that paid and has a plan running sees the switch (on or off); the trial,
    no plan and a lapsed plan do not. A switch left on an old screen redraws it without the button."""
    from app.service.ai import paid_models
    flags, toasts = {}, []

    class DB:
        def __init__(self, *_):
            pass

        def set_user_flag(self, chat_id, name, value=1):
            flags[name] = value

        def close(self):
            pass

    standing = {'now': paid_models.ON}
    saved = (settings.paid_models.standing, settings.SQLighter, settings.notify, settings._redraw,
             settings._read_user, settings.paid_models.what)
    settings.paid_models.standing = lambda chat_id, database=None: standing['now']
    settings.paid_models.what = lambda language_code: 'WHAT'
    settings.SQLighter, settings._redraw = DB, lambda data, screen: None
    settings.notify = lambda call, message, text, alert=False: toasts.append(text)
    settings._read_user = lambda chat_id: ({'episode_format': None, 'flags': None}, False)
    data = {'chat_id': 5, 'callback': None, 'message': None, 'language_code': 'en'}
    try:
        page = settings.construct_ai_message('en', 5)
        _assert(_tps(page) == ['aiLang', 'aiLang', 'sumLen', 'sumAuto', paid_models.TOGGLE_ACTION, 'bck']
                and get_message('paidModelsOn', 'en') in _texts(page) and 'WHAT' in page[0]['text'],
                "a paying chat with them: the switch says on, the screen says what they give")
        standing['now'] = paid_models.TURNED_OFF
        _assert(get_message('paidModelsOff', 'en') in _texts(settings.construct_ai_message('en', 5)),
                "turned off: the switch says off")
        settings.toggle_paid_models(data)
        _assert(flags[paid_models.FLAG] == 1 and toasts[-1] == get_message('paidModelsOn', 'en'), "a tap turns them on")
        standing['now'] = paid_models.ON
        settings.toggle_paid_models(data)
        _assert(flags[paid_models.FLAG] == 0 and toasts[-1] == get_message('paidModelsOff', 'en'), "and off")
        for kind in (paid_models.TRIAL, paid_models.NO_PLAN, paid_models.LAPSED, None):
            standing['now'] = kind
            page = settings.construct_ai_message('en', 5)
            _assert(paid_models.TOGGLE_ACTION not in _tps(page) and 'WHAT' not in page[0]['text'],
                    "%s: no switch, no word of it" % kind)
        flags.clear()
        settings.toggle_paid_models(data)
        _assert(flags == {} and toasts[-1] == get_message('screenOutdated', 'en'),
                "a switch left from when the plan was paid: nothing changes, the screen is redrawn")
    finally:
        (settings.paid_models.standing, settings.SQLighter, settings.notify, settings._redraw,
         settings._read_user, settings.paid_models.what) = saved


def main():
    settings = import_builder('settingsModule')
    if settings is None:
        return
    settings.ai_summary.enabled = lambda: False  # the local constants decide nothing here
    settings.preferences.studio.enabled = lambda: False
    test_sections(settings)
    test_ai_page(settings)
    test_pages(settings)
    test_every_button_leads_somewhere(settings)
    test_languages(settings)
    test_redraw(settings)
    test_auto_summary_toggle(settings)
    test_paid_models_switch(settings)
    print("all settings screen checks passed")


if __name__ == "__main__":
    main()
