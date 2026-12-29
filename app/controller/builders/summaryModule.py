# -*- coding: utf-8 -*-
"""The "Summary" button under an episode (app/service/ai), and questions about it.

A summary someone already made is sent at once, to anyone. A new one is
queued for the jobs process (app/jobs/ai_watcher.py) if the episode's length
fits what is left of the plan's hours; without a plan, or over the quota,
the user gets the plans (on the top plan only what is left: there is no bigger one).

A summary is a reply to the episode's audio: Telegram turns its times
("12:40 – ...") into links that play the episode from there. Under it,
"Ask" opens the route `ask` (summary.ASK_ACTION): the text the user sends
next is a question, answered from the cached transcript in this worker (one
model call with a short timeout), as a reply to the audio too. A running plan
asks its plan's questions a day (quota.questions, a trial fewer). "Done" leaves: its button
goes and the episode's podcast page comes as a new message at the bottom
(Back on it: the menu); the menu when the podcast is not known or gone (a
plain `menu` tap would redraw the old question screen up the chat). A text after
ASK_IDLE_SECONDS without a question is a search, as it was before Ask.

A podcast episode's summary is short or detailed (summary.BRIEF, DETAILED: users.flags
summary.LENGTH_FLAG, /settings, AI), each cached apart. Under a short one "More detail" turns the
message into the detailed one, in pages of a message each, and "Shorter" back: ordinary messages, as
only in a reply to the audio Telegram makes the times play it. A detailed one not made yet is queued
as any summary, with this message as its status line: the short text stays above it.

While a summary or a transcript waits and its audio comes, its status line (`waiting_message`, drawn by the
worker too) has "Cancel" (`stop_waiting`): until the first model is asked, it costs nothing.

Summary under an episode asks first which one, short or detailed (`length_question`, the owner's call): the message
with the question becomes the status line, then the summary. The setting is for those that come by themselves and for the app.

A summary or a transcript made by code we have made better since (app/service/ai/engines.py) says so and has
"Redo" under it. A summary is made anew in its message, from the transcript there is: no hours. A transcript is
made anew from the audio, charged as a new one (the feed's is read again, free), and comes as a new file.

"Transcript" (summary.TRANSCRIPT_ACTION), under the audio next to Summary and
under a summary next to Ask, sends the episode's transcript as a .txt file
replying to the audio. One made before (for a summary or a transcript) is
free to anyone, as a summary is; so is the one the feed publishes, read at
the tap. Otherwise only the transcript is queued (ai.TRANSCRIPT: no model
call), charged the episode's length like a summary, through the same quota
and offers. A chat charged for an episode's audio once is not charged again
for it (ai.audio_paid): a summary after its transcript, or the reverse.
"""
import io
import json
import re
import time
from types import SimpleNamespace

from app.controller.general.notify import notify, render_outdated_screen
from app.i18n.messages import get_message
from app.repository.storage import storage
from app.routes.screen_state import state_lost
from app.service import analytics_events
from app.service.ai import engines, once, paid_models, quota as ai_quota, summary, transcript
# the over-quota offer is shared with automatic summaries (app/service/ai/auto.py)
from app.service.ai.offer import offer_message
from config import db_path
from db import ai, usage
from db.sqliteAdapter import SQLighter
from lib.markup import telegram_html
from lib.telegram.general.errors import bot_blocked_reaction, get_timeout_from_error_bot, log_caught
from lib.telegram.general.message_master import (build_markup, message_deleter, message_editor, outer_sender,
                                                    render_messages)
from lib.telegram.telebot.types import ApiException, ApiTelegramException
from lib.tools.logger import logger


def summary_message(episode, text, ref=None, reply_to=None, language_code=None, length=summary.BRIEF, page=1,
                    brief=False, note=None, old=False) -> dict:
    """The summary; with `ref` its buttons, with `reply_to` a reply to the audio message. A detailed one is
    shown by the `page`; `brief`: there is a short one to go back to. `note`: a line under the text; `old`: it can be made anew."""
    pages = summary.pages(text) if length == summary.DETAILED else [text]
    page = min(max(1, page), len(pages))
    text = pages[page - 1]
    header = telegram_html.escape(telegram_html.plain_text(episode['show'])) + ' – ' \
        + telegram_html.escape(telegram_html.plain_text(episode['title']))
    message = {'type': 'text', 'text': '📝 <b>%s</b>\n\n%s' % (header, telegram_html.escape(text)),
               'disable_web_page_preview': True}
    if episode.get('owner_chat') is not None:
        message['text'] = '📝 <b>%s</b>\n\n%s' % (get_message('voiceBatchTitle' if episode['ref'].startswith('b_') else 'voiceTitle', language_code), telegram_html.escape(text))
    if ref:
        message['reply_markup'] = [[{'text': get_message('askButton', language_code or 'en'),
                                     'callback_data': summary.ask_button_data(ref, reply_to)},
                                    {'text': get_message('transcriptButton', language_code or 'en'),
                                     'callback_data': summary.transcript_button_data(ref, reply_to)}]]
        if episode.get('owner_chat') is None:
            message['reply_markup'] = _length_rows(ref, reply_to, language_code or 'en', length, page, len(pages),
                                                   brief, old) + message['reply_markup']
    if note:
        message['text'] += '\n\n<i>%s</i>' % telegram_html.escape(note)
    if episode.get('owner_chat') is not None:
        from app.service.ai.voice import button
        message.setdefault('reply_markup', []).append([button('voiceBack', language_code, ':help')])
    if reply_to:
        message['reply_to'] = int(reply_to)
    return message


