# -*- coding: utf-8 -*-
"""Drain ai_requests in the jobs process: transcript, summary, message.

One request at a time: a summary waits for a download, ffmpeg and two APIs,
and the server has one CPU. The transcript and the summary are cached
(db/ai.py), so a second request for the same episode costs nothing. What a
new summary cost is written to the usage ledger for the chat that asked,
and the request is charged the audio Whisper measured (the feed's length was
an estimate) or nothing when someone else's summary served it.

A tap's request carries its status line (ai_requests.status_message): it is
edited as the work goes (downloading, transcribing part n of m, writing) and
at the end into the summary itself, or into "could not". Editing it keeps it
a reply to the audio, so the times still play the episode. A status line that
cannot be edited (deleted) leaves the summary to a new message, as before.

A transcript request (ai.TRANSCRIPT, the Transcript button) stops after the
transcript: no model call; the file goes as a reply to the audio and the
status line is deleted. It is charged what Whisper measured, nothing when the
transcript was made before or came from the feed. A summary whose transcript
was made before is charged nothing when this chat paid for that audio already
(ai.audio_paid): the hours pay for transcription, the model call is cents.

A chat with the better models (app/service/ai/paid_models.py) gets its new
transcripts made with speakers (Whisper's one is made again for it) and its
summaries by the paid model; the cache then serves those to everyone.

A person may cancel a request until the first model is asked for it: `transcript.from_audio` is stopped while the
file comes, `ai.begin` stands before every first call, and what is cancelled ends here with no word and no charge.

A result made by older code (app/service/ai/engines.py) is made anew when it is asked for here: nobody is sent
here for a summary or a transcript that is there, but by its "Redo". A summary of the transcript there is costs
no hours, a transcript is charged as a new one, and a failure leaves the old one.
"""
import time

import requests

from app.controller.builders.summaryModule import (clear_waiting, kept_message, made_message, send_transcript_file, summary_old,
                                                    transcript_old, waiting_message)
from app.i18n.messages import get_message
from app.service import analytics_events
from app.service.ai import once, paid_models, quota, summary, transcript
from db import ai, usage
from lib.requests import requesterModule
from lib.telegram.general.message_master import message_deleter, message_editor, outer_sender
from lib.tools.logger import logger

IDLE_SLEEP_SECONDS = 5
STOP_CHECK_SECONDS = 2  # how often a download asks whether it was cancelled

requester = requesterModule.Requester(attempts=0, total_attempts=0)


def admission(request, speakers):
    """transcript.from_audio's `admit`: the audio as measured, not the feed's itunes:duration, is what the
    request may cost. More than it reserved must fit the chat's quota and budget now (else AudioRefused,
    no model asked) and is reserved; the paid model only while that length fits its hours. An episode
    the chat bought (app/service/ai/once.py) is paid for whatever its length: no quota asked or reserved."""
    reserved = int(request.get('seconds') or 0)

    def admit(measured):
        models = _models(measured)
        _begin(request)  # the next thing done is a model's call
        return models

    def _models(measured):
        extra = int(measured) - reserved
        if extra > 0 and not once.covers(request['chat_id'], request.get('ref')):
            if not quota.check(request['chat_id'], extra).allowed:
                raise transcript.AudioRefused('the audio is %d s longer than reckoned: over the quota' % extra)
            if request.get('id'):
                ai.reserve_seconds(request['id'], measured)
        if speakers and (extra <= 0 or paid_models.speakers_fit(request['chat_id'], measured)):
            return paid_models.speaker_models()
        return None
    return admit


def _begin(request):
    """Raises ai.Cancelled when the request was cancelled; else it cannot be any more."""
    if request.get('id'):
        ai.begin(request['id'])


def stopper(request, clock=time.monotonic):
    """`stop()` for a download: raises ai.Cancelled soon after the request was cancelled."""
    asked = [clock()]

    def stop():
        if request.get('id') and clock() - asked[0] >= STOP_CHECK_SECONDS:
            asked[0] = clock()
            if (ai.request(request['id']) or {}).get('status') == ai.CANCELLED:
                raise ai.Cancelled()
    return stop


