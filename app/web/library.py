# -*- coding: utf-8 -*-
"""What a person follows, and what is done for their chat: one library over two stores.

With a chat in the bot the bot's own subscriptions are the library (its limit, its trial, its automatic delivery).
Without one the shows are the web account's (`web_subs`). Once a chat appears, those move into it (move_to_chat),
as many as the free limit takes; the rest stay in the library here. Lock: python app/web/test_web.py
"""
import threading

from app.controller.builders import summaryModule
from app.service.ai import summary, transcript as transcripts
from app.service.podcast import subscription
from app.service.record import request
from app.web import shows
from config import db_path, max_subscriptions_without_tariff
from db import ai, usage
from db import web as storage
from db.sqliteAdapter import SQLighter
from lib.tools.logger import logger

ADDED, LIMIT, FAILED = 'added', 'limit', 'failed'
NO_CHAT, NO_PLAN, NO_HOURS = 'no_chat', 'no_plan', 'no_hours'
WORKING, READY, NONE, OFF = 'working', 'ready', 'none', 'off'
_moving = threading.Lock()


def _chat_language(chat_id) -> str:
    db = SQLighter(db_path)
    try:
        return db.get_user_by_tg(chat_id)['lang'] or 'en'
    finally:
        db.close()


def language(account) -> str:
    """The bot's to the chat, else the page's."""
    return _chat_language(account['chat_id']) if account['chat_id'] else account['lang'] or 'en'


def followed(account) -> list[dict]:
    """[{show_key, name}], the chat's and the account's own, no show twice."""
    in_chat = storage.chat_shows(account['chat_id']) if account['chat_id'] else []
    keys = {row['show_key'] for row in in_chat}
    return in_chat + [{'show_key': key, 'name': ''} for key in storage.subs(account['id']) if key not in keys]


def follows(account, key) -> bool:
    return any(row['show_key'] == key for row in followed(account))


def in_chat(account, key) -> dict | None:
    """The chat's own choices for a show it follows, {'files', 'mark'}: whether new episodes come to it, its mark."""
    rows = storage.chat_shows(account['chat_id']) if account['chat_id'] else []
    row = next((row for row in rows if row['show_key'] == key), None)
    return None if row is None else {'files': bool(row['notify']), 'mark': row['rate'], 'channel_id': row['channel_id']}


def choose(account, key, files=None, mark=None) -> dict | None:
    """As the buttons of the podcast's page in the bot; `mark` 0 takes it back. None: the chat does not follow it."""
    row = in_chat(account, key)
    if row is None:
        return None
    db = SQLighter(db_path)
    try:
        if files is not None:
            db.turn_notify_tg(account['chat_id'], row['channel_id'], files)
        if mark is not None:
            db.rate_podcast(account['chat_id'], row['channel_id'], mark)
    finally:
        db.close()
    return in_chat(account, key)


def follow(account, show) -> str:
    chat_id = account['chat_id']
    if not chat_id:
        return ADDED if storage.add_sub(account['id'], show.key, max_subscriptions_without_tariff) else LIMIT
    if any(row['show_key'] == show.key for row in storage.chat_shows(chat_id)):
        return ADDED
    if subscription.over_free_limit(chat_id):
        return LIMIT
    channel = show.channel
    name, _ = subscription.add_sub_off_page(
        chat_id, channel['id'], channel['itunes_id'] or channel['rss_link'], 'itunes' if channel['itunes_id'] else 'rss')
    if name is None:
        return FAILED
    storage.remove_sub(account['id'], show.key)
    return ADDED


def follow_feed(account, url) -> tuple[str, str | None]:
    """(result, the show's key): a show by its feed's address, as the bot's link page adds it. In a chat only: a
    show of our own is opened by who follows it there."""
    chat_id = account['chat_id']
    if not chat_id:
        return NO_CHAT, None
    opened, feed = shows.by_link(url, chat_id)
    if opened:
        return follow(account, shows.load(opened['show'], chat_id)), opened['show']
    if feed is None:
        return FAILED, None
    if subscription.over_free_limit(chat_id):
        return LIMIT, None
    name, channel_id = subscription.add_sub_off_page(chat_id, feed.channel_id, feed.show.channel['rss_link'], 'rss')
    return (FAILED, None) if name is None else (ADDED, 'c%d' % channel_id)


def unfollow(account, key):
    storage.remove_sub(account['id'], key)
    if not account['chat_id']:
        return
    row = next((row for row in storage.chat_shows(account['chat_id']) if row['show_key'] == key), None)
    if row is not None:
        db = SQLighter(db_path)
        try:
            db.remove_sub(account['chat_id'], row['channel_id'], None, 'itunes')
        finally:
            db.close()


def move_to_chat(account_id) -> int:
    """The account's own shows become the chat's subscriptions; how many moved. One at a time, each on its own:
    a feed that does not answer stays here for the next time."""
    if not _moving.acquire(blocking=False):
        return 0
    moved = 0
    try:
        account = storage.account(account_id)
        if account is None or not account['chat_id']:
            return 0
        for key in reversed(storage.subs(account_id)):  # the first followed first: the limit takes those
            try:
                result = follow(account, shows.load(key, account['chat_id']))
            except (shows.NotFound, shows.Unavailable):
                continue
            if result == LIMIT:
                break
            if result == ADDED:
                storage.remove_sub(account_id, key)  # the chat had it already
                moved += 1
    except Exception as e:
        logger.warn('web subscriptions to the chat:', type(e).__name__, e)
    finally:
        _moving.release()
    return moved