def _length_rows(ref, audio, language_code, length, page, pages, brief, old) -> list:
    """Redo under an old one, the pages of a detailed summary (each button says where it leads), the other length."""
    def button(text, view):
        return {'text': text, 'callback_data': summary.view_button_data(ref, audio, view)}
    redo = [[button(get_message('redoButton', language_code), summary.redo_view(length))]] if old else []
    if length != summary.DETAILED:
        return redo + [[button(get_message('summaryMore', language_code), 1)]]
    turns = ([button('❮ %d/%d' % (page - 1, pages), page - 1)] if page > 1 else []) \
        + ([button('%d/%d ❯' % (page + 1, pages), page + 1)] if page < pages else [])
    return redo + ([turns] if turns else []) + ([[button(get_message('summaryLess', language_code), 0)]] if brief else [])


def summary_old(episode, made) -> bool:
    """Can the summary `made` (its row) be made better now? Never a private recording's."""
    return made is not None and episode.get('owner_chat') is None and engines.old(engines.SUMMARY, made['created_at'])


def made_message(episode, key, made, audio, language_code, page=1, note=None, buttons=True) -> dict:
    """The message of a summary made: `made` its row (`text`, `created_at`), `key` its cache key (summary.cache_key)."""
    language, length = summary.of_key(key)
    old = summary_old(episode, made)
    if old and note is None:
        note = get_message('redoSummaryNote', language_code)
    return summary_message(episode, made['text'], episode['ref'] if buttons else None, audio, language_code, length, page,
                           brief=length == summary.DETAILED and ai.summary(episode['ref'], language) is not None,
                           note=note, old=old)


def kept_message(episode, key, audio, language_code, note, buttons=False) -> dict | None:
    """What the person was reading, with a line under it, while the summary `key` is being made or when it could
    not be: the old one of the same key, or the short one a detailed one was asked from. None: there is neither."""
    made = ai.summary(episode['ref'], key)
    language, length = summary.of_key(key)
    if made is None and length == summary.DETAILED:
        key, made = language, ai.summary(episode['ref'], language)
    return made and made_message(episode, key, made, audio, language_code, note=note, buttons=buttons)


def summary_key(chat_id, language_code, length=None) -> str:
    """The cache key of the chat's summaries of episodes: the language and the length it chose, or `length`."""
    db_users = SQLighter(db_path)
    try:
        preference = db_users.get_user_flag(chat_id, summary.LANGUAGE_FLAG)
        length = length or db_users.get_user_flag(chat_id, summary.LENGTH_FLAG)
    finally:
        db_users.close()
    return summary.cache_key(summary.summary_language(preference, language_code), length)


def request_summary(data):
    language_code = data['language_code']
    if not summary.enabled():
        notify(data['callback'], data['message'], get_message('summaryUnavailable', language_code))
        return
    try:
        call = json.loads(data['callback'].data)
        ref, view, audio, asked = str(call['r']), call.get('v'), int(call.get('m') or 0) or None, bool(call.get('c'))
        view = None if view is None else int(view)
    except (AttributeError, TypeError, ValueError, KeyError):
        ref, view, audio, asked = None, None, None, False
    episode = ai.accessible_episode(ref, data['chat_id']) if ref else None
    if episode is None:
        notify(data['callback'], data['message'], get_message('screenOutdated', language_code))
        return
    if view is not None and episode.get('owner_chat') is None:
        return _turn_summary(data, episode, view, audio, asked)

    audio = getattr(data['message'], 'message_id', None)  # the button is on the episode's audio
    if episode.get('owner_chat') is None:
        return _ask_length(data, episode, audio)
    from app.service.ai import voice
    lang = voice.language(data['chat_id'], language_code)
    cached = ai.summary(ref, lang)
    if cached is not None:
        notify(data['callback'], data['message'], '')
        # a reply to the audio, not a screen: the menu the user had stays
        outer_sender(data['chat_id'], [made_message(episode, lang, cached, audio, language_code)])
        usage.record_ai(data['chat_id'], ref, 0.0)
        return

    quota = _quota(data['chat_id'], episode)
    if not quota.allowed:
        notify(data['callback'], data['message'], '')
        render_messages(data['chat_id'], [offer_message(language_code, quota)])
        return
    notify(data['callback'], data['message'], '')
    _queue_summary(data['chat_id'], episode, lang, quota.needed, audio, language_code)