def episode_transcript(episode, session, progress=None, speakers=False, admit=None, redo=False, stop=None) -> tuple[transcript.Transcript, bool]:
    """(transcript, made from the audio now): cached (free now), the feed's, or Whisper's; a new one is
    cached. `speakers`: the paid model, which also makes Whisper's cached one again; `redo`: any cached one is made again.
    `progress(stage, done, total)` follows the transcription; `admit`, `stop`: transcript.from_audio's."""
    cached = ai.transcript(episode['ref'])
    upgrade = redo or speakers and cached is not None and cached['source'] == transcript.WHISPER
    if cached is not None and (episode.get('owner_chat') is not None or not upgrade):
        return transcript.Transcript(cached['text'], cached['source'], 0.0, cached['seconds']), False
    if episode.get('owner_chat') is not None:
        from app.service.ai import voice
        found = transcript.from_file(session, voice.audio_path(episode['ref']), progress,
                                     paid_models.speaker_models() if speakers else None)
        ai.save_transcript(episode['ref'], found.text, found.source, found.cost_usd, found.seconds)
        voice.remove_audio(episode['ref'])
        return found, True
    found, root = None, None
    try:
        root = transcript.episode_feed(episode)
        found = transcript.from_feed(requester, root, episode['link']) if root is not None else None
    except Exception as e:
        logger.warn('ai_watcher/feed transcript:', e)
    made = found is None
    # the feed's <language> helps tell Whisper what it hears (transcript.speech_language)
    found = found or transcript.from_audio(
        requester, session, episode['link'], progress=progress,
        speakers_model=paid_models.speaker_models() if speakers else None,
        feed_language=transcript.feed_language(root), admit=admit, stop=stop)
    ai.save_transcript(episode['ref'], found.text, found.source, found.cost_usd, found.seconds)
    return found, made


def _note_paid(request, found, made):
    """A transcript the paid model made now counts toward the chat's hours of it."""
    if made and found.source == transcript.SPEAKERS and request.get('id'):
        ai.note_paid_seconds(request['id'], round(found.seconds))


def status_updater(request, edit=message_editor):
    """progress(stage, done, total): the request's status line says what is being done, and so does its row (the web
    app reads it). Bookkeeping: an edit that fails never fails the summary."""
    message_id = request.get('status_message')

    def progress(stage, done=0, total=0):
        if request.get('id'):
            try:
                ai.set_stage(request['id'], stage, done, total)
            except Exception as e:
                logger.warn('ai_watcher/stage:', type(e).__name__, e)
        if not message_id:
            return
        try:
            # the row as it is now: a model may have been asked since, or all of it cancelled
            now = dict(request, **(request.get('id') and ai.request(request['id']) or {}))
            message = (waiting_message(now, ai.accessible_episode(request['ref'], request['chat_id']), stage, done, total)
                       if now.get('status') != ai.CANCELLED else None)
            if message is not None:
                edit(request['chat_id'], message, message_id)
        except Exception as e:
            logger.warn('ai_watcher/status:', type(e).__name__, e)
    return progress


def _under_kept(request, note, buttons=False) -> dict | None:
    if request.get('kind', ai.SUMMARY) != ai.SUMMARY:
        return None
    episode = ai.accessible_episode(request['ref'], request['chat_id'])
    return episode and episode.get('owner_chat') is None and kept_message(episode, request['lang'], request.get('reply_to'), request.get('ui_lang'),
                                       note, buttons)


def failure(request) -> dict:
    """What a request that failed for good says; under the summary the person was reading, when there is one."""
    if request.get('kind', ai.SUMMARY) == ai.SUMMARY:
        redo = ai.summary(request['ref'], request['lang']) is not None
        found = _under_kept(request, get_message('redoFailed' if redo else 'summaryDetailedFailed', request['ui_lang']),
                            buttons=True)
        if found:
            return found
    return {'type': 'text', 'text': get_message(FAILED.get(request.get('kind'), 'summaryFailed'), request['ui_lang'])}


