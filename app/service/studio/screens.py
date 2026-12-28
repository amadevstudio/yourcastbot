"""A link or a file made into a summary, its full text or a podcast: the card, its buttons, what the bot says.

A file of a type the studio reads (source.file_type), sent in a private chat, or a link that is no
podcast feed and opens a readable page or a GitHub repository (searchModule.open_link), becomes a draft
(db/studio.py) and a card replying to it: the title, where it is from, its length, and three things to
get (the owner's call, 2026-12-09):

- "Summary": one model call in the incoming worker (brief.py), for a chat with AI (a trial too), one of
  its questions of the day (usage kind 'ask', ref 'studio:<ref>'); cached per text and language, and a
  cached one is free for anyone, as an episode's summary is. No AI: what each plan gives and their invoices.
- "Full text": the text as read, a .txt file, for everyone: it costs nothing.
- "Podcast": a plan paid for only (`studio_minutes`): the lengths that fit the minutes left (`lengths`, by
  the text's size); a tap reserves them (one transaction: two taps reserve once) and queues a row of its
  own for the jobs role (app/jobs/studio_watcher.py), which edits the card as it goes, sends the audio
  replying to the text and puts the card back, so another length can be made.
  The same text's podcast made before (same language, length, model and voices) is sent again by its
  file_id at once and charges no minutes. Without a paid plan, or with too few minutes, the button says
  why in a message of its own, with the plans or a bigger one.

Summaries and podcasts come in the chat's language for links and files (users.flags `studio_language`:
the source's or the Telegram client's). Until it is chosen the card says which and has a Language button
(the choice is drawn on the card); the first summary or podcast keeps the source's. Then it is in
/settings, AI. Every screen of the card is the card edited, never a message of its own; what comes as a
message is a result (a summary, a file, the audio) or an offer with invoices.

A link or a file is answered at once with a status line ("Reading the file…", `reading_status`), sent
before the download or the fetch; the card, or why it cannot be read, is that line edited. A card that
leads nowhere (cancelled, unreadable, its text gone) has Studio and the menu under it, drawn on it.

A podcast made before can be heard as an example (config.studio_example_audio, a file_id: no cost) from the
menu's Studio page and from the plans a podcast tap without a plan gets: an audio of its own, a result.

The text is kept a day for the card's buttons. Buttons carry {"tp": "st", "p": "<ref>:<action>"}: state
independent, checked against the chat on every tap (another chat's or a forged ref does nothing). Outside
the route map, so it tells Amplitude itself: `studio_card {kind, words, allowed}`, `studio_requested {kind,
output, minutes, allowed, cached}`, `studio_example {where, sent}`; never the text, the title or the link.
Lock: python app/service/studio/test_studio_pipeline.py, python tools/botsim/test_studio.py
"""
import json
from urllib.parse import urlsplit

import config
from app.service.studio import source
from app.service.plan import rates
from db import studio
from lib.markup import telegram_html
from lib.tools.logger import logger

