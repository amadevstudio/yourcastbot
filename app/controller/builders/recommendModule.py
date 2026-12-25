# -*- coding: utf-8 -*-
"""The bot's two screens of recommendations: "For you" from the menu, "Similar podcasts" from a podcast's page.

What is advised and in which order is app/service/recommend's; here it is only drawn. Both screens are one message
that changes in place. "For you" advises episodes: a number under it is the ordinary Listen button (the rec pool, the
free limit), and "Subscribe" stands under the episode that comes. "Similar" lists shows, each opens its page.
Lock: python tools/botsim/test_recommendations.py
"""
import json

from app.controller.general.notify import notify, render_outdated_screen
from app.i18n.messages import get_message
from app.repository.storage import storage
from app.routes.message_tools import go_back_inline_markup
from app.routes.ptypes import ControllerParams
from app.routes.screen_state import state_lost
from app.service import analytics_events, recommend
from app.service.recommend import feed
from db import recommendations as people
from lib.markup import telegram_html
from lib.telegram.general.message_master import render_messages
from lib.tools.logger import logger

FOR_YOU, MORE, HIDE = 'forYou', 'fyMore', 'fyHide'  # the route and its actions
SIMILAR = 'similar'
PER_PAGE = 5
NAME_LIMIT, TITLE_LIMIT = 60, 90
REASONS = {'because': 'reasonBecause', 'genre': 'reasonGenre', 'similar': 'reasonSimilar', 'popular': 'reasonPopular'}
# The podcasts whose "similar" lists stand one behind another in the stack: A, similar to A, B, similar to B... The
# stack keeps the names of screens only, so each list keeps the page it came from. A few: each holds a description.
TRAIL, TRAIL_LENGTH = 'similarTrail', 5


# --- the buttons that lead here --------------------------------------------------------------------------------------

def menu_row(chat_id, language_code) -> list | None:
    """The menu's row, with how many wait to be seen. Never fails the menu."""
    if not recommend.opened(chat_id):
        return None
    try:
        waiting = feed.unseen(people.chat(chat_id))
    except Exception as e:
        logger.warn('recommendations, the menu:', type(e).__name__, e)
        waiting = 0
    text = get_message('forYouButton', language_code) + (' · %d 🆕' % waiting if waiting else '')
    return [{'text': text, 'callback_data': {'tp': FOR_YOU}}]


def similar_row(chat_id, podcast, language_code) -> list | None:
    """The podcast page's row; a show nobody follows has no number of ours and nothing to compare."""
    if not podcast.get('id') or not recommend.opened(chat_id):
        return None
    return [{'text': get_message('similarButton', language_code), 'callback_data': {'tp': SIMILAR}}]


# --- For you ---------------------------------------------------------------------------------------------------------

def open_for_you(data: ControllerParams):
    """Route `forYou`. `p`: the page; `h`: the numbers remove instead of playing."""
    asked = data['united_data']
    return _draw(data, int(asked.get('p') or 1), hiding=bool(asked.get('h')))