def _ask_length(data, episode, audio):
    """Summary under an episode: which one. A chat that can have neither (none is made, no hours or no plan) hears so
    at once, not after a choice."""
    chat_id, language_code = data['chat_id'], data['language_code']
    notify(data['callback'], data['message'], '')
    if not any(ai.summary(episode['ref'], summary_key(chat_id, language_code, length))
               for length in (summary.BRIEF, summary.DETAILED)):
        quota = _quota(chat_id, episode)
        if not quota.allowed:
            render_messages(chat_id, [offer_message(
                language_code, quota, once_rows=_once_rows(chat_id, quota, episode, audio, once.SUMMARY, language_code))])
            return
    # a reply to the audio, not a screen: the menu the user had stays
    outer_sender(chat_id, [length_question(episode['ref'], audio, language_code)])


def length_question(ref, audio, language_code) -> dict:
    def button(name, view):
        label = get_message(name, language_code)
        return {'text': label[:1].upper() + label[1:], 'callback_data': summary.view_button_data(ref, audio, view, asked=True)}
    message = {'type': 'text', 'text': get_message('aiLengthAsk', language_code),
               'reply_markup': [[button('aiLengthBrief', 0), button('aiLengthDetailed', 1)],
                                _stop_row(language_code, asked=True)]}
    if audio:
        message['reply_to'] = int(audio)
    return message


def _turn_summary(data, episode, view, audio, asked=False):
    """A button under a summary: the message turns into the short one (`view` 0) or a page of the
    detailed one, or is made anew (summary.redo_view). `asked`: under "Which summary?", the same."""
    chat_id, language_code = data['chat_id'], data['language_code']
    message_id = getattr(data['message'], 'message_id', None)
    redo, length = summary.of_view(view)
    key = summary_key(chat_id, language_code, length)
    made = ai.summary(episode['ref'], key)
    redo = redo and summary_old(episode, made)  # else someone has made it anew since: that one
    if made is not None and not redo:
        notify(data['callback'], data['message'], '')
        show_result(chat_id, made_message(episode, key, made, audio, language_code, view), message_id)
        if asked:
            usage.record_ai(chat_id, episode['ref'], 0.0)
        return
    note = get_message('summaryStatusQueued', language_code)  # a long transcription may be before it
    running = ai.request_progress(chat_id, episode['ref'], key)
    if running is not None:  # asked from another message: it comes there
        notify(data['callback'], data['message'], note)
        if asked and running['status_message']:
            clear_waiting({'chat_id': chat_id, 'status_message': message_id}, None)
        elif asked:  # nobody has seen it asked for (a new episode's, the app's): it comes here now
            show_result(chat_id, {'type': 'text', 'text': note, 'reply_markup': [_stop_row(language_code)]}, message_id)
            ai.enqueue(chat_id, episode['ref'], key, 0, reply_to=audio, status_message=message_id)
        return
    quota = _quota(chat_id, episode, redo=redo)
    notify(data['callback'], data['message'], '')
    if not quota.allowed:
        render_messages(chat_id, [offer_message(
            language_code, quota, once_rows=_once_rows(chat_id, quota, episode, audio, once.SUMMARY, language_code))])
        return
    waiting = kept_message(episode, key, audio, language_code, note) or asked and {'type': 'text', 'text': note}
    if not waiting:  # no short one in the language chosen since: a status line of its own
        _queue_summary(chat_id, episode, key, quota.needed, audio, language_code)
        return
    waiting['reply_markup'] = [_stop_row(language_code)]
    # drawn first: the worker's edits come after it
    show_result(chat_id, waiting, message_id)
    ai.enqueue(chat_id, episode['ref'], key, quota.needed, reply_to=audio, status_message=message_id)


def _queue_summary(chat_id, episode, lang, seconds, audio, language_code):
    # a status line under the audio, edited by the worker as it goes and into the summary (ai_watcher)
    status = _queued_line(chat_id, episode, ai.SUMMARY, lang, audio, language_code)
    _, new = ai.enqueue(chat_id, episode['ref'], lang, seconds, reply_to=audio, status_message=status)
    if not new and status:  # a second tap: the first one's line is already there
        try:
            message_deleter(chat_id, status)
        except Exception:
            pass


STATUS = {'queued': 'summaryStatusQueued', 'download': 'summaryStatusDownloading',
          'transcribe': 'summaryStatusTranscribing', 'write': 'summaryStatusWriting'}
TRANSCRIPT_STATUS = {'queued': 'transcriptStatusQueued', 'download': 'transcriptStatusDownloading',
                     'transcribe': 'transcriptStatusTranscribing'}