def move_to_chat_later(account_id):
    threading.Thread(target=move_to_chat, args=(account_id,), daemon=True).start()


def send(account, show, episode_id) -> request.Queued:
    """The episode to the chat, as a click on it there: its limits, its pack, its queue."""
    return request.queue_record(show.channel, account['chat_id'], _chat_language(account['chat_id']), episode_id, None)


# --- AI -----------------------------------------------------------------------------------------

def _summary_key(account, length=None) -> str:
    """The summaries this person reads (summary.cache_key): the language and the length the chat chose, or `length`."""
    chat_id = account['chat_id'] if account else None
    return (summaryModule.summary_key(chat_id, _chat_language(chat_id), length) if chat_id
            else summary.cache_key(summary.ORIGINAL, length))


def ai_state(account, episode, length=None) -> dict:
    """{'summary_state', 'summary', 'length' (which one it is), 'transcript_state', and what is being done on the
    way: 'summary_progress', 'transcript_progress'}; 'summary_old', 'transcript_old': it is there and can be made
    better now (engines.py), being made anew when it has a progress too. What is made already is free for anyone signed in, as in the bot."""
    if not summary.enabled():
        return {'summary_state': OFF, 'summary': None, 'length': summary.BRIEF, 'transcript_state': OFF}
    ref, lang, chat_id = usage.episode_ref(episode.audio), _summary_key(account, length), account['chat_id']

    def of(kind, made, language, old):
        progress = ai.request_progress(chat_id, ref, language, kind=kind) if chat_id and (old or not made) else None
        return {'%s_state' % kind: READY if made else WORKING if progress else NONE, '%s_progress' % kind: progress,
                '%s_old' % kind: old}
    made = ai.summary(ref, lang)
    found = ai.transcript(ref)
    return {'summary': made['text'] if made else None, 'length': summary.of_key(lang)[1],
            **of(ai.SUMMARY, made, lang, summaryModule.summary_old({}, made)),
            **of(ai.TRANSCRIPT, found, '', summaryModule.transcript_old({}, found)),
            'transcript_published': found is not None and found['source'] == transcripts.FEED}


def ask_ai(account, show, episode, kind, length=None, redo=False) -> str:
    """A new summary or transcript under the plan's hours, by the bot's own queue: it comes to the chat too. The
    transcript a feed publishes is free and here at once. `redo`: an old one is made anew, under the bot's rules
    (summaryModule): a summary takes no hours, a transcript as a new one."""
    now = ai_state(account, episode, length)
    state = now['%s_state' % kind]
    redo = redo and now.get('%s_old' % kind, False) and now['%s_progress' % kind] is None
    if state != NONE and not redo:
        return state
    ref = usage.episode_ref(episode.audio)
    ai.remember_episode(ref, episode.audio, show.channel['id'], episode.title, show.title, episode.seconds,
                        descr=episode.description)
    known = ai.episode(ref)
    from_feed = redo and kind == ai.TRANSCRIPT and ai.transcript(ref)['source'] == transcripts.FEED
    if kind == ai.TRANSCRIPT and (from_feed or not redo) and summaryModule._feed_transcript(known) is not None:
        return READY
    if from_feed:
        return FAILED
    chat_id = account['chat_id']
    if not chat_id:
        return NO_CHAT
    quota = (summaryModule.redo_transcript_quota(chat_id, known) if redo and kind == ai.TRANSCRIPT
             else summaryModule._quota(chat_id, known, redo=redo))
    if not quota.allowed:
        return NO_HOURS if quota.limit else NO_PLAN
    ai.enqueue(chat_id, ref, _summary_key(account, length) if kind == ai.SUMMARY else '', quota.needed, kind=kind)
    return READY if redo else WORKING


def cancel_ai(account, episode, kind, length=None):
    """What was asked for here is wanted no more: until the first model is asked, it costs nothing (ai.cancel)."""
    progress = ai_state(account, episode, length).get('%s_progress' % kind)
    if progress and progress['can_cancel']:
        ai.cancel(progress['id'])


def transcript_file(show, episode) -> tuple[str, bytes] | None:
    """(name, text) of the .txt the bot sends."""
    text = transcript(episode)
    return None if text is None else summaryModule.transcript_file(
        {'title': episode.title, 'show': show.title, 'link': episode.audio}, text)


def send_transcript(account, show, episode) -> bool:
    """The same file to the chat: a Mini App has nowhere to save one."""
    ref = usage.episode_ref(episode.audio)
    found = ai.transcript(ref) if summary.enabled() else None
    return found is not None and summaryModule.send_transcript_file(
        account['chat_id'], {'ref': ref, 'title': episode.title, 'show': show.title, 'link': episode.audio},
        found['text'], found['source'], _chat_language(account['chat_id']),
        old=summaryModule.transcript_old({}, found))


def transcript(episode) -> str | None:
    found = ai.transcript(usage.episode_ref(episode.audio)) if summary.enabled() else None
    return None if found is None else found['text']
