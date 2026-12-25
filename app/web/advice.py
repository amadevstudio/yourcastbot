# -*- coding: utf-8 -*-
"""Advised podcasts for the app: the same list as the bot's (app/service/recommend), as cards with covers.

A person with a chat has the chat's list, so what they hid in the bot is hidden here; one without has the account's.
Lock: python app/web/test_web.py
"""
import threading
from types import SimpleNamespace

from app.service import recommend
from app.service.recommend import feed
from app.web import library, rich, shows
from db import recommendations as people
from lib.tools.logger import logger

FILL = 5  # shows read at once to learn what to play
_filling = threading.Lock()


def opened(account) -> bool:
    return recommend.opened(account['chat_id'] if account else None)


def person(account) -> str:
    return people.chat(account['chat_id']) if account['chat_id'] else people.account(account['id'])


def look(account, remember) -> SimpleNamespace:
    """`remember`: keeps an episode's audio (server._remember_opened), for the ones whose feed did not say it yet."""
    found = feed.look(person(account), library.language(account))
    _learn_audio([card for card in found.new + found.seen if not card.audio], remember)
    return SimpleNamespace(new=cards(found.new), seen=cards(found.seen), personal=found.personal)


def similar(show, account, language) -> list[dict]:
    if not show.channel['id'] or not opened(account):
        return []  # nobody follows it yet: nothing to compare
    who = person(account) if account else people.account(0)  # a guest follows nothing and hid nothing
    return cards(feed.similar(show.channel['id'], who, language))


def cards(advised) -> list[dict]:
    covers = {card['show_key']: card for card in shows.cards(
        ['i%d' % item.itunes_id for item in advised], {'i%d' % item.itunes_id: item.show for item in advised})}
    made = []
    for item in advised:
        key = 'i%d' % item.itunes_id
        show = covers.get(key)
        if show is None:
            continue
        made.append({'show': show, 'episode': item.episode, 'title': rich.plain(item.title, 300), 'published': item.published,
                     'seconds': item.seconds, 'audio': item.audio or '', 'image': item.image or show['image'],
                     'reason': item.reason, 'because': rich.plain(item.because, 200) if item.because else ''})
    return made


def _learn_audio(advised, remember):
    """An episode kept before 2026-12-25 has no address to play. Read its show aside, a few and one batch at a time:
    the next look has the button."""
    if not advised or not _filling.acquire(blocking=False):
        return

    def read():
        try:
            for card in advised[:FILL]:
                try:
                    show = shows.load('i%d' % card.itunes_id)
                    episode = next((one for one in show.episodes if one.id == card.episode), None)
                    if episode is not None:
                        remember(show, episode)
                except (shows.NotFound, shows.Unavailable):
                    continue
        except Exception as e:
            logger.warn('web, advised episodes:', type(e).__name__, e)
        finally:
            _filling.release()

    threading.Thread(target=read, daemon=True).start()