def status_text(kind, key, stage, done, total, language_code) -> str | None:
    if kind == ai.TRANSCRIPT:
        name = TRANSCRIPT_STATUS.get(stage)
    else:
        detailed = summary.of_key(key or '')[1] == summary.DETAILED
        name = 'summaryDetailedWriting' if detailed and stage == 'write' else STATUS.get(stage)
    return name and get_message(name, language_code).format(done=done, total=total)


def waiting_message(request, episode, stage, done=0, total=0) -> dict | None:
    """The status line of a request (its row and `ui_lang`) at this stage, under what the person was reading (the old
    summary, the short one) while there is one. Cancel stands under it until a model is asked. None: nothing to say."""
    language_code, kind = request.get('ui_lang'), request.get('kind') or ai.SUMMARY
    text = status_text(kind, request.get('lang'), stage, done, total, language_code)
    if text is None:
        return None
    podcast = episode is not None and episode.get('owner_chat') is None
    message = (kept_message(episode, request['lang'], request.get('reply_to'), language_code, text)
               if podcast and kind == ai.SUMMARY else None)
    message = message or {'type': 'text', 'text': text}
    if podcast and stage in ('queued', 'download') and not request.get('started'):
        message['reply_markup'] = [_stop_row(language_code)]
    return message


def _stop_row(language_code, asked=False) -> list:
    return [{'text': get_message('studioCancel', language_code), 'callback_data': summary.stop_button_data(asked)}]


def _queued_line(chat_id, episode, kind, key, audio, language_code) -> int | None:
    message = waiting_message({'kind': kind, 'lang': key, 'reply_to': audio, 'ui_lang': language_code}, episode, 'queued')
    return status_line(chat_id, message['text'], audio, message.get('reply_markup'))


def stop_waiting(data):
    """Cancel, under a status line or under "Which summary?" (there nothing is asked for yet)."""
    message_id = getattr(data['message'], 'message_id', None) or 0
    request = ai.waiting(data['chat_id'], message_id)
    episode = ai.accessible_episode(request['ref'], data['chat_id']) if request else None
    if episode is None:
        asked = bool(json.loads(data['callback'].data).get('c'))
        notify(data['callback'], data['message'], '' if asked else get_message('screenOutdated', data['language_code']))
        if asked:
            clear_waiting({'chat_id': data['chat_id'], 'status_message': message_id}, None)
        return
    request = dict(request, ui_lang=data['language_code'])
    result = ai.cancel(request['id'])
    if result == ai.GONE:  # it has just come
        notify(data['callback'], data['message'], '')
        return
    notify(data['callback'], data['message'], get_message(
        'aiCancelled' if result == ai.CANCELLED else 'aiCancelLate', data['language_code']))
    if result == ai.CANCELLED:
        clear_waiting(request, episode)


def clear_waiting(request, episode, edit=message_editor, delete=message_deleter):
    """After a cancel: the line goes, the audio with its buttons is above it; what the person was reading comes
    back with its own. The worker does it as well: it may have drawn the line once more meanwhile."""
    if not request.get('status_message'):
        return
    kept = None
    if episode is not None and episode.get('owner_chat') is None and (request.get('kind') or ai.SUMMARY) == ai.SUMMARY:
        kept = kept_message(episode, request['lang'], request.get('reply_to'), request.get('ui_lang'), None, buttons=True)
    try:
        if kept:
            edit(request['chat_id'], kept, request['status_message'])
        else:
            delete(request['chat_id'], request['status_message'])
    except Exception as e:  # done by the other of the two already
        logger.log('ai cancel, status line:', type(e).__name__)


def _quota(chat_id, episode, redo=False):
    """The plan's quota for a new summary or transcript of the episode; an episode the chat bought
    (app/service/ai/once.py) takes none of it. `redo`: a summary made anew of the transcript there is takes no
    hours, only a plan with AI."""
    if episode.get('owner_chat') is None and once.covers(chat_id, episode['ref']):
        return once.paid_quota()
    if redo and ai.transcript(episode['ref']) is not None:
        return ai_quota.check(chat_id, 0)
    return ai_quota.check(chat_id, _needed(chat_id, episode))


def _once_rows(chat_id, quota, episode, audio, kind, language_code) -> list:
    """This episode's AI for Stars, offered only where the plans are (no AI in the chat's plan);
    each offer is the event `ai_once_offer {asked}`, what its reading counts."""
    if quota.limit or quota.budget:
        return []
    try:
        rows = once.offer_rows(episode, audio, kind, language_code)
    except Exception as e:  # never in the way of the plans
        logger.warn('ai once offer:', type(e).__name__, e)
        return []
    if rows:
        analytics_events.track(chat_id, 'ai_once_offer', {'asked': kind})
    return rows


