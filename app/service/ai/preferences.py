# -*- coding: utf-8 -*-
"""A chat's AI choices (users.flags), read and changed at once: what /settings, AI, has in the bot
(settingsModule) and "AI" on the web app's account page. No Telegram here.
Lock: python app/web/test_web.py, python app/controller/builders/test_settings_screens.py
"""
import json
from typing import NamedTuple, Optional

import config
from app.service.ai import auto, paid_models, summary, voice
from app.service.studio import screens as studio
from db.connection import connect_sqlite
from db.sqliteAdapter import SQLighter

EPISODES, VOICE, STUDIO = 'episodes', 'voice', 'studio'
CHOICES = (summary.ORIGINAL, summary.MINE)


class Preferences(NamedTuple):
    languages: dict  # {kind: one of CHOICES}, the kinds that are on
    auto: bool  # summaries of new episodes come by themselves
    length: str  # an episode's summary: summary.BRIEF or summary.DETAILED
    models: Optional[bool]  # better models on or off; None: not a chat that has the switch


def language_flags() -> dict:
    """{kind of summary: its users.flags key}, in the order shown."""
    flags = {EPISODES: summary.LANGUAGE_FLAG, VOICE: voice.LANGUAGE_FLAG}
    if studio.enabled():
        flags[STUDIO] = studio.LANGUAGE_FLAG
    return flags


def read(chat_id) -> Preferences:
    connection = connect_sqlite(config.db_path)
    try:
        row = connection.execute('SELECT flags FROM users WHERE telegramId = ?', (str(chat_id),)).fetchone()
    finally:
        connection.close()
    flags = json.loads((row and row[0]) or '{}')
    return Preferences(
        {kind: summary.MINE if flags.get(flag) == summary.MINE else summary.ORIGINAL
         for kind, flag in language_flags().items()},
        bool(flags.get(auto.FLAG)),
        summary.DETAILED if flags.get(summary.LENGTH_FLAG) == summary.DETAILED else summary.BRIEF,
        paid_models.SWITCH.get(paid_models.standing(chat_id)))


def change(chat_id, languages=None, auto_summary=None, models=None, length=None) -> None:
    """Only what is given; a kind that is off, or a switch the chat does not have, changes nothing."""
    known, flags = language_flags(), {}
    for kind, choice in (languages or {}).items():
        if kind in known and choice in CHOICES:
            flags[known[kind]] = choice
    if auto_summary is not None:
        flags[auto.FLAG] = int(auto_summary)
    if length in (summary.BRIEF, summary.DETAILED):
        flags[summary.LENGTH_FLAG] = length
    if models is not None and paid_models.standing(chat_id) in paid_models.SWITCH:
        flags[paid_models.FLAG] = int(models)
    db = SQLighter(config.db_path)
    try:
        for flag, value in flags.items():
            db.set_user_flag(chat_id, flag, value)
    finally:
        db.close()