def deliver(request, message, send=outer_sender, edit=message_editor):
    """The result: the status line edited into it, else a new message."""
    if request.get('status_message'):
        try:
            edit(request['chat_id'], message, request['status_message'])
            return True
        except Exception as e:  # deleted by the user, too old: a message of its own
            logger.warn('ai_watcher/status result:', type(e).__name__, e)
    return bool(send(request['chat_id'], [message]))


def process(request, session, send=outer_sender, edit=message_editor, send_file=send_transcript_file,
            delete=message_deleter) -> int:
    """Send the summary (or the transcript); the seconds of quota the request is charged in the end."""
    from db import voice as batches
    if request.get('kind') in (*batches.FINAL_KINDS, batches.PART):
        from app.service.ai import voice_worker
        return voice_worker.process(request, session, send, edit, send_file)
    if request.get('kind') == ai.TRANSCRIPT:
        return process_transcript(request, session, edit, send_file, delete)
    progress = status_updater(request, edit)
    episode = ai.accessible_episode(request['ref'], request['chat_id'])
    if episode is None:
        raise summary.SummaryUnavailable('episode is not known any more')
    cached = ai.summary(request['ref'], request['lang'])
    redo = summary_old(episode, cached)
    if redo:
        cached = None
    model = None
    if cached is not None:
        _begin(request)
        text, cost, charged = cached['text'], 0.0, 0
    else:
        speakers = paid_models.speakers_fit(request['chat_id'], request['seconds'] or episode.get('seconds'))
        found, made = episode_transcript(episode, session, progress, speakers, admission(request, speakers),
                                         stop=stopper(request))
        _note_paid(request, found, made)
        if not made and (redo or ai.audio_paid(request['chat_id'], request['ref'], exclude=request.get('id'),
                                               done_only=True)):
            charged = 0  # made anew, or this chat paid for the audio (its transcript): the model call is cents
        else:
            charged = round(found.seconds) or request['seconds']
        _begin(request)  # the transcript was there: this is the first model asked
        progress('write')
        model = paid_models.summary_model(request['chat_id'])
        language, length = summary.of_key(request['lang'])
        try:
            text, summary_cost = summary.summarize(
                found.text, episode['title'], episode['show'], language, session=session, model=model,
                **({'voice': 'batch' if episode['ref'].startswith('b_') else True}
                   if episode.get('owner_chat') is not None else {'length': length}))
        except Exception:
            # the transcript is cached and billed: a retry reads it for free, so book it now
            if found.cost_usd:
                usage.record_ai(request['chat_id'], request['ref'], found.cost_usd)
            raise
        cost = found.cost_usd + summary_cost
        ai.save_summary(request['ref'], request['lang'], text, cost)
    if episode.get('owner_chat') is not None:
        from app.service.ai.voice_worker import charged as voice_charge
        charged = voice_charge(request)
    usage.record_ai(request['chat_id'], request['ref'], cost)
    delivered = deliver(request, made_message(episode, request['lang'], {'text': text, 'created_at': time.time()},
                                              request.get('reply_to'), request.get('ui_lang')),
                        send, edit)
    if episode.get('owner_chat') is not None and not delivered:
        raise summary.SummaryUnavailable('voice summary was not delivered')
    analytics_events.track(request['chat_id'], 'summary_ready',
                           {'cached': cached is not None, 'seconds': charged, 'model': model,
                            'length': summary.of_key(request['lang'])[1], 'redo': redo,
                            'source': 'voice' if episode.get('owner_chat') is not None else 'podcast'})
    return charged