def start_bought(chat_id, ref, kind, audio, language_code) -> bool:
    """After the payment for one episode's AI: what was asked, as a tap with a plan would give it (the
    summary or the file at once when made, else queued with a status line). False: the episode is gone."""
    episode = ai.accessible_episode(ref, chat_id)
    if episode is None:
        return False
    if kind == once.TRANSCRIPT:
        found = ai.transcript(ref)
        if found is not None:
            if send_transcript_file(chat_id, episode, found['text'], found['source'], language_code, audio,
                                    old=transcript_old(episode, found)):
                usage.record_transcript(chat_id, ref, 0.0)
            return True
        status = _queued_line(chat_id, episode, ai.TRANSCRIPT, '', audio, language_code)
        ai.enqueue(chat_id, ref, '', 0, reply_to=audio, status_message=status, kind=ai.TRANSCRIPT)
        return True
    lang = summary_key(chat_id, language_code)
    cached = ai.summary(ref, lang)
    if cached is not None:
        outer_sender(chat_id, [made_message(episode, lang, cached, audio, language_code)])
        usage.record_ai(chat_id, ref, 0.0)
        return True
    _queue_summary(chat_id, episode, lang, 0, audio, language_code)
    return True


def _needed(chat_id, episode) -> int:
    """The seconds a new summary or transcript takes from the quota: none when this chat's own
    request for the episode was charged its audio already (the transcript is paid for)."""
    if episode.get('owner_chat') is not None and ai.transcript(episode['ref']) is not None:
        return 0
    return 0 if ai.audio_paid(chat_id, episode['ref']) else ai_quota.seconds_needed(episode)


def status_line(chat_id, text, reply_to=None, rows=None) -> int | None:
    """A status message (a reply to the audio when known); its id, None if it did not go."""
    structure = {'type': 'text', 'text': text}
    if rows:
        structure['reply_markup'] = rows
    if reply_to:
        structure['reply_to'] = int(reply_to)
    try:
        sent = outer_sender(chat_id, [structure])
        return int(sent[0]['id']) if sent and sent[0].get('id') else None  # message_master's result
    except Exception as e:
        logger.warn('summary status:', type(e).__name__, e)
        return None


_MARK = re.compile(r' (?=\[\d+:\d\d(?::\d\d)?\] )')
_SENTENCE_END = re.compile(r'(?<=[.!?…。؟])\s+')
PARAGRAPH_CHARS = 700


def _paragraphs(text) -> str:
    """A transcript without time marks (one line of up to 45k characters before 2026-10-22, or the
    feed's plain text): paragraphs of about PARAGRAPH_CHARS, broken after a sentence."""
    paragraphs, current = [], ''
    for sentence in _SENTENCE_END.split(text):
        current = (current + ' ' + sentence).strip()
        if len(current) >= PARAGRAPH_CHARS:
            paragraphs.append(current)
            current = ''
    return '\n\n'.join(paragraphs + ([current] if current else []))


def transcript_file(episode, text) -> tuple[str, bytes]:
    """(file name, UTF-8 text) of an episode's transcript: the show, the title and the audio's link,
    then the text with a line for each time mark (paragraphs when it has none)."""
    title = telegram_html.plain_text(episode['title']).strip()
    text = str(text).strip()
    text = _MARK.sub('\n', text) if _MARK.search(text) else _paragraphs(text)
    lines = [telegram_html.plain_text(episode['show']).strip(), title, episode['link'], '', text, '']
    # what a file name cannot hold on some system goes; Telegram keeps any other letter
    name = ' '.join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', title).split())[:60].strip(' .') or 'transcript'
    return name + '.txt', '\n'.join(lines).encode('utf-8')


def transcript_old(episode, found) -> bool:
    """Can the transcript `found` (its row) be made better now? Never a private recording's: its audio is deleted."""
    return (found is not None and episode.get('owner_chat') is None
            and engines.old(engines.TRANSCRIPT, found.get('created_at')))


def send_transcript_file(chat_id, episode, text, source, language_code, reply_to=None, over_quota=False,
                         old=False) -> bool:
    """The transcript as a .txt file replying to the audio; True if Telegram took it. One we made says it
    may have mistakes; under Whisper's, a chat without a paid plan reads what a paid one's would have.
    `old`: it can be made anew, and has the button."""
    name, body = transcript_file(episode, text)
    caption = '📄 <b>%s – %s</b>' % (telegram_html.escape(telegram_html.plain_text(episode['show'])[:200]),
                                     telegram_html.escape(telegram_html.plain_text(episode['title'])[:300]))
    if episode.get('owner_chat') is not None:
        caption = '📄 <b>%s</b>' % get_message('voiceBatchTitle' if episode['ref'].startswith('b_') else 'voiceTitle', language_code)
    if source in (transcript.WHISPER, transcript.SPEAKERS, 'voice_batch'):
        caption += '\n' + get_message('transcriptMachine', language_code)
    note = paid_models.transcript_note(chat_id, source, language_code, over_quota=over_quota)
    if note:
        caption += '\n\n' + note
    if not old:
        return send_document(chat_id, name, body, caption, reply_to)
    caption += '\n\n<i>%s</i>' % get_message(
        'redoSummaryNote' if source == transcript.FEED else 'redoTranscriptNote', language_code)
    return send_document(chat_id, name, body, caption, reply_to, rows=[[{
        'text': get_message('redoButton', language_code),
        'callback_data': dict(summary.transcript_button_data(episode['ref'], reply_to), n=1)}]])


