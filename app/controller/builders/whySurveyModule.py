# -*- coding: utf-8 -*-
"""The answers to the survey (app/jobs/why_survey.py): why no plan, or why the trial went unused.

A reason's button opens the route `why`: the answer is kept (`users.flags`
`why_answer`, the last one tapped), counted (`survey_answer`) and sent to the
creator, and the question (the tapped message) turns into one asking for a few
words more (the idle trials: what got in the way), with the bot's channel to read
and to write to (`channel_url`, `channel_direct_url`) and Back; it becomes the
chat's screen, so Back and search edit it in turn. A question that cannot be
edited (deleted): the answer comes as a new message.
Only a chat the survey went to answers (a crafted button is a silent tap); its
first answer gives the week of Relay (`why_survey.grant_week`, once) and the
message says so. A chat whose own podcasts all have new episodes turned off gets
a button that turns them on (`muted`, `TURN_ON`): the gift brought it nothing.
The next text there goes to the creator as it is and is kept for the admin page
"Product" (`users.flags` `why_text`, the last one; `survey_text`), and the chat is back at the menu. Half an hour later, or a
link, a text is a search again, as after Ask.
Lock: python app/jobs/test_why_survey.py
"""
import time

from app.controller.builders import summaryModule
from app.controller.builders.adminModule import send_message_to_creator
from app.controller.general.notify import notify, render_outdated_screen
from app.i18n.messages import get_message
from app.jobs.why_survey import ACTION, ANSWERS, GROUP_FLAG, IDLE_ANSWERS, REWARD_HOURS, SURVEY_FLAG, grant_week
from app.repository.storage import storage
from app.routes.message_tools import go_back_inline_markup
from app.routes.screen_state import state_lost
from app.service import analytics_events
from app.service.podcast import muted
from config import channel_direct_url, channel_url, db_path
from lib.telegram.general.message_master import message_editor, render_messages
from lib.tools.logger import logger

ANSWER_FLAG = "why_answer"
TEXT_FLAG = "why_text"  # the text after the answer, for the admin page "Product"
TURN_ON = "on"  # the button under the answer: new episodes of the chat's podcasts
IDLE_SECONDS = 30 * 60
TEXT_LIMIT = 2000


def why_route(data):
    """Route `why`: a reason's button, then the user's text."""
    if data['callback'] is not None:
        if (data.get('united_data') or {}).get('a') == TURN_ON:
            return turn_on(data)
        return answer(data)
    return comment(data)


def _menu_markup(language_code) -> list:
    return [[{'text': get_message('goBackMenu', language_code), 'callback_data': {'tp': 'menu'}}]]


def _replace_question(data, screen) -> None:
    """The answer takes the place of the tapped question and becomes the chat's screen."""
    message_id = getattr(data['message'], 'message_id', None)
    if message_id is not None:
        try:
            message_editor(data['chat_id'], screen, message_id)
            storage.set_user_message_structures(data['chat_id'], [{'id': message_id, 'type': screen['type']}])
            storage.del_user_resend_flag(data['chat_id'])
            return
        except Exception:
            pass
    render_messages(data['chat_id'], [screen], resending=True)


def _muted_shows(chat_id):
    """The podcasts to offer turning on, while a plan that brings them runs. Never fails the answer."""
    from db.tariff_rows import running_plan_level
    try:
        return muted.shows(chat_id) if running_plan_level(chat_id) > 0 else []
    except Exception as e:
        logger.warn("why survey: muted shows", type(e).__name__, e)
        return None


def _screen(language_code, choice, group, lead, turn_on_row=False) -> dict:
    """After an answer: `lead` (the gift, the podcasts), a few words asked for, the channel and Back."""
    text = get_message("whyWrite" if choice == "own" else "whyMoreOld" if group in ("old", "asleep")
                       else "whyMoreIdle" if choice in IDLE_ANSWERS else "whyMore", language_code)
    text = "\n\n".join(lead + [text])
    if choice == "pay":  # paying is inconvenient: often a card that does not work in the country
        text += "\n\n" + get_message("payAbroadHint", language_code)
    text += "\n\n" + get_message("whyChannelLine", language_code)
    return {
        'type': 'text', 'disable_web_page_preview': True, 'text': text,
        'reply_markup': ([[{'text': get_message("whyShowsButton", language_code),
                            'callback_data': {'tp': ACTION, 'a': TURN_ON}}]] if turn_on_row else [])
        + ([[{'text': get_message("whySearch", language_code), 'callback_data': {'tp': 'search'}}]]
           if group in ("old", "asleep") else [])
        + [[{'text': get_message("whyChannelRead", language_code), 'url': channel_url},
            {'text': get_message("whyChannel", language_code), 'url': channel_direct_url}]]
        + go_back_inline_markup(language_code),
    }


