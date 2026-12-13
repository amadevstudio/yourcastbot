# -*- coding: utf-8 -*-
"""Make the podcasts chats asked for from a link or a file (db/studio.py), in the jobs role.

One at a time, in a thread of its own: a podcast takes a model call for the script and several
text-to-speech requests (minutes), and the summaries' queue (ai_watcher) must not wait behind it.
The card the length was tapped on is edited as the work goes (writing the script, recording part n of
m), then back into the card with "ready" over it (another length can be made); the audio replies to the
message the text came in. A podcast that was made and sent
is charged the minutes it lasts (never more than reserved), its file_id is cached for the same text
(db/studio.py `studio_cache`: sent again at once, no minutes), and its cost goes to the usage ledger
(the script as OpenRouter billed it, the voices reckoned by the minute: rates studio_tts_usd_minute);
one that failed twice is charged no minutes, what its attempts cost is still booked (the plan's
budget counts it), and the chat is told. Never fails the jobs role.
Lock: python app/service/studio/test_studio_pipeline.py
"""
import os
import time

import requests

import config
from app.i18n.messages import get_message
from app.service import analytics_events
from app.service.plan import rates
from app.service.studio import screens, script as scripts, tts
from db import studio, usage
from lib.markup import telegram_html
from lib.tools.logger import logger

IDLE_SLEEP_SECONDS = 5
CLEANUP_SECONDS = 3600
PERFORMER = 'Yourcast'


def work_dir() -> str:
    return os.path.join(config.work_dir, 'records', 'studio')


_budget = None


def budget():
    global _budget
    if _budget is None:
        from lib.system.disk_budget import DiskBudget
        os.makedirs(work_dir(), exist_ok=True)
        _budget = DiskBudget(work_dir())
    return _budget


def _edit_card(job, message, edit):
    if not job.get('card_message'):
        return
    try:
        edit(job['chat_id'], message, job['card_message'])
    except Exception as e:  # deleted, too old, not modified: the work goes on
        logger.warn('studio/card:', type(e).__name__, e)


def _show_status(job, text, edit):
    _edit_card(job, screens.status_card(job, job.get('ui_lang'), text), edit)


def _show_card(job, note_key, edit):
    """The card again, with what came of the podcast over it."""
    lang = job.get('ui_lang')
    try:
        message = screens.card(job, job['chat_id'], lang, note=get_message(note_key, lang))
    except Exception as e:  # the plan could not be read: the status alone
        logger.warn('studio/card:', type(e).__name__, e)
        message = screens.status_card(job, lang, get_message(note_key, lang))
    _edit_card(job, message, edit)


def caption(job) -> str:
    title = telegram_html.escape(job['title'][:300])  # plain text already (source.py)
    if job['kind'] in ('link', 'repo'):
        origin = '<a href="%s">%s</a>' % (telegram_html.href(job['origin']),
                                          telegram_html.escape(screens._origin(job)[:100]))
    else:
        origin = telegram_html.escape(job['origin'][:100])
    return '🎙 <b>%s</b>\n%s\n\n%s' % (title, origin, get_message('studioCaption', job.get('ui_lang')))


def send_audio(job, recording) -> str | bool:
    """The MP3 to the chat, replying to the text it was made from: its file_id (True when Telegram did not
    say one) if Telegram took it, else False."""
    from agent.bot_telebot import bot
    from lib.telegram.general.errors import bot_blocked_reaction, get_timeout_from_error_bot
    from lib.telegram.telebot.types import ApiException, ApiTelegramException
    try:
        with open(recording.path, 'rb') as audio:
            sent = bot.send_audio(job['chat_id'], audio, caption=caption(job), parse_mode='HTML',
                           title=job['title'][:64], performer=PERFORMER,
                           duration=int(recording.seconds), reply_to_message_id=job.get('reply_to'),
                           allow_sending_without_reply=True if job.get('reply_to') else None)
        return getattr(getattr(sent, 'audio', None), 'file_id', None) or True
    except (ApiTelegramException, ApiException) as e:
        if get_timeout_from_error_bot(e) or bot_blocked_reaction(e, job['chat_id']):
            logger.warn('studio: audio not sent:', e)
            return False
        logger.err('studio: audio not sent:', e)
    return False


