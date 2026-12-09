"""A podcast made from a link or a file: the card, its buttons, what the bot says.

A file of a type the studio reads (source.file_type), sent in a private chat, or a link that is no
podcast feed and opens a readable page (searchModule.open_link), becomes a draft (db/studio.py) and
a card replying to it: the title, where it is from, its length, and the lengths of podcast the chat
may make with the minutes it has left. A chat without a plan paid for (no plan, a trial, a grant)
gets the card with what each plan gives and every plan's invoice: the moment it wants one is the
moment to sell it. A tap on a length reserves the minutes (one transaction: two taps reserve once)
and queues it for the jobs role (app/jobs/studio_watcher.py), which edits the card as it goes and
sends the audio replying to the text it was made from.

Buttons carry {"tp": "st", "p": "<ref>:<action>"}: state independent, checked against the chat on
every tap (another chat's or a forged ref does nothing). Outside the route map, so it tells
Amplitude itself: `studio_card {kind, words, allowed}`, `studio_requested {kind, minutes}`; never the
text, the title or the link.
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
CANCEL = 'x'
# a text shorter than this many words gets the shortest length only: a long podcast would pad it
LONG_TEXT_WORDS = 1200


def enabled() -> bool:
    from app.service.ai import openrouter
    return (openrouter.configured() and bool(config.studio_tts_model and config.ai_summary_model)
            and len(config.studio_voices) == 2)


def wants_file(name, mime) -> bool:
    return enabled() and source.file_type(name, mime) is not None


def button(text, ref, action) -> dict:
    return {'text': text, 'callback_data': json.dumps({'tp': ACTION, 'p': '%s:%s' % (ref, action)},
                                                      separators=(',', ':'))}


def lengths(words) -> tuple:
    offered = tuple(config.studio_lengths)
    return offered if words >= LONG_TEXT_WORDS else offered[:1]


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


def card(job, chat_id, lang) -> dict:
    """The draft's card: lengths that fit what is left, the offer of plans, or what is left is too little."""
    from app.i18n.messages import get_message as tr
    from app.service.plan import entitlements
    text = _head(job, lang) + '\n\n'
    cancel = [button(tr('studioCancel', lang), job['ref'], CANCEL)]
    rights = entitlements.of(chat_id)
    limit = int(rights.get('studio_minutes') or 0) * 60
    if not limit:
        from app.service.record.free_limit import plans_offer
        offer_text, rows = plans_offer(lang)
        return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': rows + [cancel],
                'text': text + plans_text(lang) + '\n\n' + offer_text.strip()}
    left = max(limit - studio.used_seconds(chat_id), 0)
    fit = [minutes for minutes in lengths(len((job.get('text') or '').split())) if minutes * 60 <= left]
    status = tr('studioLeft', lang).format(left=left // 60, limit=limit // 60)
    if not fit:
        return quota_message(job, lang, rights, left, limit, head=text)
    rows = [[button(tr('studioLength', lang).format(minutes=minutes), job['ref'], 'm%d' % minutes)
             for minutes in fit], cancel]
    return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': rows,
            'text': text + tr('studioOffer', lang) + '\n' + status}


def quota_message(job, lang, rights, left, limit, head='') -> dict:
    """Not enough minutes left for the shortest podcast: a bigger plan (the Stars page and change-plan:
    an invoice would only top the running plan up), or, on the top plan, when they come back."""
    from app.i18n.messages import get_message as tr
    from app.service.plan import features
    text = head + tr('studioQuota', lang).format(left=left // 60, limit=limit // 60,
                                                needed=min(config.studio_lengths))
    rows = [[button(tr('studioCancel', lang), job['ref'], CANCEL)]]
    if rights.level >= features.top_level():
        return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': rows,
                'text': text + ' ' + tr('studioQuotaBack', lang)}
    from app.service.payment.storefront import relay_nudge_markup
    return {'type': 'text', 'disable_web_page_preview': True, 'reply_markup': relay_nudge_markup(lang) + rows,
            'text': text + ' ' + tr('summaryBiggerPlan', lang)}