# the feed's transcript is read at the tap, in the incoming worker: it must not hang there
FEED_TRANSCRIPT_TIMEOUT = (5, 20)


def _feed_transcript(episode):
    """The transcript the episode's feed publishes (the feed's last copy, feed_cache), cached for
    everyone; None when it has none or it cannot be read now."""
    if episode.get('owner_chat') is not None:
        return None
    from lib.requests import requesterModule
    try:
        found = transcript.from_episode_feed(requesterModule.Requester(attempts=0, total_attempts=0), episode,
                                             cached=True, timeout=FEED_TRANSCRIPT_TIMEOUT)
    except Exception as e:
        logger.warn('transcript/feed:', episode['ref'], type(e).__name__, e)
        return None
    if found is not None:
        ai.save_transcript(episode['ref'], found.text, found.source, found.cost_usd, found.seconds)
    return found


def request_transcript(data):
    """Transcript, under the audio or under a summary: the file at once when it is made or the feed
    has it (free); else the transcript alone is queued for the jobs process (ai_watcher), charged
    the episode's length like a summary; without the hours, the same offer as a summary."""
    language_code = data['language_code']
    if not summary.enabled():
        notify(data['callback'], data['message'], get_message('summaryUnavailable', language_code))
        return
    try:
        call = json.loads(data['callback'].data)
        ref, audio, redo = str(call['r']), int(call.get('m') or 0) or None, bool(call.get('n'))
    except (AttributeError, TypeError, ValueError, KeyError):
        ref, audio, redo = None, None, False
    episode = ai.accessible_episode(ref, data['chat_id']) if ref else None
    if episode is None:
        notify(data['callback'], data['message'], get_message('screenOutdated', language_code))
        return
    # under the audio the button is on the audio itself; under a summary it names it ('m')
    audio = audio or getattr(data['message'], 'message_id', None)
    found = ai.transcript(ref)
    if redo and transcript_old(episode, found):  # else someone has made it anew since: that one
        return _redo_transcript(data, episode, found, audio)
    notify(data['callback'], data['message'], '')
    if found is None:
        found = _feed_transcript(episode)
        found = dict(found._asdict()) if found is not None else None
    # a paying chat with the better models gets Whisper's transcript made again, with speakers,
    # if its hours and its plan's budget cover it
    wants = (episode.get('owner_chat') is None and found is not None
             and found['source'] == transcript.WHISPER and paid_models.speakers(data['chat_id']))
    upgrade = wants and paid_models.speakers_fit(data['chat_id'], ai_quota.seconds_needed(episode))
    quota = (_quota(data['chat_id'], episode) if found is None
             else ai_quota.check(data['chat_id'], _needed(data['chat_id'], episode)) if upgrade else None)
    if found is not None and not (upgrade and quota.allowed):  # over its hours a payer gets Whisper's
        if send_transcript_file(data['chat_id'], episode, found['text'], found['source'], language_code, audio,
                                over_quota=wants, old=transcript_old(episode, found)):
            usage.record_transcript(data['chat_id'], ref, 0.0)
            analytics_events.track(data['chat_id'], 'transcript_ready', {'source': found['source'], 'made': False})
        return

    if not quota.allowed:
        render_messages(data['chat_id'], [offer_message(
            language_code, quota, transcript=True,
            once_rows=_once_rows(data['chat_id'], quota, episode, audio, once.TRANSCRIPT, language_code))])
        return
    _queue_transcript(data['chat_id'], episode, quota.needed, audio, language_code)


def _queue_transcript(chat_id, episode, seconds, audio, language_code):
    # the worker edits it as it goes (downloading, transcribing part n of m) and deletes it with the file
    status = _queued_line(chat_id, episode, ai.TRANSCRIPT, '', audio, language_code)
    _, new = ai.enqueue(chat_id, episode['ref'], '', seconds, reply_to=audio, status_message=status, kind=ai.TRANSCRIPT)
    if not new and status:  # a second tap: the first one's line is already there
        try:
            message_deleter(chat_id, status)
        except Exception:
            pass