def turn_on(data):
    """The button under the answer: new episodes of the chat's podcasts come from now on."""
    language_code, chat_id = data['language_code'], data['chat_id']
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        choice, group = db.get_user_flag(chat_id, ANSWER_FLAG), db.get_user_flag(chat_id, GROUP_FLAG)
    finally:
        db.close()
    shows = _muted_shows(chat_id) if choice else []
    if not shows:  # on already, or nobody can say now which ones publish
        notify(data['callback'], data['message'],
               get_message("parsingError", language_code) if shows is None else '', alert=shows is None)
        return False
    muted.turn_on(chat_id, shows)
    notify(data['callback'], data['message'], '')
    analytics_events.track(chat_id, "delivery_turned_on", {"shows": len(shows), "source": "survey"})
    lead = [get_message("whyShowsOn", language_code).format(shows=muted.names(shows, language_code))]
    storage.set_user_state_data(chat_id, ACTION, {'a': choice, 'at': time.time()})
    _replace_question(data, _screen(language_code, choice, group, lead))


def answer(data):
    language_code = data['language_code']
    choice = (data.get('united_data') or {}).get('a')
    if choice not in ANSWERS:
        notify(data['callback'], data['message'], '')
        return False
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        if db.get_user_flag(data['chat_id'], SURVEY_FLAG) in (None, 'control'):  # not asked: a crafted button
            notify(data['callback'], data['message'], '')
            return False
        db.set_user_flag(data['chat_id'], ANSWER_FLAG, choice)
        group = db.get_user_flag(data['chat_id'], GROUP_FLAG)
    finally:
        db.close()
    notify(data['callback'], data['message'], get_message("whyThanksToast", language_code))
    hours = grant_week(data['chat_id'])
    analytics_events.track(data['chat_id'], "survey_answer", {"answer": choice, "reward_hours": hours})
    send_message_to_creator("#survey %s (%s) from %s%s" % (
        choice, language_code, data['chat_id'], ", +%d d of Relay" % (hours // 24) if hours else ""))
    storage.set_user_state_data(data['chat_id'], ACTION, {'a': choice, 'at': time.time()})
    lead = [get_message("whyRewardGiven", language_code).format(days=REWARD_HOURS // 24)] if hours else []
    shows = _muted_shows(data['chat_id'])
    if shows:
        lead.append(get_message("whyShowsOff", language_code).format(shows=muted.names(shows, language_code)))
    _replace_question(data, _screen(language_code, choice, group, lead, turn_on_row=bool(shows)))


def comment(data):
    language_code = data['language_code']
    state = storage.get_user_state_data(data['chat_id'], ACTION)
    if state_lost(state, 'a', 'at'):
        return render_outdated_screen(data)
    text = str(getattr(data['message'], 'text', '') or '').strip()
    if time.time() - float(state['at'] or 0) > IDLE_SECONDS or summaryModule.is_link(text):
        return summaryModule.search_instead(data)
    if not text:  # a voice message, a photo
        render_messages(data['chat_id'], [{
            'type': 'text', 'text': get_message("whyTextOnly", language_code),
            'reply_markup': go_back_inline_markup(language_code)}], resending=True)
        return
    from db.sqliteAdapter import SQLighter
    db = SQLighter(db_path)
    try:
        db.set_user_flag(data['chat_id'], TEXT_FLAG, text[:TEXT_LIMIT])
        db.set_user_flag(data['chat_id'], TEXT_FLAG + '_at', int(time.time()))
    finally:
        db.close()
    analytics_events.track(data['chat_id'], "survey_text", {"answer": state['a'], "chars": len(text)})
    send_message_to_creator("#survey %s (%s) from %s:\n%s" % (  # plain text: no parse mode
        state['a'], language_code, data['chat_id'], text[:TEXT_LIMIT]))
    storage.add_user_state(data['chat_id'], 'menu')
    render_messages(data['chat_id'], [{
        'type': 'text', 'text': get_message("whyGot", language_code),
        'reply_markup': _menu_markup(language_code)}], resending=True)
    return False
