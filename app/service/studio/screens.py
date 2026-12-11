"""A link or a file made into a summary, its full text or a podcast: the card, its buttons, what the bot says.

A file of a type the studio reads (source.file_type), sent in a private chat, or a link that is no
podcast feed and opens a readable page or a GitHub repository (searchModule.open_link), becomes a draft
(db/studio.py) and a card replying to it: the title, where it is from, its length, and three things to
get (the owner's call, 2026-12-09):

- "Summary": one model call in the incoming worker (brief.py), for a chat with AI (a trial too), one of
  its questions of the day (usage kind 'ask', ref 'studio:<ref>'); cached per text and language, and a
  cached one is free for anyone, as an episode's summary is. No AI: what each plan gives and their invoices.
- "Full text": the text as read, a .txt file, for everyone: it costs nothing.
- "Podcast": a plan paid for only (`studio_minutes`): the lengths that fit the minutes left; a tap reserves
  them (one transaction: two taps reserve once) and queues it for the jobs role
  (app/jobs/studio_watcher.py), which edits the card as it goes and sends the audio replying to the text.
  The same text's podcast made before (same language, length, model and voices) is sent again by its
  file_id at once and charges no minutes. Without a paid plan, or with too few minutes, the button says
  why in a message of its own, with the plans or a bigger one.

The text is kept a day for the card's buttons. Buttons carry {"tp": "st", "p": "<ref>:<action>"}: state
independent, checked against the chat on every tap (another chat's or a forged ref does nothing). Outside
the route map, so it tells Amplitude itself: `studio_card {kind, words, allowed}`, `studio_requested {kind,
output, minutes, allowed, cached}`; never the text, the title or the link.
Lock: python app/service/studio/test_studio_pipeline.py, python tools/botsim/test_studio.py
"""
import json
from urllib.parse import urlsplit

import config
from app.service.studio import source
from db import studio
from lib.markup import telegram_html
from lib.tools.logger import logger

ACTION = 'st'
CANCEL, SUMMARY, TEXT, PODCAST = 'x', 's', 't', 'p'
LANGUAGE_FLAG = 'studio_language'


def enabled() -> bool:
    from app.service.ai import openrouter
    return (openrouter.configured() and bool(config.studio_tts_model and config.ai_summary_model)
            and len(config.studio_voices) == 2)


def wants_file(name, mime) -> bool:
    return enabled() and source.file_type(name, mime) is not None


def button(text, ref, action) -> dict:
    return {'text': text, 'callback_data': json.dumps({'tp': ACTION, 'p': '%s:%s' % (ref, action)},
                                                      separators=(',', ':'))}


