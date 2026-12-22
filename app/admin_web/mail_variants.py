# -*- coding: utf-8 -*-
"""A broadcast in the recipients' languages, with a button.

A job keeps them in one column, `variants_json`:
    {"texts": {"ru": "...", "es": "..."}, "button": {"url": "https://...", "texts": {"": "Open", "ru": "..."}},
     "private_only": true, "silent": true}   (silent: it comes without a sound, half of the world is asleep)
`message` is everyone else's text; a button without a text in the language has the one under "". The language is
the bot's (messages.get_language of users.lang), so what is written for pt-BR reaches Telegram's "pt-br" too.
A test to the creator is every variant, one message each: what each language will read is seen before it goes.
A button to the web app opens as a Mini App: Telegram takes that in private chats only, elsewhere it is a link.
"""
import json
from urllib.parse import urlsplit

import config
from app.i18n.messages import get_language

LANGUAGES = ('en', 'ru', 'pt-BR', 'es', 'de', 'he', 'fa')
BUTTON_CHARS = 64


def read(value) -> dict:
    """The column or the admin's form as it is used: known languages, texts that are not blank. ValueError: why not."""
    try:
        data = json.loads(value or '{}')
        texts = {lang: str(text) for lang, text in (data.get('texts') or {}).items() if str(text).strip()}
        button = data.get('button') or {}
        labels = {lang: ' '.join(str(text).split()) for lang, text in (button.get('texts') or {}).items() if str(text).strip()}
        url = str(button.get('url') or '').strip()
    except (AttributeError, TypeError, ValueError):
        raise ValueError('variants unreadable')
    if not set(texts) <= set(LANGUAGES) or not set(labels) <= {'', *LANGUAGES}:
        raise ValueError('unknown language')
    result: dict = {'texts': texts, 'private_only': bool(data.get('private_only')), 'silent': bool(data.get('silent'))}
    if url or labels:
        parts = urlsplit(url)
        if parts.scheme != 'https' or not parts.hostname:
            raise ValueError('the button needs an https address')
        if not labels.get(''):
            raise ValueError('the button needs a text for everyone')
        if any(len(text) > BUTTON_CHARS for text in labels.values()):
            raise ValueError('the button text is over %d characters' % BUTTON_CHARS)
        result['button'] = {'url': url, 'texts': labels}
    return result


def of(job) -> dict:
    try:
        return read(job.get('variants_json'))
    except ValueError:  # written by read(): cannot be; the plain message is still sent
        return {'texts': {}, 'private_only': False, 'silent': False}


def tests(variants) -> list[str]:
    """The languages a test shows: everyone else's first, then each that has something of its own."""
    own = {*variants['texts'], *(variants.get('button') or {'texts': {}})['texts']} - {''}
    return [''] + [lang for lang in LANGUAGES if lang in own]


def language(code) -> str:
    return get_language(code) if code and str(code) != 'None' else ''


def text(message, variants, lang) -> str:
    return variants['texts'].get(lang) or message


def markup(variants, lang, chat_id):
    """The button for this chat, None without one."""
    button = variants.get('button')
    if not button:
        return None
    from lib.telegram.telebot.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo
    label, url = button['texts'].get(lang) or button['texts'][''], button['url']
    app = config.web_base_url
    inside = bool(app) and (url == app or url.startswith(app + '/')) and int(chat_id) > 0
    keyboard = InlineKeyboardMarkup()
    keyboard.row(InlineKeyboardButton(label, web_app=WebAppInfo(url)) if inside else InlineKeyboardButton(label, url=url))
    return keyboard