def unreadable_text(reason, lang) -> str:
    from app.i18n.messages import get_message as tr
    return tr('studioUnreadable_' + reason, lang).format(mb=source.MAX_FILE_BYTES // (1024 * 1024))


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
    if sent and sent[0].get('id'):
        studio.set_card(ref, sent[0]['id'])
    analytics_events.track(chat_id, 'studio_card', {
        'kind': found.kind, 'words': found.words,
        'allowed': bool(entitlements.of(chat_id).get('studio_minutes'))})
    return bool(sent)


def receive_file(data):
    """A file of a type the studio reads, downloaded by the bot role (`studio_file`: its bytes, None when
    over the limit): the card, or why it cannot be read."""
    from lib.telegram.general.message_master import outer_sender
    chat, lang = data['chat_id'], data['language_code']
    message = data['message']
    reply_to = getattr(message, 'message_id', None) or getattr(message, 'id', None)
    try:
        if data.get('studio_file') is None:
            raise source.Unreadable(source.TOO_BIG)
        found = source.from_file(data['studio_file'], data.get('studio_name') or 'file', data.get('studio_mime'))
    except source.Unreadable as e:
        logger.warn('studio file:', chat, e)
        outer_sender(chat, [{'type': 'text', 'text': unreadable_text(e.reason, lang), 'reply_to': reply_to}])
        return
    _send_card(chat, lang, found, reply_to)


def open_page(data, url) -> bool:
    """A link that is no podcast feed: the card of the page it opens; False when it cannot be read (the
    link goes on as before)."""
    if not enabled():
        return False
    try:
        found = source.from_link(url)
    except source.Unreadable as e:
        logger.warn('studio link:', data['chat_id'], e.reason)
        return False
    message = data.get('message')
    reply_to = getattr(message, 'message_id', None) or getattr(message, 'id', None)
    return _send_card(data['chat_id'], data['language_code'], found, reply_to)


def language(chat_id, lang) -> str:
    """The language the podcast is made in: the summaries' setting (the text's own, or the Telegram
    client's)."""
    from app.service.ai import summary
    from config import db_path
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        preference = db.get_user_flag(chat_id, summary.LANGUAGE_FLAG)
    finally:
        db.close()
    return summary.summary_language(preference, lang)


def callback(data):
    """A length (`m<minutes>`) or Cancel under a card."""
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
    job = studio.job(ref, chat)
    if job is None or job['status'] != studio.DRAFT:
        notify(data['callback'], data['message'], tr('screenOutdated', lang))
        return
    message_id = data['message'].message_id
    if action == CANCEL:
        studio.cancel(ref, chat)
        notify(data['callback'], data['message'], '')
        message_editor(chat, {'type': 'text', 'text': tr('studioCancelled', lang)}, message_id)
        return
    if not enabled() or not action.startswith('m') or not action[1:].isdigit():
        notify(data['callback'], data['message'], tr('screenOutdated', lang))
        return
    minutes = int(action[1:])
    if minutes not in config.studio_lengths:
        notify(data['callback'], data['message'], tr('screenOutdated', lang))
        return
    rights = entitlements.of(chat)
    limit = int(rights.get('studio_minutes') or 0) * 60
    spend = quota.budget(chat)
    if limit and spend is not None and not spend.fits(minutes * config.studio_tts_usd_minute):
        notify(data['callback'], data['message'], '')
        outer_sender(chat, [offer.budget_message(lang, rights.level)])
        return
    result = studio.start(ref, chat, minutes, limit, language(chat, lang)) if limit else studio.QUOTA
    analytics_events.track(chat, 'studio_requested', {'kind': job['kind'], 'minutes': minutes,
                                                      'allowed': result == studio.STARTED})
    if result == studio.BUSY:
        notify(data['callback'], data['message'], tr('studioBusy', lang), alert=True)
        return
    notify(data['callback'], data['message'], '')
    if result == studio.STARTED:
        message_editor(chat, {'type': 'text', 'disable_web_page_preview': True,
                              'text': _head(job, lang) + '\n\n' + tr('studioQueued', lang)}, message_id)
        return
    # the plan or the minutes changed since the card was drawn: drawn again as they are now
    message_editor(chat, card(job, chat, lang), message_id)