def process_transcript(request, session, edit=message_editor, send_file=send_transcript_file,
                       delete=message_deleter) -> int:
    """The transcript alone, as a file replying to the audio; the status line goes. Charged the audio
    transcribed, nothing when the transcript was made before or came from the feed."""
    episode = ai.accessible_episode(request['ref'], request['chat_id'])
    if episode is None:
        raise summary.SummaryUnavailable('episode is not known any more')
    wants = paid_models.speakers(request['chat_id'])
    speakers = wants and paid_models.speakers_fit(request['chat_id'], request['seconds'] or episode.get('seconds'))
    redo = transcript_old(episode, ai.transcript(request['ref']))
    found, made = episode_transcript(episode, session, status_updater(request, edit), speakers,
                                     admission(request, speakers), redo=redo, stop=stopper(request))
    _begin(request)  # the feed's, or one made meanwhile: no model was asked, and it may have been cancelled
    _note_paid(request, found, made)
    charged = (round(found.seconds) or request['seconds']) if made else 0
    usage.record_transcript(request['chat_id'], request['ref'], found.cost_usd if made else 0.0)
    delivered = send_file(request['chat_id'], episode, found.text, found.source, request.get('ui_lang'), request.get('reply_to'),
              over_quota=wants and not speakers)
    if episode.get('owner_chat') is not None:
        from app.service.ai.voice_worker import charged as voice_charge
        charged = voice_charge(request)
        if not delivered:
            raise summary.SummaryUnavailable('voice transcript was not delivered')
    if request.get('status_message'):
        try:
            delete(request['chat_id'], request['status_message'])
        except Exception as e:
            logger.warn('ai_watcher/status delete:', type(e).__name__, e)
    analytics_events.track(request['chat_id'], 'transcript_ready',
                           {'source': found.source, 'made': made, 'redo': redo, 'seconds': charged,
                            'model': (found.model or paid_models.transcribe_model(speakers)) if made else None})
    return charged


def _voice_member(ref):
    return ai._one(None, 'SELECT 1 FROM voice_items WHERE ref=? LIMIT 1', (ref,)) is not None


def _refresh_voice_batch(request):
    from db import voice as batches
    batch = request['ref'] if request.get('kind') in batches.FINAL_KINDS else batches.batch_of_request(request['id'])
    if batch:
        from app.service.ai import voice
        try:
            voice.refresh(batch, request['chat_id'], request.get('ui_lang'), voice.CARD_GAP)
        except Exception as error:
            logger.warn('voice batch card:', type(error).__name__)


FAILED = {ai.SUMMARY: 'summaryFailed', ai.TRANSCRIPT: 'transcriptFailed'}


def ai_watcher():
    logger.log('AI watcher started')
    session = requests.Session()
    cleaned_at = 0
    while True:
        try:
            if time.time() - cleaned_at > 3600:
                from app.service.ai import voice
                try:
                    voice.cleanup()
                except Exception as error:
                    logger.warn('voice cleanup:', type(error).__name__)
                cleaned_at = time.time()
            request = ai.claim()
            if request is None:
                time.sleep(IDLE_SLEEP_SECONDS)
                continue
            try:
                charged = process(request, session)
                ai.finish(request['id'], 'done', seconds=charged)
                _refresh_voice_batch(request)
            except ai.Cancelled:
                logger.log('ai_watcher/request', request['id'], 'cancelled')
                clear_waiting(request, ai.accessible_episode(request['ref'], request['chat_id']))
            except Exception as e:
                logger.warn('ai_watcher/request', request['id'], e)
                # a summary nobody tapped for (a new episode) fails quietly
                # audio longer than the request may cost fails at once: a retry would download it again
                if ai.retry_or_fail(request, final=isinstance(e, transcript.AudioRefused)) and not request.get('auto'):
                    from app.service.ai import voice
                    if not _voice_member(request['ref']):
                        voice.remove_audio(request['ref'])
                    _refresh_voice_batch(request)
                    try:
                        deliver(request, failure(request))
                    except Exception as notify_error:
                        logger.warn('ai_watcher/notify', notify_error)
        except Exception as e:
            logger.err('ai_watcher/loop:', e)
            time.sleep(IDLE_SLEEP_SECONDS)