ACTION = 'st'
CANCEL, SUMMARY, TEXT, PODCAST, SHOW, LANGUAGE = 'x', 's', 't', 'p', 'show', 'lang'
# a card that leads nowhere has these, with no ref: the menu's Studio page and the menu, drawn on it
TO_STUDIO, TO_MENU = 'studio', 'menu'
# the example podcast (config.studio_example_audio), with no ref: ':ex' from the Studio page, ':ex.o' from the
# plans a podcast tap without a plan gets
EXAMPLE, EXAMPLE_FROM_OFFER = 'ex', 'ex.o'
# after a summary's or a length's action: made anew, though one made by older code is cached (engines.py)
REDO = '.n'
LANGUAGE_FLAG = 'studio_language'
# the podcast's lengths: one minute per so many words of the text, at most so many minutes
LENGTH_WORDS = (350, 175)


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
    """The podcast's lengths offered for `text`, minutes: a short and a detailed one (once when they are
    the same). Words, or characters / 8 for scripts written without spaces."""
    size = max(len(text.split()), (len(text) + 7) // 8)
    return tuple(dict.fromkeys(max(1, min(cap, -(-size // words)))
                               for cap, words in zip(config.studio_length_caps, LENGTH_WORDS)))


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


def status_card(job, lang, status) -> dict:
    """The card while its podcast is on its way: the head, the status, Summary and Full text."""
    return {'type': 'text', 'disable_web_page_preview': True, 'text': _head(job, lang) + '\n\n' + status,
            'reply_markup': [text_buttons(job, lang)]}


def card(job, chat_id, lang, note='') -> dict:
    """The card: Summary, Full text, podcast lengths that are cached or fit the minutes left (else one
    Podcast button that says why not), the language while it is not chosen, Cancel. `note`: what came
    of the last podcast, over the offer."""
    from app.i18n.messages import get_message as tr
    from app.service.plan import entitlements
    text = _head(job, lang) + '\n\n' + (note + '\n\n' if note else '') + tr('studioOffer', lang) + '\n'
    limit = int(entitlements.of(chat_id).get('studio_minutes') or 0) * 60
    podcast = [button(tr('studioPodcast', lang), job['ref'], PODCAST)]
    if not limit:
        text += plans_text(lang)
    else:
        left = max(limit - studio.used_seconds(chat_id), 0)
        offered = lengths(job['text'])
        fit = [minutes for minutes in offered if minutes * 60 <= left]
        if len(fit) < len(offered):
            # Replaying cached audio is free; the callback checks the same variant before charging.
            language_asked = language(chat_id, lang)
            fit = [minutes for minutes in offered if minutes in fit or studio.cached(
                job['text_hash'], studio.PODCAST, podcast_variant(language_asked, minutes))]
        text += tr('studioLeft', lang).format(left=left // 60, limit=limit // 60)
        if fit:
            podcast = [button(tr('studioLength', lang).format(minutes=minutes), job['ref'], 'd%d' % minutes)
                       for minutes in fit]
    last = [button(tr('studioCancel', lang), job['ref'], CANCEL)]
    if language_preference(chat_id) is None:
        text += '\n\n%s: %s' % (tr('studioLanguage', lang), tr('studioLanguageOriginal', lang))
        last.insert(0, button(tr('studioLanguage', lang), job['ref'], LANGUAGE))
    return {'type': 'text', 'disable_web_page_preview': True, 'text': text,
            'reply_markup': [text_buttons(job, lang), podcast, last]}


def language_screen(job, chat_id, lang) -> dict:
    """The card's language choice; a choice or Back draws the card again."""
    from app.i18n.messages import get_message as tr
    current = language_preference(chat_id) or 'original'
    rows = [[button(('✅ ' if choice == current else '') + tr(key, lang), job['ref'], LANGUAGE + '.' + choice)]
            for choice, key in (('original', 'studioLanguageOriginal'), ('mine', 'summaryLanguageMine'))]
    rows.append([button(tr('goBack', lang), job['ref'], SHOW)])
    return {'type': 'text', 'disable_web_page_preview': True,
            'text': _head(job, lang) + '\n\n' + tr('studioLanguageHelp', lang), 'reply_markup': rows}


def _plans_offer(lang, rights):
    from app.i18n.messages import get_message as tr
    from app.service.payment.storefront import plan_name
    from app.service.record.free_limit import plans_offer
    level = rights.purchase_level
    text, rows = plans_offer(lang, source=ACTION, purchase_level=level)
    if level:
        text = tr('studioPlanRenewal', lang).format(plan=plan_name(level, lang)) + '\n\n' + text
    return text, rows


def podcast_refusal(job, chat_id, lang) -> dict | None:
    """Why the Podcast button makes none: no plan paid for (the plans and their invoices), or too few
    minutes left (a bigger plan: the Stars page and change-plan; the top plan: when they come back)."""
    from app.i18n.messages import get_message as tr
    from app.service.plan import entitlements, features
    rights = entitlements.of(chat_id)
    limit = int(rights.get('studio_minutes') or 0) * 60
    if not limit:
        offer_text, rows = _plans_offer(lang, rights)
        return {'type': 'text', 'disable_web_page_preview': True,
                'reply_markup': example_rows(lang, EXAMPLE_FROM_OFFER) + rows,
                'text': plans_text(lang) + '\n\n' + offer_text.strip()}
    left = max(limit - studio.used_seconds(chat_id), 0)
    offered = lengths(job['text'])
    if left >= offered[0] * 60:
        return None  # they came back since the card was drawn
    text = tr('studioQuota', lang).format(left=left // 60, limit=limit // 60, needed=offered[0])
    if rights.level >= features.top_level():
        return {'type': 'text', 'disable_web_page_preview': True, 'text': text + ' ' + tr('studioQuotaBack', lang)}
    from app.service.payment.storefront import relay_nudge_markup
    return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': relay_nudge_markup(lang),
            'text': text + ' ' + tr('summaryBiggerPlan', lang)}


def cached_old(job, kind, variant) -> bool:
    """Is what is cached of the card's text made by code we have made better since?"""
    from app.service.ai import engines
    part = engines.STUDIO_SUMMARY if kind == studio.SUMMARY else engines.STUDIO_PODCAST
    return engines.old(part, studio.made_at(job['text_hash'], kind, variant))


def summary_message(job, lang, text, note='', old=False) -> dict:
    """The summary, `note` under it; `old`: with the button that makes it anew."""
    from app.i18n.messages import get_message as tr
    message = {'type': 'text', 'disable_web_page_preview': True,
               'text': '%s\n<i>%s</i>\n\n%s' % (tr('studioSummaryTitle', lang), telegram_html.escape(job['title'][:300]),
                                                telegram_html.escape(text))}
    if old:
        note = note or tr('redoStudioNote', lang)
        message['reply_markup'] = [[button(tr('redoButton', lang), job['ref'], SUMMARY + REDO)]]
    if note:
        message['text'] += '\n\n<i>%s</i>' % telegram_html.escape(note)
    return message


def summary_refusal(chat_id, lang, questions) -> dict:
    """No summary now: no AI (the plans and their invoices), the plan's budget, or today's (the 30 days')
    count, which summaries share with questions."""
    from app.i18n.messages import get_message as tr
    if not questions.limit:
        from app.service.plan import entitlements
        offer_text, rows = _plans_offer(lang, entitlements.of(chat_id))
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


def send_summary(job, chat_id, lang, redo_in=None) -> str:
    """The summary of the card's text replying to it: from the cache, else made now; what came of it
    ('cached', 'made', 'refused', 'failed'). `redo_in`: the message with an old one, made anew in its place;
    it takes a question of the plan as a new one does."""
    from app.i18n.messages import get_message as tr
    from app.service.ai import paid_models, quota
    from db import usage
    from lib.telegram.general.message_master import message_editor, outer_sender
    language_asked = language(chat_id, lang)
    reply = {'reply_to': job['reply_to']} if job.get('reply_to') else {}
    found = studio.cached(job['text_hash'], studio.SUMMARY, language_asked)
    old = found is not None and cached_old(job, studio.SUMMARY, language_asked)
    redo = bool(redo_in) and old
    if found is not None and not redo:
        outer_sender(chat_id, [dict(summary_message(job, lang, found, old=old), **reply)])
        return 'cached'
    questions = quota.questions(chat_id)
    if not questions.allowed:
        outer_sender(chat_id, [summary_refusal(chat_id, lang, questions)])
        return 'refused'
    if redo:
        status = redo_in
    else:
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

    if redo:
        show(summary_message(job, lang, found, tr('studioSummaryWriting', lang)))
    from app.service.studio import brief
    try:
        text, cost = brief.summarize(job['text'], job['kind'], language_asked,
                                     paid_models.summary_model(chat_id) or config.ai_summary_model)
    except Exception as e:
        logger.warn('studio/summary:', job['ref'], type(e).__name__, e)
        show(summary_message(job, lang, found, tr('redoFailed', lang), old=True) if redo
             else {'type': 'text', 'text': tr('studioSummaryFailed', lang)})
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


def send_cached_podcast(job, chat_id, file_id, lang=None, redo_minutes=None):
    """Replay only. The caller decides whether a failed send proves the shared file_id is stale.
    `redo_minutes`: an old one, with the button that makes it anew."""
    from agent.bot_telebot import bot
    from app.i18n.messages import get_message as tr
    from lib.telegram.general.message_master import build_markup
    from app.jobs.studio_watcher import PERFORMER, caption
    text, extra = caption(job), {}
    if redo_minutes:
        text += '\n\n<i>%s</i>' % tr('redoPodcastNote', lang)
        extra['reply_markup'] = build_markup({'reply_markup': [[button(
            tr('redoButton', lang), job['ref'], 'd%d%s' % (redo_minutes, REDO))]]})
    bot.send_audio(chat_id, file_id, caption=text, parse_mode='HTML', title=job['title'][:64], **extra,
                   performer=PERFORMER, reply_to_message_id=job.get('reply_to'),
                   allow_sending_without_reply=True if job.get('reply_to') else None)


def example_file(lang) -> str:
    """The example podcast's file_id for the interface language: its own, else English, else any; '' unset."""
    files = config.studio_example_audio
    if not files:
        return ''
    return files.get(lang) or files.get(str(lang).split('-')[0]) or files.get('en') or next(iter(files.values()))


def example_rows(lang, action=EXAMPLE) -> list:
    """A row with the example podcast's button while the studio is on and an example is set, else none."""
    from app.i18n.messages import get_message as tr
    if not enabled() or not example_file(lang):
        return []
    return [[button(tr('studioExampleButton', lang), '', action)]]


def send_example(chat_id, lang) -> bool:
    """The example as an audio of its own (a result, not a screen): Telegram's copy, no cost. False: not sent."""
    from agent.bot_telebot import bot
    from app.i18n.messages import get_message as tr
    file_id = example_file(lang)
    if not file_id:
        return False
    try:
        bot.send_audio(chat_id, file_id, caption=tr('studioExampleCaption', lang), parse_mode='HTML')
    except Exception as error:  # a file_id Telegram no longer takes, a blocked chat: said by a toast
        logger.warn('studio/example:', type(error).__name__, error)
        return False
    return True


def unreadable_text(reason, lang, *, link=False) -> str:
    from app.i18n.messages import get_message as tr
    if link and reason in (source.EMPTY, source.TOO_BIG, source.UNSUPPORTED):
        return tr('studioLinkUnreadable_' + reason, lang)
    return tr('studioUnreadable_' + reason, lang).format(mb=source.MAX_FILE_BYTES // (1024 * 1024))


def nav_rows(lang) -> list:
    """Under a card that leads nowhere: the menu's Studio page and the menu."""
    from app.i18n.messages import get_message as tr
    return [[button(tr('studioPageButton', lang), '', TO_STUDIO), button(tr('goBackMenu', lang), '', TO_MENU)]]


def reading_status(chat_id, lang, url=None, reply_to=None) -> int | None:
    """The line sent at once for a file (`url` None) or a link while it is read; its message id."""
    from app.i18n.messages import get_message as tr
    from app.service.studio import github
    from lib.telegram.general.message_master import outer_sender
    key = ('studioReadingFile' if url is None
           else 'studioReadingRepo' if github.parse(url) is not None else 'studioOpeningLink')
    message = {'type': 'text', 'text': tr(key, lang)}
    if reply_to:
        message['reply_to'] = reply_to
    sent = outer_sender(chat_id, [message])
    return sent[0].get('id') if sent else None


def drop_status(chat_id, status):
    """The status line of a link that turned out to be a podcast's feed: its page comes instead."""
    from lib.telegram.general.message_master import message_deleter
    if status:
        try:
            message_deleter(chat_id, status)
        except Exception as e:
            logger.warn('studio/status delete:', type(e).__name__, e)


def _show(chat_id, message, status, reply_to) -> bool:
    """The status line edited into `message`, else (no line, or it is gone) a message replying to the source."""
    from lib.telegram.general.message_master import message_editor, outer_sender
    if status:
        try:
            message_editor(chat_id, message, status)
            return True
        except Exception as e:
            logger.warn('studio/status edit:', type(e).__name__, e)
    if reply_to:
        message = dict(message, reply_to=reply_to)
    return bool(outer_sender(chat_id, [message]))


def _send_read_error(chat, lang, reason, reply_to, *, link=False, status=None):
    _show(chat, {'type': 'text', 'text': unreadable_text(reason, lang, link=link), 'reply_markup': nav_rows(lang)},
          status, reply_to)


def _send_card(chat_id, lang, found: source.Source, reply_to=None, status=None) -> bool:
    from app.service import analytics_events
    from app.service.plan import entitlements
    ref = studio.create_draft(chat_id, found.kind, found.origin, found.title, found.text, found.truncated,
                              reply_to, lang)
    sent = _show(chat_id, card(studio.job(ref), chat_id, lang), status, reply_to)
    analytics_events.track(chat_id, 'studio_card', {
        'kind': found.kind, 'words': found.words,
        'allowed': bool(entitlements.of(chat_id).get('studio_minutes'))})
    return sent


def receive_file(data):
    """A file of a type the studio reads, downloaded by the bot role (`studio_file`: its bytes, None when
    over the limit): the card, or why it cannot be read."""
    chat, lang = data['chat_id'], data['language_code']
    message = data['message']
    reply_to = getattr(message, 'message_id', None) or getattr(message, 'id', None)
    status = data.get('studio_status')  # sent by the bot role before the download
    try:
        if data.get('studio_broken'):
            raise source.Unreadable(source.BROKEN)
        if data.get('studio_file') is None:
            raise source.Unreadable(source.TOO_BIG)
        found = source.from_file(data['studio_file'], data.get('studio_name') or 'file', data.get('studio_mime'))
    except source.Unreadable as e:
        logger.warn('studio file:', chat, e)
        _send_read_error(chat, lang, e.reason, reply_to, status=status)
        return
    _send_card(chat, lang, found, reply_to, status)


def open_page(data, url, status=None) -> bool | None:
    """True for a card, False for a read error shown to the user, None when Studio is off. `status`: the
    line sent while the link was being read (searchModule.open_link), edited into either."""
    if not enabled():
        return None
    chat, lang = data['chat_id'], data['language_code']
    message = data.get('message')
    reply_to = getattr(message, 'message_id', None) or getattr(message, 'id', None)
    if status is None:
        status = reading_status(chat, lang, url, reply_to)
    try:
        found = source.from_link(url)
    except source.Unreadable as e:
        logger.warn('studio link:', chat, e.reason)
        _send_read_error(chat, lang, e.reason, reply_to, link=True, status=status)
        return False
    return _send_card(chat, lang, found, reply_to, status)


def language_preference(chat_id):
    """users.flags `studio_language`: 'original', 'mine', or None until chosen."""
    from config import db_path
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        return db.get_user_flag(chat_id, LANGUAGE_FLAG)
    finally:
        db.close()


def remember_language(chat_id, choice):
    from config import db_path
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        db.set_user_flag(chat_id, LANGUAGE_FLAG, choice)
    finally:
        db.close()


def language(chat_id, lang) -> str:
    """The language a summary or a podcast is made in (the source's until chosen)."""
    from app.service.ai import summary
    return summary.summary_language(language_preference(chat_id), lang)


def keep_language(chat_id):
    """The first summary or podcast given keeps the language the card said (the source's): the card asks
    no more, /settings has it."""
    from app.service.ai import summary
    if language_preference(chat_id) is None:
        remember_language(chat_id, summary.ORIGINAL)


def callback(data):
    """A button of a card: Summary, Full text, Podcast (why not), a length (`d<minutes>`), Language and its
    choices, back to the card, Cancel. Each screen is the card edited."""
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
    message_id = data['message'].message_id

    def toast(text='', alert=False):
        notify(data['callback'], data['message'], text, alert=alert)

    def draw(message):
        if message_id is None:  # the tap was on an audio: no card to edit
            return
        try:
            message_editor(chat, message, message_id)
        except Exception as e:  # not modified, too old: the tap is answered anyway
            logger.warn('studio/card:', type(e).__name__, e)

    if not enabled():
        toast(tr('screenOutdated', lang))
        return
    if not ref and action == LANGUAGE:  # the line of /settings before the AI page
        from app.controller.builders.settingsModule import construct_ai_message
        toast()
        draw(construct_ai_message(lang, chat)[0])
        return
    if not ref and action in (EXAMPLE, EXAMPLE_FROM_OFFER):
        sent = send_example(chat, lang)
        if sent:
            toast()
        else:
            toast(tr('studioExampleGone', lang), alert=True)
        analytics_events.track(chat, 'studio_example', {
            'where': 'offer' if action == EXAMPLE_FROM_OFFER else 'page', 'sent': sent})
        return
    if not ref and action in (TO_STUDIO, TO_MENU):
        from app.controller.builders.studioModule import show_in_place
        toast()
        show_in_place(chat, lang, message_id, action)
        return
    job = studio.readable(ref, chat)
    if job is None:
        if studio.job(ref, chat) is None:  # another chat's or a forged ref: nothing
            toast(tr('screenOutdated', lang))
            return
        toast()  # the chat's own card, cancelled or its text gone: it says so and leads on
        draw({'type': 'text', 'text': tr('studioExpired', lang), 'reply_markup': nav_rows(lang)})
        return

    def track(output, allowed=True, **extra):
        analytics_events.track(chat, 'studio_requested', dict({'kind': job['kind'], 'output': output,
                                                               'allowed': bool(allowed)}, **extra))
    if action == SHOW:
        toast()
        draw(card(job, chat, lang))
        return
    if action == LANGUAGE:
        toast()
        draw(language_screen(job, chat, lang))
        return
    if action.startswith(LANGUAGE + '.'):
        choice = action.split('.')[1]
        if choice not in ('original', 'mine'):
            toast(tr('screenOutdated', lang))
            return
        remember_language(chat, choice)
        toast(tr('summaryLanguageMine' if choice == 'mine' else 'studioLanguageOriginal', lang))
        draw(card(job, chat, lang))
        return
    if action == CANCEL:
        if studio.in_flight(chat):
            toast(tr('studioBusy', lang), alert=True)
            return
        if not studio.cancel(ref, chat):
            toast(tr('screenOutdated', lang))
            return
        toast()
        draw({'type': 'text', 'text': tr('studioCancelled', lang), 'reply_markup': nav_rows(lang)})
        return
    redo = action.endswith(REDO)
    if redo:
        action = action[:-len(REDO)]
        if action != SUMMARY:
            message_id = None  # the button is under the old audio, which stays as it is
    if action == SUMMARY:
        toast()
        result = send_summary(job, chat, lang, message_id if redo else None)
        if result != 'refused':
            keep_language(chat)
        track('summary', result != 'refused', cached=result == 'cached', redo=redo)
        return
    if action == TEXT:
        toast()
        send_text(job, chat, lang)
        track('text')
        return
    if action == PODCAST:
        toast()
        refusal = podcast_refusal(job, chat, lang)
        if refusal is None:
            draw(card(job, chat, lang))
        else:
            outer_sender(chat, [refusal])
            track('podcast', False)
        return
    offered = {'d%d' % minutes: minutes for minutes in lengths(job['text'])}
    if action not in offered:
        toast(tr('screenOutdated', lang))
        draw(card(job, chat, lang))
        return
    minutes = offered[action]
    rights = entitlements.of(chat)
    limit = int(rights.get('studio_minutes') or 0) * 60
    if not limit:
        toast()
        outer_sender(chat, [podcast_refusal(job, chat, lang)])
        draw(card(job, chat, lang))
        track('podcast', False, minutes=minutes)
        return
    if studio.in_flight(chat):
        toast(tr('studioBusy', lang), alert=True)
        return
    language_asked = language(chat, lang)
    variant = podcast_variant(language_asked, minutes)
    cache_key = (job['text_hash'], studio.PODCAST, variant)
    file_id = studio.cached(*cache_key)
    old = bool(file_id) and cached_old(job, studio.PODCAST, variant)
    if file_id and not (redo and old):
        from lib.telegram.general.errors import invalid_cached_file_id
        try:
            send_cached_podcast(job, chat, file_id, lang, minutes if old else None)
        except Exception as error:
            logger.warn('studio/cached podcast:', job['ref'], type(error).__name__)
            # A timeout can mean the MP3 arrived. Only regenerate for a confirmed bad file_id,
            # and never evict a replacement another worker cached while this send was in flight.
            if not invalid_cached_file_id(error) or not studio.forget(*cache_key, value=file_id):
                toast(tr('studioReplayUnconfirmed', lang), alert=True)
                track('podcast', False, minutes=minutes, cached=True)
                return
        else:
            toast()
            keep_language(chat)
            track('podcast', minutes=minutes, cached=True)
            return
    spend = quota.budget(chat)
    if spend is not None and not spend.fits(minutes * rates.get('studio_tts_usd_minute')):
        toast()
        outer_sender(chat, [offer.budget_message(lang, rights.level)])
        return
    if redo:  # a card of its own says how it goes
        shown = outer_sender(chat, [dict(status_card(job, lang, tr('studioQueued', lang)),
                                         **({'reply_to': job['reply_to']} if job.get('reply_to') else {}))])
        if not shown or not shown[0].get('id'):
            return
        message_id = shown[0]['id']
    result, new_ref = studio.start(ref, chat, minutes, limit, language_asked, message_id)
    track('podcast', result == studio.STARTED, minutes=minutes, cached=False, redo=redo)
    if result == studio.BUSY:
        toast(tr('studioBusy', lang), alert=True)
    elif result == studio.GONE:
        toast(tr('screenOutdated', lang))
    elif result == studio.QUOTA:  # the plan or the minutes changed since the card was drawn
        toast()
        refusal = podcast_refusal(job, chat, lang)
        if refusal is not None:
            outer_sender(chat, [refusal])
        draw(card(job, chat, lang))
    else:
        toast()
        keep_language(chat)
        draw(status_card(studio.job(new_ref), lang, tr('studioQueued', lang)))
