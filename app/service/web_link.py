# -*- coding: utf-8 -*-
"""Buttons of the bot that open the web app as a Mini App (app/web), once its address is set."""
import config
from app.i18n.messages import get_message


def button(chat_id, text_key, language_code, path='') -> dict | None:
    """None where Telegram would refuse the whole message: such a button lives in private chats only and takes an
    https address. `path`: a page of the app ("show/i123")."""
    if not config.web_base_url.startswith('https://') or int(chat_id or 0) <= 0:
        return None
    return {'text': get_message(text_key, language_code), 'web_app': '%s/%s' % (config.web_base_url, path)}


def show_path(channel_id, service_name, service_id) -> str | None:
    """A show's page there (app/web/shows.py: `i<Apple's id>`, `c<our id>` for one added by its feed)."""
    if service_name == 'itunes' and str(service_id or '').isdigit():
        return 'show/i%s' % service_id
    return 'show/c%s' % channel_id if str(channel_id or '').isdigit() else None
