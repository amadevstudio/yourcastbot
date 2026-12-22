# -*- coding: utf-8 -*-
"""Questions about an episode and about a whole show: the bot's own answers (app/service/ai/summary.answer, show_ask)
under the bot's own count (quota.questions: one for the chat, wherever it asks). An episode's answer comes from its
transcript, a show's from the transcripts there are and the newest descriptions; nothing is transcribed for a question.
Nothing asked is kept. Lock: python app/web/test_web.py
"""
import threading

from app.service.ai import paid_models, quota, show_ask, summary
from db import ai, usage
from lib.markup import telegram_html
from lib.tools.logger import logger

OK, OFF, NO_CHAT, NO_PLAN, LIMIT, MONTH, FAILED, NO_TEXT = (
    'ok', 'off', 'no_chat', 'no_plan', 'limit', 'month', 'failed', 'no_transcript')
MAX_EPISODES = 1500  # past them no title fits the model's material either
_models = threading.BoundedSemaphore(4)  # each holds a thread of the server's pool for up to a minute
_asking: set = set()
_lock = threading.Lock()


def left(account) -> dict:
    """{'state', 'left', 'limit'}: whether this person may ask now, and how many more today."""
    if not summary.enabled():
        return {'state': OFF}
    if not account['chat_id']:
        return {'state': NO_CHAT}
    found = quota.questions(account['chat_id'])
    if found.allowed:
        return {'state': OK, 'left': found.left, 'limit': found.limit}
    if not found.limit:
        return {'state': NO_PLAN}
    return {'state': MONTH if found.month_limit or found.budget else LIMIT, 'limit': found.month_limit or found.limit}


def _answer(account, ref, make) -> dict:
    """`make(model)` -> ({text, ...}, USD), counted when it is there. One question of a chat at a time: two at once
    would both pass on the last one."""
    may = left(account)
    if may['state'] != OK:
        return may
    chat_id = account['chat_id']
    with _lock:
        if chat_id in _asking:
            return {'state': FAILED}
        _asking.add(chat_id)
    try:
        if not _models.acquire(timeout=10):
            return {'state': FAILED}
        try:
            found, cost = make(paid_models.summary_model(chat_id))
        finally:
            _models.release()
        usage.record_ask(chat_id, ref, cost)
        return {**may, 'left': max(may['left'] - 1, 0), **found}
    except Exception as e:
        logger.warn('web ask: no answer', ref, type(e).__name__, str(e)[:200])
        return {'state': FAILED}
    finally:
        with _lock:
            _asking.discard(chat_id)


def about_episode(account, show, episode, question) -> dict:
    ref = usage.episode_ref(episode.audio)
    text = ai.transcript(ref) if summary.enabled() else None
    if text is None:
        return {'state': NO_TEXT if summary.enabled() else OFF}

    def make(model):
        answer, cost = summary.answer(text['text'], episode.title, show.title, question, model=model)
        return {'text': answer}, cost
    return _answer(account, ref, make)


def about_show(account, show, question) -> dict:
    def make(model):
        channel_id = show.channel['id']
        context = show_ask.build(_episodes(show), ai.channel_transcripts(channel_id) if channel_id is not None else [])
        if not context.episodes:
            raise summary.SummaryUnavailable('no episodes')
        text, cost = show_ask.answer(context, show.title, question, model=model)
        text, cited = show_ask.cite(text, context.episodes)
        return {'text': text, 'transcripts': context.transcripts, 'descriptions': context.descriptions,
                'cited': [{'id': item.dh, 'title': item.title, 'published': item.date} for item in cited]}, cost
    return _answer(account, 'show:%s' % (show.channel['id'] or show.key), make)


def _episodes(show) -> list:
    return [show_ask.Episode('E%d' % number, item.title, item.published[:10],
                             ' '.join(telegram_html.plain_text(item.description or '').split()), item.id,
                             (usage.episode_ref(item.audio),))
            for number, item in enumerate(show.episodes[:MAX_EPISODES], 1)]