def _redo_transcript(data, episode, found, audio):
    """An old transcript made anew: the feed's is read again, for nothing; ours is transcribed again, charged as a
    new one whoever paid for the audio before (it is transcribed twice)."""
    chat_id, language_code = data['chat_id'], data['language_code']
    if found['source'] == transcript.FEED:
        again = _feed_transcript(episode)
        notify(data['callback'], data['message'], get_message('redoFailed', language_code) if again is None else '')
        if again is not None and send_transcript_file(chat_id, episode, again.text, again.source, language_code, audio):
            usage.record_transcript(chat_id, episode['ref'], 0.0)
        return
    notify(data['callback'], data['message'], '')
    quota = redo_transcript_quota(chat_id, episode)
    if not quota.allowed:
        render_messages(chat_id, [offer_message(
            language_code, quota, transcript=True,
            once_rows=_once_rows(chat_id, quota, episode, audio, once.TRANSCRIPT, language_code))])
        return
    _queue_transcript(chat_id, episode, quota.needed, audio, language_code)


def redo_transcript_quota(chat_id, episode):
    return once.paid_quota() if once.covers(chat_id, episode['ref']) \
        else ai_quota.check(chat_id, ai_quota.seconds_needed(episode))


def send_document(chat_id, name, body, caption, reply_to=None, rows=None) -> bool:
    """A file to a chat, `rows` of buttons under it; True if Telegram took it. What it does not take (blocked, a flood) is a WARN,
    as in outer_sender."""
    from agent.bot_telebot import bot
    try:
        bot.send_document(chat_id, io.BytesIO(body), visible_file_name=name, caption=caption, parse_mode='HTML',
                          **({'reply_markup': build_markup({'reply_markup': rows})} if rows else {}),
                          reply_to_message_id=reply_to, allow_sending_without_reply=True if reply_to else None)
        return True
    except (ApiTelegramException, ApiException) as e:
        if get_timeout_from_error_bot(e) or bot_blocked_reaction(e, chat_id):
            logger.warn('transcript not sent:', e)
            return False
        log_caught(logger, error=e)
    except Exception as e:
        log_caught(logger, error=e)
    return False


def ask_offer_message(language_code, grant=None) -> dict:
    """No plan: questions come with one; every plan's invoice, as for summaries."""
    from app.service.record.free_limit import plans_offer
    plans_text, rows = plans_offer(language_code)
    return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': rows,
            'text': (get_message('aiGrantNoAi', language_code) + ' ' if grant else '')
            + get_message('askForPlans', language_code).format(limit=ai_quota.most_questions_per_day())
            + '\n\n' + plans_text.strip()}


def limit_message(language_code, questions) -> dict:
    """The day's (or the 30 days') questions are used up; a trial hears what paying gives, with the Stars page
    and change-plan (a running plan: an invoice would only top it up, as for summaries)."""
    if questions.budget:
        from app.service.ai.offer import budget_message
        return budget_message(language_code, questions.level)
    text = (get_message('askMonthLimit', language_code).format(limit=questions.month_limit) if questions.month_limit
            else get_message('askLimit', language_code).format(limit=questions.limit))
    if not questions.trial:
        return {'type': 'text', 'text': text}
    from app.service.payment.storefront import relay_nudge_markup
    return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': relay_nudge_markup(language_code),
            'text': text + ' ' + get_message('askTrialMore', language_code).format(limit=ai_quota.most_questions_per_day())}


def ask(data):
    """Route `ask`: the Ask button opens it; a message in it is a question."""
    if data['callback'] is not None:
        return open_ask(data)
    return answer_question(data)


def open_ask(data):
    language_code = data['language_code']
    if not summary.enabled():
        notify(data['callback'], data['message'], get_message('summaryUnavailable', language_code))
        return False
    try:
        call = json.loads(data['callback'].data)
        ref, audio = str(call['r']), int(call.get('m') or 0) or None
    except (AttributeError, TypeError, ValueError, KeyError):
        ref, audio = None, None
    episode = ai.accessible_episode(ref, data['chat_id']) if ref else None
    if episode is None:
        notify(data['callback'], data['message'], get_message('screenOutdated', language_code))
        return False
    if ai.transcript(ref) is None:
        notify(data['callback'], data['message'], get_message('askNeedsSummary', language_code), alert=True)
        return False
    questions = ai_quota.questions(data['chat_id'])
    if not questions.limit:
        notify(data['callback'], data['message'], '')
        outer_sender(data['chat_id'], [ask_offer_message(language_code, questions.grant)])
        return False
    if not questions.allowed:
        notify(data['callback'], data['message'], '')
        outer_sender(data['chat_id'], [limit_message(language_code, questions)])
        return False
    notify(data['callback'], data['message'], '')
    storage.set_user_state_data(data['chat_id'], 'ask', {'ref': ref, 'audio': audio, 'at': time.time()})
    render_messages(data['chat_id'], [{
        'type': 'text', 'disable_web_page_preview': True,
        'text': get_message('askPrompt', language_code).format(
            title=telegram_html.escape(telegram_html.plain_text(episode['title'])[:150]), left=questions.left),
        'reply_markup': done_markup(language_code),
    }], resending=True)