def lengths(text: str) -> tuple[int, ...]:
    # Character count also covers dense scripts and text without spaces.
    size = max(len(text.split()), (len(text) + 7) // 8)
    return tuple(dict.fromkeys(max(1, min(cap, (size + step - 1) // step))
                               for cap, step in zip(config.studio_length_caps, (350, 175))))


def minutes_of(level) -> int:
    from app.service.plan import features
    return int(features.profile(features.level_key(level)).get('studio_minutes') or 0)


def _origin(job) -> str:
    if job['kind'] == 'repo':
        return 'github.com/' + urlsplit(job['origin']).path.strip('/').split('/tree/')[0]
    if job['kind'] == 'link':
        return urlsplit(job['origin']).hostname or job['origin']
    return job['origin']


def _head(job, lang) -> str:
    from app.i18n.messages import get_message as tr
    words = len((job.get('text') or '').split())
    text = tr({'link': 'studioCardLink', 'repo': 'studioCardRepo'}.get(job['kind'], 'studioCardFile'), lang) + '\n'
    # the title is plain text already (source.py decoded it): escaped, never read as markup
    text += '<i>%s</i>\n' % telegram_html.escape(job['title'][:300])
    text += tr('studioWords', lang).format(origin=telegram_html.escape(_origin(job)[:100]), words=words)
    if job.get('truncated'):
        text += '\n' + tr('studioTruncated', lang).format(words=words)
    return text


def plans_text(lang) -> str:
    from app.i18n.messages import get_message as tr
    return tr('studioForPlans', lang).format(bronze=minutes_of(1), silver=minutes_of(2), relay=minutes_of(3))


def text_buttons(job, lang) -> list:
    from app.i18n.messages import get_message as tr
    return [button(tr('studioSummary', lang), job['ref'], SUMMARY), button(tr('studioText', lang), job['ref'], TEXT)]


def send_status(chat, text, reply_to=None) -> int | None:
    from lib.telegram.general.message_master import outer_sender
    sent = outer_sender(chat, [{'type': 'text', 'text': text, 'reply_to': reply_to}])
    return sent[0].get('id') if sent else None


def card(job, chat_id, lang) -> dict:
    """The draft's card: Summary, Full text, and the podcast's lengths that fit the minutes left (else one
    Podcast button that says why not)."""
    from app.i18n.messages import get_message as tr
    from app.service.plan import entitlements
    text = _head(job, lang) + '\n\n' + tr('studioOffer', lang) + '\n'
    limit = int(entitlements.of(chat_id).get('studio_minutes') or 0) * 60
    podcast = [button(tr('studioPodcast', lang), job['ref'], PODCAST)]
    if not limit:
        text += plans_text(lang)
    else:
        left = max(limit - studio.used_seconds(chat_id), 0)
        fit = [minutes for minutes in lengths(job['text']) if minutes * 60 <= left]
        text += tr('studioLeft', lang).format(left=left // 60, limit=limit // 60)
        if fit:
            podcast = [button(tr('studioLength', lang).format(minutes=minutes), job['ref'], 'd%d' % minutes)
                       for minutes in fit]
    return {'type': 'text', 'disable_web_page_preview': True,
            'reply_markup': [text_buttons(job, lang), podcast,
                             [button(tr('studioLanguage', lang), job['ref'], 'lang'),
                              button(tr('studioCancel', lang), job['ref'], CANCEL)]],
            'text': text}


def podcast_refusal(job, chat_id, lang) -> dict:
    """Why the Podcast button makes none: no plan paid for (the plans and their invoices), or too few
    minutes left (a bigger plan: the Stars page and change-plan; the top plan: when they come back)."""
    from app.i18n.messages import get_message as tr
    from app.service.plan import entitlements, features
    rights = entitlements.of(chat_id)
    limit = int(rights.get('studio_minutes') or 0) * 60
    if not limit:
        from app.service.record.free_limit import plans_offer
        offer_text, rows = plans_offer(lang)
        return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': rows,
                'text': plans_text(lang) + '\n\n' + offer_text.strip()}
    left = max(limit - studio.used_seconds(chat_id), 0)
    offered = lengths(job['text'])
    if left >= offered[0] * 60:
        return card(job, chat_id, lang)
    text = tr('studioQuota', lang).format(left=left // 60, limit=limit // 60, needed=offered[0])
    if rights.level >= features.top_level():
        return {'type': 'text', 'disable_web_page_preview': True, 'text': text + ' ' + tr('studioQuotaBack', lang)}
    from app.service.payment.storefront import relay_nudge_markup
    return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': relay_nudge_markup(lang),
            'text': text + ' ' + tr('summaryBiggerPlan', lang)}


def summary_message(job, lang, text) -> dict:
    from app.i18n.messages import get_message as tr
    return {'type': 'text', 'disable_web_page_preview': True,
            'text': '%s\n<i>%s</i>\n\n%s' % (tr('studioSummaryTitle', lang), telegram_html.escape(job['title'][:300]),
                                             telegram_html.escape(text))}


def summary_refusal(lang, questions) -> dict:
    """No summary now: no AI (the plans and their invoices), the plan's budget, or today's (the 30 days')
    count, which summaries share with questions."""
    from app.i18n.messages import get_message as tr
    if not questions.limit:
        from app.service.record.free_limit import plans_offer
        offer_text, rows = plans_offer(lang)
        return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': rows,
                'text': (tr('aiGrantNoAi', lang) + ' ' if questions.grant else '') + tr('studioSummaryForPlans', lang)
                + '\n\n' + offer_text.strip()}
    if questions.budget:
        from app.service.ai.offer import budget_message
        return budget_message(lang, questions.level)
    text = tr('studioSummaryLimit', lang).format(limit=questions.month_limit or questions.limit)
    if not questions.trial:
        return {'type': 'text', 'text': text}
    from app.service.payment.storefront import relay_nudge_markup
    return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': relay_nudge_markup(lang),
            'text': text + ' ' + tr('summaryBiggerPlan', lang)}


def send_summary(job, chat_id, lang) -> str:
    """The summary of the card's text replying to it: from the cache, else made now; what came of it
    ('cached', 'made', 'refused', 'failed')."""
    from app.i18n.messages import get_message as tr
    from app.service.ai import paid_models, quota
    from db import usage
    from lib.telegram.general.message_master import message_editor, outer_sender
    language_asked = language(chat_id, lang)
    reply = {'reply_to': job['reply_to']} if job.get('reply_to') else {}
    found = studio.cached(job['text_hash'], studio.SUMMARY, language_asked)
    if found is not None:
        outer_sender(chat_id, [dict(summary_message(job, lang, found), **reply)])
        return 'cached'
    questions = quota.questions(chat_id)
    if not questions.allowed:
        outer_sender(chat_id, [summary_refusal(lang, questions)])
        return 'refused'
    sent = outer_sender(chat_id, [dict({'type': 'text', 'text': tr('studioSummaryWriting', lang)}, **reply)])
    status = sent[0].get('id') if sent else None

    def show(message):
        if status:
            try:
                message_editor(chat_id, message, status)
                return
            except Exception as e:  # deleted meanwhile: a message of its own
                logger.warn('studio/summary status:', type(e).__name__, e)
        outer_sender(chat_id, [dict(message, **reply)])

    from app.service.studio import brief
    try:
        text, cost = brief.summarize(job['text'], job['kind'], language_asked,
                                     paid_models.summary_model(chat_id) or config.ai_summary_model)
    except Exception as e:
        logger.warn('studio/summary:', job['ref'], type(e).__name__, e)
        show({'type': 'text', 'text': tr('studioSummaryFailed', lang)})
        return 'failed'
    usage.record_ask(chat_id, 'studio:' + job['ref'], cost)
    studio.remember(job['text_hash'], studio.SUMMARY, language_asked, text, cost)
    show(summary_message(job, lang, text))
    return 'made'


def send_text(job, chat_id, lang) -> bool:
    """The text as read, a .txt file replying to the card's source."""
    import re
    from app.controller.builders.summaryModule import send_document
    from app.i18n.messages import get_message as tr
    name = ' '.join(re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', job['title']).split())[:60].strip(' .') or 'text'
    origin = job['origin'] if job['kind'] != 'file' else ''
    body = '\n'.join(part for part in (job['title'], origin) if part) + '\n\n' + job['text'] + '\n'
    caption = '📄 <b>%s</b>\n%s' % (telegram_html.escape(job['title'][:300]), tr('studioTextCaption', lang))
    return send_document(chat_id, name + '.txt', body.encode('utf-8'), caption, job.get('reply_to'))


def podcast_variant(language_asked, minutes) -> str:
    """What makes two podcasts of one text the same (studio_cache): language, length, model, voices."""
    return '%s|%d|%s|%s' % (language_asked, int(minutes), config.studio_tts_model, ','.join(config.studio_voices))


def send_cached_podcast(job, chat_id, lang, file_id) -> bool:
    """The same text's podcast made before, by its file_id; False when Telegram does not take it."""
    from agent.bot_telebot import bot
    from app.jobs.studio_watcher import PERFORMER, caption
    try:
        bot.send_audio(chat_id, file_id, caption=caption(job), parse_mode='HTML', title=job['title'][:64],
                       performer=PERFORMER, reply_to_message_id=job.get('reply_to'),
                       allow_sending_without_reply=True if job.get('reply_to') else None)
        return True
    except Exception as e:  # a file_id Telegram no longer knows: made anew
        logger.warn('studio/cached podcast:', job['ref'], type(e).__name__, e)
        return False


def unreadable_text(reason, lang, *, link=False) -> str:
    from app.i18n.messages import get_message as tr
    if link and reason in (source.EMPTY, source.TOO_BIG, source.UNSUPPORTED):
        return tr('studioLinkUnreadable_' + reason, lang)
    return tr('studioUnreadable_' + reason, lang).format(mb=source.MAX_FILE_BYTES // (1024 * 1024))


def _send_read_error(chat, lang, reason, reply_to, *, link=False):
    from lib.telegram.general.message_master import outer_sender
    outer_sender(chat, [{'type': 'text', 'text': unreadable_text(reason, lang, link=link), 'reply_to': reply_to}])


def _send_card(chat_id, lang, found: source.Source, reply_to=None) -> bool:
    from lib.telegram.general.message_master import outer_sender
    from app.service import analytics_events
    from app.service.plan import entitlements
    ref = studio.create_draft(chat_id, found.kind, found.origin, found.title, found.text, found.truncated,
                              reply_to, lang)
    message = card(studio.job(ref), chat_id, lang)
    if reply_to:
        message['reply_to'] = reply_to
    sent = outer_sender(chat_id, [message])
    analytics_events.track(chat_id, 'studio_card', {
        'kind': found.kind, 'words': found.words,
        'allowed': bool(entitlements.of(chat_id).get('studio_minutes'))})
    return bool(sent)


def receive_file(data):
    """A file of a type the studio reads, downloaded by the bot role (`studio_file`: its bytes, None when
    over the limit): the card, or why it cannot be read."""
    chat, lang = data['chat_id'], data['language_code']
    message = data['message']
    reply_to = getattr(message, 'message_id', None) or getattr(message, 'id', None)
    try:
        if data.get('studio_file') is None:
            raise source.Unreadable(source.TOO_BIG)
        found = source.from_file(data['studio_file'], data.get('studio_name') or 'file', data.get('studio_mime'))
    except source.Unreadable as e:
        logger.warn('studio file:', chat, e)
        _send_read_error(chat, lang, e.reason, reply_to)
        return
    _send_card(chat, lang, found, reply_to)


def open_page(data, url) -> bool | None:
    """True for a card, False for a read error shown to the user, None when Studio is off."""
    if not enabled():
        return None
    chat, lang = data['chat_id'], data['language_code']
    message = data.get('message')
    reply_to = getattr(message, 'message_id', None) or getattr(message, 'id', None)
    try:
        found = source.from_link(url)
    except source.Unreadable as e:
        logger.warn('studio link:', chat, e.reason)
        _send_read_error(chat, lang, e.reason, reply_to, link=True)
        return False
    return _send_card(chat, lang, found, reply_to)


def language_preference(chat_id, choice=None):
    from config import db_path
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        if choice is not None:
            db.set_user_flag(chat_id, LANGUAGE_FLAG, choice)
            return choice
        return db.get_user_flag(chat_id, LANGUAGE_FLAG)
    finally:
        db.close()


def language(chat_id, lang) -> str:
    from app.service.ai import summary
    return summary.summary_language(language_preference(chat_id), lang)


def language_screen(lang, preference, ref='', resume='') -> dict:
    from app.i18n.messages import get_message as tr
    rows = []
    for choice, key in (('original', 'studioLanguageOriginal'), ('mine', 'summaryLanguageMine')):
        mark = '✅ ' if choice == preference else '🌍 '
        action = 'lang.' + choice + ('.' + resume if resume else '')
        rows.append([button(mark + tr(key, lang), ref, action)])
    return {'type': 'text', 'text': tr('studioLanguageHelp', lang), 'reply_markup': rows}


def callback(data):
    """Summary, Full text, Podcast (why not), a length (`m<minutes>`) or Cancel under a card."""
    from app.controller.general.notify import notify
    from app.i18n.messages import get_message as tr
    from app.service import analytics_events
    from app.service.ai import offer, quota
    from app.service.plan import entitlements
    from lib.telegram.general.message_master import message_editor, outer_sender
    chat, lang = data['chat_id'], data['language_code']
    try:
        ref, action = str(json.loads(data['callback'].data)['p']).split(':', 1)
    except (KeyError, TypeError, ValueError):
        return
    job = studio.readable(ref, chat) if ref else None
    if not enabled() or (job is None and (ref or not action.startswith('lang'))):
        notify(data['callback'], data['message'], tr('screenOutdated', lang))
        return
    message_id = data['message'].message_id
    preference = language_preference(chat)
    if action == 'lang':
        notify(data['callback'], data['message'], '')
        outer_sender(chat, [language_screen(lang, preference, ref)])
        return
    if action.startswith('lang.'):
        parts = action.split('.')
        if len(parts) not in (2, 3) or parts[1] not in ('original', 'mine') or (len(parts) == 3 and not job):
            notify(data['callback'], data['message'], tr('screenOutdated', lang))
            return
        preference = language_preference(chat, parts[1])
        if len(parts) == 2:
            notify(data['callback'], data['message'], '')
            message_editor(chat, language_screen(lang, preference, ref), message_id)
            return
        try:
            message_editor(chat, {'type': 'text', 'text': tr('studioLanguageSaved', lang)}, message_id)
        except Exception as e:
            logger.warn('studio/language prompt:', type(e).__name__)
        action = parts[2]
    if job is None:
        return

    def track(output, allowed=True, **extra):
        analytics_events.track(chat, 'studio_requested', dict({'kind': job['kind'], 'output': output,
                                                               'allowed': bool(allowed)}, **extra))
    if action == CANCEL:
        if studio.in_flight(chat):
            notify(data['callback'], data['message'], tr('studioBusy', lang), alert=True)
            return
        cancelled = studio.cancel(ref, chat)
        notify(data['callback'], data['message'], tr('studioCancelled' if cancelled else 'screenOutdated', lang))
        return
    if action == SUMMARY:
        notify(data['callback'], data['message'], '')
        if preference is None:
            outer_sender(chat, [language_screen(lang, preference, ref, action)])
            return
        result = send_summary(job, chat, lang)
        track('summary', result != 'refused', cached=result == 'cached')
        return
    if action == TEXT:
        notify(data['callback'], data['message'], '')
        send_text(job, chat, lang)
        track('text')
        return
    if action == PODCAST:
        notify(data['callback'], data['message'], '')
        outer_sender(chat, [podcast_refusal(job, chat, lang)])
        track('podcast', False)
        return
    offered = {'d%d' % minutes: minutes for minutes in lengths(job['text'])}
    # Keep numeric durations on cards sent before the length formula changed.
    if job.get('card_message') == message_id:
        offered['m5'] = 5
        if len(job['text'].split()) >= 1200:
            offered['m10'] = 10
    if action not in offered:
        notify(data['callback'], data['message'], tr('screenOutdated', lang))
        return
    minutes = offered[action]
    rights = entitlements.of(chat)
    limit = int(rights.get('studio_minutes') or 0) * 60
    if not limit:
        notify(data['callback'], data['message'], '')
        outer_sender(chat, [podcast_refusal(job, chat, lang)])
        track('podcast', False, minutes=minutes)
        return
    if studio.in_flight(chat):
        notify(data['callback'], data['message'], tr('studioBusy', lang), alert=True)
        return
    if preference is None and action.startswith('d'):
        notify(data['callback'], data['message'], '')
        outer_sender(chat, [language_screen(lang, preference, ref, action)])
        return
    language_asked = language(chat, lang)
    variant = podcast_variant(language_asked, minutes)
    file_id = studio.cached(job['text_hash'], studio.PODCAST, variant)
    if file_id and send_cached_podcast(job, chat, lang, file_id):
        notify(data['callback'], data['message'], '')
        track('podcast', minutes=minutes, cached=True)
        return
    if file_id:
        studio.forget(job['text_hash'], studio.PODCAST, variant)
    spend = quota.budget(chat)
    if spend is not None and not spend.fits(minutes * config.studio_tts_usd_minute):
        notify(data['callback'], data['message'], '')
        outer_sender(chat, [offer.budget_message(lang, rights.level)])
        return
    result, job_id = studio.start(ref, chat, minutes, limit, language_asked)
    track('podcast', result == studio.STARTED, minutes=minutes, cached=False)
    if result == studio.BUSY:
        notify(data['callback'], data['message'], tr('studioBusy', lang), alert=True)
        return
    notify(data['callback'], data['message'], tr('screenOutdated', lang) if result == studio.GONE else '')
    if result == studio.STARTED:
        progress_id = None
        try:
            progress_id = send_status(chat, tr('studioQueued', lang), job.get('reply_to'))
        finally:
            studio.set_status_message(job_id, progress_id)
    elif result == studio.QUOTA:
        outer_sender(chat, [podcast_refusal(job, chat, lang)])