class Undelivered(Exception):
    pass


def process(job, session, spent, send=send_audio, edit=None) -> float:
    """Make and send the podcast; its seconds. `spent['usd']` grows with what each call cost."""
    from app.service.ai import paid_models
    if edit is None:
        from lib.telegram.general.message_master import message_editor as edit
    lang = job.get('ui_lang')
    if not job.get('text'):
        raise scripts.ScriptFailed('no text')
    _show_status(job, get_message('studioWriting', lang), edit)
    model = paid_models.summary_model(job['chat_id']) or config.ai_summary_model
    script = scripts.write(job['text'], job['minutes'], job.get('lang'), model, session,
                           truncated=bool(job.get('truncated')), kind=job['kind'])
    spent['usd'] += script.cost_usd

    def progress(done, total):
        _show_status(job, get_message('studioRecording', lang).format(done=done, total=total), edit)

    progress(0, len(tts.chunks(script.turns)))
    recording = tts.record(script.turns, config.studio_tts_model, config.studio_voices, work_dir(), budget(),
                           session, progress)
    spent['usd'] += recording.seconds / 60.0 * rates.get('studio_tts_usd_minute')
    try:
        sent = send(job, recording)
        if not sent:
            raise Undelivered('Telegram did not take the audio')
        if isinstance(sent, str):  # the same text, language, length and voices again: this file at once
            try:
                studio.remember(job['text_hash'], studio.PODCAST,
                                screens.podcast_variant(job.get('lang'), job['minutes']), sent, spent['usd'])
            except Exception as e:
                logger.warn('studio/cache:', job['id'], type(e).__name__)
    finally:
        try:
            os.unlink(recording.path)
        except FileNotFoundError:
            pass
    analytics_events.track(job['chat_id'], 'studio_ready', {
        'kind': job['kind'], 'minutes': job['minutes'], 'seconds': int(recording.seconds),
        'words': script.words, 'parts': recording.parts, 'model': model})
    return recording.seconds


def handle(job, session, send=send_audio, edit=None):
    if edit is None:
        from lib.telegram.general.message_master import message_editor as edit
    spent = {'usd': 0.0}
    try:
        seconds = process(job, session, spent, send, edit)
    except Exception as e:
        logger.warn('studio/job', job['id'], type(e).__name__, e)
        if spent['usd']:
            usage.record_studio(job['chat_id'], job['ref'], spent['usd'])
        if studio.retry_or_fail(job, spent['usd']):
            analytics_events.track(job['chat_id'], 'studio_failed', {'kind': job['kind'], 'error': type(e).__name__})
            _show_card(job, 'studioFailed', edit)
        return False
    studio.finish(job['id'], round(seconds), spent['usd'])
    usage.record_studio(job['chat_id'], job['ref'], spent['usd'])
    _show_card(job, 'studioReady', edit)
    return True


def cleanup():
    studio.cleanup()
    cutoff = time.time() - 3 * 3600
    for name in os.listdir(work_dir()) if os.path.isdir(work_dir()) else ():
        path = os.path.join(work_dir(), name)
        try:
            if os.path.getmtime(path) < cutoff:
                os.unlink(path)
        except OSError:
            pass


def studio_watcher():
    logger.log('Studio watcher started')
    session = requests.Session()
    cleaned_at = 0
    while True:
        try:
            if time.time() - cleaned_at > CLEANUP_SECONDS:
                try:
                    cleanup()
                except Exception as e:
                    logger.warn('studio cleanup:', type(e).__name__, e)
                cleaned_at = time.time()
            job = studio.claim()
            if job is None:
                time.sleep(IDLE_SLEEP_SECONDS)
                continue
            handle(job, session)
        except Exception as e:
            logger.err('studio_watcher/loop:', e)
            time.sleep(IDLE_SLEEP_SECONDS)