def answer_question(data):
    language_code = data['language_code']
    state = storage.get_user_state_data(data['chat_id'], 'ask')
    if state_lost(state, 'ref'):
        return render_outdated_screen(data)
    question = str(getattr(data['message'], 'text', '') or '').strip()
    if time.time() - float(state.get('at') or 0) > summary.ASK_IDLE_SECONDS or is_link(question):
        # long after the last question, or a podcast link: the user is searching, as before Ask
        return search_instead(data)
    if not question:  # a voice message, a photo
        outer_sender(data['chat_id'], [{'type': 'text', 'text': get_message('askTextOnly', language_code)}])
        return
    episode = ai.accessible_episode(state['ref'], data['chat_id'])
    found = ai.transcript(state['ref']) if episode else None
    if episode is None or found is None:
        return render_outdated_screen(data)
    questions = ai_quota.questions(data['chat_id'])
    if not questions.allowed:
        outer_sender(data['chat_id'], [limit_message(language_code, questions) if questions.limit
                                       else ask_offer_message(language_code, questions.grant)])
        return
    # "Thinking...": a reply to the audio, edited into the answer (or into "could not")
    status = status_line(data['chat_id'], get_message('askThinking', language_code), state.get('audio'))
    try:
        text, cost = summary.answer(found['text'], episode['title'], episode['show'], question,
                                    model=paid_models.summary_model(data['chat_id']),
                                    **({'voice': True} if episode.get('owner_chat') is not None else {}))
    except Exception as e:
        logger.warn('ask: no answer', state['ref'], type(e).__name__, str(e)[:200])
        show_result(data['chat_id'], {'type': 'text', 'text': get_message('askFailed', language_code)}, status)
        return
    usage.record_ask(data['chat_id'], state['ref'], cost)
    storage.set_user_state_data(data['chat_id'], 'ask', dict(state, at=time.time()))
    analytics_events.track(data['chat_id'], 'question_answered', {'left': questions.left - 1})
    answer = {'type': 'text', 'disable_web_page_preview': True,
              'text': '❓ <i>%s</i>\n\n%s' % (telegram_html.escape(question[:300]), telegram_html.escape(text)),
              'reply_markup': done_markup(language_code)}
    if state.get('audio'):
        answer['reply_to'] = int(state['audio'])
    show_result(data['chat_id'], answer, status)


def show_result(chat_id, message, status=None):
    """The status line edited into `message`; a new message when there is none or it is gone."""
    if status:
        try:
            message_editor(chat_id, message, status)
            return
        except Exception as e:
            logger.warn('ask status:', type(e).__name__, e)
    outer_sender(chat_id, [message])


def done_markup(language_code):
    return [[{'text': get_message('askDone', language_code), 'callback_data': {'tp': summary.ASK_DONE_ACTION}}]]


def finish_ask(data):
    """ "Done": the questions end here; the button goes, the episode's podcast page (else the menu)
    comes at the bottom of the chat."""
    from app.controller.builders.menuModule import construct_menu_message
    from agent.bot_telebot import bot
    notify(data['callback'], data['message'], '')
    try:
        bot.edit_message_reply_markup(data['chat_id'], data['callback'].message.message_id, reply_markup=None)
    except Exception:
        pass  # an old message: the page still comes
    channel_id = _asked_channel(data['chat_id'])
    storage.clear_user_storage(data['chat_id'])
    storage.add_user_state(data['chat_id'], 'menu')
    if channel_id is not None:
        from app.controller.builders.podcastModule import channel_query
        # opened as by a message (as a /start link opens it): a new message, the question stays above
        channel_query(dict(data, callback=None, route_name='podcast', united_data={},
                           message=SimpleNamespace(text=json.dumps({'id': channel_id}))))
        storage.add_user_state(data['chat_id'], 'podcast')
        return
    render_messages(data['chat_id'], construct_menu_message(data['language_code'], data['chat_id']),
                    resending=True)


def _asked_channel(chat_id) -> int | None:
    """The channel of the episode the questions were about, while it is in the database."""
    state = storage.get_user_state_data(chat_id, 'ask')
    episode = ai.accessible_episode(state['ref'], chat_id) if state and state.get('ref') else None
    return episode['channel_found'] if episode else None


def is_link(text) -> bool:
    return text.lower().startswith(('http://', 'https://')) and ' ' not in text


def search_instead(data):
    """A text long after the last question: the user is searching again, as before Ask."""
    from app.controller.builders import searchModule
    storage.add_user_state(data['chat_id'], 'search')
    data['route_name'], data['united_data'] = 'search', {}
    searchModule.search(data)
    return False