def pick_more(data: ControllerParams):
    """More shows, and the page where they begin."""
    chat_id, language_code = data['chat_id'], data['language_code']
    before = len(feed.look(people.chat(chat_id), language_code).new)
    added = feed.pick_more(people.chat(chat_id), language_code)
    if not added:
        notify(data['callback'], data['message'], get_message('pickedNothing', language_code))
        return False
    _draw(data, before // PER_PAGE + 1)


def hide(data: ControllerParams):
    """Not interested: the show named by the button goes for good; the page stays, ready to remove the next."""
    show_id = data['united_data'].get('i')
    if show_id:
        feed.hide(people.chat(data['chat_id']), int(show_id))
        analytics_events.track(data['chat_id'], 'advice_hidden', {'place': 'for_you'})
        notify(data['callback'], data['message'], get_message('notInterestedDone', data['language_code']))
    _draw(data, int(data['united_data'].get('p') or 1), hiding=True)


def _draw(data, page, hiding=False):
    chat_id, language_code, person = data['chat_id'], data['language_code'], people.chat(data['chat_id'])
    found = feed.look(person, language_code)
    cards = found.new + found.seen
    pages = max(1, (len(cards) + PER_PAGE - 1) // PER_PAGE)
    page = min(max(page, 1), pages)
    shown = cards[(page - 1) * PER_PAGE:page * PER_PAGE]
    render_messages(chat_id, [for_you_message(shown, page, pages, hiding, language_code, found.personal)], resending=data['is_command'])
    storage.set_user_state_data(chat_id, FOR_YOU, {'p': page})  # Back from a podcast comes to the same page
    # seen is what was drawn, not what was chosen: the rest waits, new, on its page
    fresh = feed.seen(person, [card.show_id for card in shown])
    if fresh:
        analytics_events.track(chat_id, 'advice_shown', {'place': 'for_you', 'count': fresh})


def for_you_message(cards, page, pages, hiding, language_code, personal=True) -> dict:
    text = get_message('forYouTitle', language_code)
    if not cards:
        return {'type': 'text', 'text': text + '\n\n' + get_message('forYouEmpty', language_code),
                'reply_markup': go_back_inline_markup(language_code)}
    if not personal:  # who follows nothing of their own: what is popular, and how to make it theirs
        text += '\n\n' + get_message('forYouPopular', language_code)
    first, group, gap = (page - 1) * PER_PAGE + 1, None, ''
    for number, card in enumerate(cards, first):
        if card.new is not group:
            group = card.new
            text += '\n\n<b>%s</b>' % get_message('forYouNew' if card.new else 'forYouSeen', language_code)
            gap = '\n'  # right under its heading
        text += '%s%d. <b>%s</b>: %s' % (gap, number, _plain(card.show, NAME_LIMIT), _plain(card.title, TITLE_LIMIT))
        reason = reason_text(card, language_code)
        text += '\n<i>%s</i>' % reason if reason else ''
        gap = '\n\n'
    text += '\n\n' + get_message('notInterestedHint' if hiding else 'forYouHint', language_code)
    if hiding:
        numbers = [{'text': '🙈 %d' % number, 'callback_data': {'tp': HIDE, 'i': card.show_id, 'p': page}}
                   for number, card in enumerate(cards, first)]
        under = [[{'text': get_message('notInterestedCancel', language_code), 'callback_data': {'tp': FOR_YOU, 'p': page}}]]
    else:
        numbers = [{'text': '🎧 %d' % number, 'callback_data': _listen(card)} for number, card in enumerate(cards, first)]
        under = [[{'text': get_message('notInterestedButton', language_code), 'callback_data': {'tp': FOR_YOU, 'p': page, 'h': 1}},
                  {'text': get_message('pickMoreButton', language_code), 'callback_data': {'tp': MORE}}]]
    turn = [{'text': arrow if 1 <= target <= pages else '-', 'callback_data': {'tp': FOR_YOU, 'p': min(max(target, 1), pages)}}
            for arrow, target in (('❮', page - 1), ('❯', page + 1))]
    under.append([turn[0], {'text': get_message('goBackMenuShort', language_code), 'callback_data': {'tp': 'bck'}}, turn[1]])
    return {'type': 'text', 'text': text, 'disable_web_page_preview': True, 'reply_markup': [numbers] + under}


def _listen(card) -> str:
    """The episode's own Listen button; `s` says in Amplitude where it was tapped. Compact: 64 bytes at most."""
    button = json.loads(card.button)
    button['dh_n'] = button['dh_n'].split('_')[0] + '_1'  # its place in the feed moves: looked for from the start
    button['s'] = analytics_events.FOR_YOU_SOURCE
    return json.dumps(button, separators=(',', ':'))


def reason_text(card, language_code) -> str:
    key = REASONS.get(card.reason)
    return get_message(key, language_code).format(show=_plain(card.because or '', NAME_LIMIT)) if key else ''


def _plain(text, limit) -> str:
    """Feed text for our HTML, cut between words where it can be."""
    text = telegram_html.plain_text(text)
    if len(text) > limit:
        text = text[:limit].rsplit(' ', 1)[0].rstrip(' ,.:;–-') + '…'
    return telegram_html.escape(text)


# --- Similar podcasts ------------------------------------------------------------------------------------------------

def open_similar(data: ControllerParams):
    """Route `similar`, from the page of a podcast: the shows like it. `p`: the page of the list."""
    chat_id, language_code = data['chat_id'], data['language_code']
    trail = _trail(data)
    if not trail:
        return render_outdated_screen(data)
    podcast = trail[-1]
    cards = feed.similar(podcast['id'], people.chat(chat_id), language_code)
    if not cards:
        notify(data['callback'], data['message'], get_message('similarNone', language_code))
        return False
    pages = (len(cards) + PER_PAGE - 1) // PER_PAGE
    page = (int(data['united_data'].get('p') or 1) - 1) % pages + 1  # "show others" goes round
    shown = cards[(page - 1) * PER_PAGE:page * PER_PAGE]
    render_messages(chat_id, [similar_message(podcast['title'], shown, page, pages, language_code)])
    storage.set_user_state_data(chat_id, TRAIL, {'trail': trail})
    storage.set_user_state_data(chat_id, SIMILAR, {'p': page})
    storage.set_user_state_data(chat_id, 'podcast', podcast)  # the page behind this list, for Back
    if not data['is_step_back']:
        analytics_events.track(chat_id, 'advice_shown', {'place': 'similar', 'count': len(shown)})


def _trail(data) -> list:
    """The podcasts of the lists behind this one, the last is what this list is similar to; [] when it is lost."""
    kept = storage.get_user_state_data(data['chat_id'], TRAIL) or {}
    trail, page = list(kept.get('trail') or []), storage.get_user_state_data(data['chat_id'], 'podcast')
    page = None if state_lost(page, 'id', 'title') or not page['id'] else page
    if data['is_step_forward']:  # the button on a podcast's page
        if page is None:
            return []
        states = storage.get_user_states(data['chat_id']) or []
        behind = trail if SIMILAR in states else []  # a trail of an earlier walk is not this one's
        return (behind + [page])[-TRAIL_LENGTH:]
    if data['is_step_back'] and len(trail) > 1 and page is not None and page['id'] == trail[-1]['id']:
        trail.pop()  # back from the page of the last list's own podcast: the list before it
    return trail


def similar_message(title, cards, page, pages, language_code) -> dict:
    text = '%s\n\n%s' % (get_message('similarTitle', language_code).format(show=_plain(title, NAME_LIMIT)),
                         get_message('similarHint', language_code))
    # a button's text is not HTML
    rows = [[{'text': telegram_html.plain_text(card.show)[:NAME_LIMIT],
              'callback_data': {'tp': 'podcast', 'id': card.show_id, 's': analytics_events.SIMILAR_SOURCE}}] for card in cards]
    if pages > 1:
        rows.append([{'text': get_message('pickMoreButton', language_code), 'callback_data': {'tp': SIMILAR, 'p': page + 1}}])
    return {'type': 'text', 'text': text, 'disable_web_page_preview': True,
            'reply_markup': rows + go_back_inline_markup(language_code)}
