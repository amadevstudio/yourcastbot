import json

from app.controller.general.notify import notify
from app.i18n.messages import get_message, emojiCodes
from app.jobs.nosub_digest import DIGEST_TOGGLE_ACTION, digest_enabled
from app.routes.message_tools import go_back_inline_markup
from app.routes.ptypes import ControllerParams
from app.service.ai import auto as ai_auto, paid_models, preferences, summary as ai_summary
from app.service.plan import entitlements
from app.service.record.text_format import (
    EPISODE_FORMAT_ACTIONS, SEPARATE, user_format)
from config import db_path
from db.sqliteAdapter import SQLighter
from lib.telegram.general.message_master import (
    InlineButtonData, MessageStructuresInterface, message_editor, render_messages)
from lib.tools.logger import logger


def reminders_mark(enabled: bool) -> str:
    return emojiCodes['whiteHeavyCheckMark'] if enabled else emojiCodes['crossMark']


def reminders_button_text(language_code, enabled: bool) -> str:
    key = "nosubDigestRemindersOn" if enabled else "nosubDigestRemindersOff"
    return reminders_mark(enabled) + " " + get_message(key, language_code)


def episode_format_label(language_code, episode_format) -> str:
    return get_message(
        next(action for action, fmt in EPISODE_FORMAT_ACTIONS.items() if fmt == episode_format),
        language_code)


def episode_format_buttons(language_code, value) -> list[list[InlineButtonData]]:
    """One button per choice; the current one is marked."""
    current = user_format(value)
    rows: list[list[InlineButtonData]] = []
    for action, episode_format in EPISODE_FORMAT_ACTIONS.items():
        mark = emojiCodes['whiteHeavyCheckMark'] + " " if episode_format == current else ""
        rows.append([{
            'text': mark + episode_format_label(language_code, episode_format),
            'callback_data': {'tp': action},
        }])
    return rows


AI_LANGUAGE_ACTION = 'aiLang'
SUMMARY_LENGTH_ACTION = 'sumLen'
AI_LANGUAGE_LINES = {preferences.EPISODES: ('e', 'aiLangEpisodes'), preferences.VOICE: ('v', 'aiLangVoice'),
                     preferences.STUDIO: ('s', 'aiLangStudio')}


def ai_languages() -> list[tuple[str, str, str]]:
    """The language choices of the AI page, in order: (key in the button, label, users.flags key)."""
    return [(*AI_LANGUAGE_LINES[kind], flag) for kind, flag in preferences.language_flags().items()]


def ai_language_value(language_code, preference) -> str:
    return get_message('aiLangMine' if preference == ai_summary.MINE else 'aiLangOriginal', language_code)


def summary_length_text(language_code, length) -> str:
    return get_message('aiLength', language_code) + ' · ' + get_message(
        'aiLengthDetailed' if length == ai_summary.DETAILED else 'aiLengthBrief', language_code)


def _flags(user) -> dict:
    try:
        return json.loads(user['flags'] or '{}')
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        return {}


def _stored_episode_format(user):
    try:
        return user['episode_format']
    except (KeyError, IndexError, TypeError):
        return None


def show_digest_reminder_settings(has_bot_subscription: bool) -> bool:
    # Paid users already get the audio; the weekly text is nosub-only.
    return not bool(has_bot_subscription)


def _read_user(chat_id):
    db_users = SQLighter(db_path)
    try:
        return (db_users.get_user_by_tg(chat_id),
                db_users.is_user_have_bot_subscription(chat_id))
    finally:
        db_users.close()


def _screen(text, keyboard) -> list[MessageStructuresInterface]:
    return [{
        'type': 'text',
        'text': text,
        'reply_markup': keyboard,
        'disable_web_page_preview': True,
    }]


def open_settings(data: ControllerParams):
    render_messages(
        data['chat_id'],
        construct_settings_message(data['language_code'], data['chat_id']))


def open_episode_text_settings(data: ControllerParams):
    render_messages(
        data['chat_id'],
        construct_episode_text_message(data['language_code'], data['chat_id']))


def open_ai_settings(data: ControllerParams):
    render_messages(
        data['chat_id'],
        construct_ai_message(data['language_code'], data['chat_id']))


def open_reminder_settings(data: ControllerParams):
    render_messages(
        data['chat_id'],
        construct_reminders_message(data['language_code'], data['chat_id']))


def construct_settings_message(language_code, chat_id) -> list[MessageStructuresInterface]:
    """The sections; each button shows what is set in it."""
    user, has_bot_subscription = _read_user(chat_id)

    episode_text_button: InlineButtonData = {
        'text': get_message("settingsEpisodeTextTitle", language_code) + " · "
                + episode_format_label(language_code, user_format(_stored_episode_format(user))),
        'callback_data': {'tp': 'settsText'},
    }
    keyboard: list[list[InlineButtonData]] = [[episode_text_button]]
    if ai_summary.enabled():
        keyboard.append([{'text': get_message('settingsAiTitle', language_code), 'callback_data': {'tp': 'settsSum'}}])
    if show_digest_reminder_settings(has_bot_subscription):
        reminders_button: InlineButtonData = {
            'text': get_message("settingsRemindersTitle", language_code) + " · "
                    + reminders_mark(digest_enabled(user)),
            'callback_data': {'tp': 'settsRem'},
        }
        keyboard.append([reminders_button])
    keyboard += go_back_inline_markup(language_code)

    text = ("<b>" + get_message("bot_settings", language_code) + "</b>\n\n"
            + get_message("settingsPickSection", language_code))
    return _screen(text, keyboard)


def construct_episode_text_message(language_code, chat_id) -> list[MessageStructuresInterface]:
    user, _ = _read_user(chat_id)
    text = ("<b>" + get_message("settingsEpisodeTextTitle", language_code) + "</b>\n\n"
            + get_message("episodeFormatHelp", language_code))
    keyboard = episode_format_buttons(language_code, _stored_episode_format(user))
    keyboard += go_back_inline_markup(language_code)
    return _screen(text, keyboard)


def construct_ai_message(language_code, chat_id) -> list[MessageStructuresInterface]:
    """Every AI choice: the summaries' language of each kind (a tap switches it), the length of an
    episode's summary, summaries of new episodes, and better models for a chat that pays."""
    user, _ = _read_user(chat_id)
    flags = _flags(user)
    text = ("<b>" + get_message("settingsAiTitle", language_code) + "</b>\n\n"
            + get_message("settingsAiHelp", language_code) + "\n\n"
            + get_message("aiLengthHelp", language_code) + "\n\n"
            + get_message("summaryAutoHelp", language_code))
    keyboard: list[list[InlineButtonData]] = [[{
        'text': get_message(label, language_code) + ' · ' + ai_language_value(language_code, flags.get(flag)),
        'callback_data': {'tp': AI_LANGUAGE_ACTION, 'k': key},
    }] for key, label, flag in ai_languages()]
    keyboard.append([{
        'text': summary_length_text(language_code, flags.get(ai_summary.LENGTH_FLAG)),
        'callback_data': {'tp': SUMMARY_LENGTH_ACTION},
    }])
    keyboard.append([{
        'text': get_message('summaryAutoOn' if flags.get(ai_auto.FLAG) else 'summaryAutoOff', language_code),
        'callback_data': {'tp': ai_auto.TOGGLE_ACTION},
    }])
    # better models: a chat that paid and has a plan running sees the switch, nobody else
    kind = _paid_models_standing(chat_id)
    if kind in paid_models.SWITCH:
        text += '\n\n' + paid_models.settings_help(language_code)
        keyboard.append([{
            'text': get_message('paidModelsOn' if kind == paid_models.ON else 'paidModelsOff', language_code),
            'callback_data': {'tp': paid_models.TOGGLE_ACTION},
        }])
    return _screen(text, keyboard + go_back_inline_markup(language_code))


def _paid_models_standing(chat_id):
    try:
        return paid_models.standing(chat_id)
    except Exception as e:  # the settings screen never fails over it: no switch then
        logger.warn('settings: paid models:', type(e).__name__, e)
        return None


def construct_reminders_message(language_code, chat_id) -> list[MessageStructuresInterface]:
    user, _ = _read_user(chat_id)
    text = ("<b>" + get_message("settingsRemindersTitle", language_code) + "</b>\n\n"
            + get_message("nosubDigestRemindersHelp", language_code))
    toggle_button: InlineButtonData = {
        'text': reminders_button_text(language_code, digest_enabled(user)),
        'callback_data': {'tp': DIGEST_TOGGLE_ACTION},
    }
    return _screen(text, [[toggle_button]] + go_back_inline_markup(language_code))


def _redraw(data: ControllerParams, screen: list[MessageStructuresInterface]):
    """Edits the screen the button is on; a new message when it cannot be edited."""
    if data['callback'] is not None and data['callback'].message is not None:
        try:
            message_editor(
                data['chat_id'], screen[0], data['callback'].message.message_id)
            return
        except Exception:
            pass
    render_messages(data['chat_id'], screen)


def toggle_digest_reminders(data: ControllerParams):
    db_users = SQLighter(db_path)
    try:
        user = db_users.get_user_by_tg(data['chat_id'])
        enabled = not digest_enabled(user)
        db_users.set_nosub_digest_enabled(data['chat_id'], enabled)
    finally:
        db_users.close()

    notify(
        data['callback'], data['message'],
        get_message(
            "nosubDigestRemindersOnToast" if enabled
            else "nosubDigestRemindersOffToast",
            data['language_code']))
    _redraw(data, construct_reminders_message(data['language_code'], data['chat_id']))


def mute_digest_reminders(data: ControllerParams):
    db_users = SQLighter(db_path)
    try:
        db_users.set_nosub_digest_enabled(data['chat_id'], False)
    finally:
        db_users.close()

    notify(
        data['callback'], data['message'],
        get_message("nosubDigestMutedToast", data['language_code']))

    if data['callback'] is not None and data['callback'].message is not None:
        try:
            from agent.bot_telebot import bot
            bot.edit_message_reply_markup(
                data['chat_id'],
                data['callback'].message.message_id,
                reply_markup=None)
        except Exception:
            pass


def set_episode_format_handler(episode_format):
    def set_episode_format(data: ControllerParams):
        db_users = SQLighter(db_path)
        try:
            db_users.set_episode_format(data['chat_id'], episode_format)
            db_users.mark_rich_hint_sent(data['chat_id'])
        finally:
            db_users.close()

        notify(data['callback'], data['message'],
               episode_format_label(data['language_code'], episode_format))
        _redraw(data, construct_episode_text_message(data['language_code'], data['chat_id']))

    return set_episode_format


def _set_flag(chat_id, flag, value):
    db_users = SQLighter(db_path)
    try:
        db_users.set_user_flag(chat_id, flag, value)
    finally:
        db_users.close()


def toggle_ai_language(data: ControllerParams):
    """A line of the AI page: that kind's summaries switch between the original language and Telegram's."""
    try:
        key = json.loads(data['callback'].data)['k']
        label, flag = next((label, flag) for k, label, flag in ai_languages() if k == key)
    except (AttributeError, KeyError, TypeError, ValueError, StopIteration):
        notify(data['callback'], data['message'], get_message('screenOutdated', data['language_code']))
        _redraw(data, construct_ai_message(data['language_code'], data['chat_id']))
        return
    user, _ = _read_user(data['chat_id'])
    choice = ai_summary.ORIGINAL if _flags(user).get(flag) == ai_summary.MINE else ai_summary.MINE
    _set_flag(data['chat_id'], flag, choice)
    notify(data['callback'], data['message'],
           get_message(label, data['language_code']) + ': ' + ai_language_value(data['language_code'], choice))
    _redraw(data, construct_ai_message(data['language_code'], data['chat_id']))


def toggle_summary_length(data: ControllerParams):
    """The summaries of episodes: short or detailed."""
    user, _ = _read_user(data['chat_id'])
    detailed = _flags(user).get(ai_summary.LENGTH_FLAG) == ai_summary.DETAILED
    choice = ai_summary.BRIEF if detailed else ai_summary.DETAILED
    _set_flag(data['chat_id'], ai_summary.LENGTH_FLAG, choice)
    notify(data['callback'], data['message'], summary_length_text(data['language_code'], choice))
    _redraw(data, construct_ai_message(data['language_code'], data['chat_id']))


def set_summary_language_handler(choice):
    """The episodes' language buttons of the summaries page before the AI page (old messages)."""
    def set_summary_language(data: ControllerParams):
        _set_flag(data['chat_id'], ai_summary.LANGUAGE_FLAG, choice)
        notify(data['callback'], data['message'], get_message('aiLangEpisodes', data['language_code']) + ': '
               + ai_language_value(data['language_code'], choice))
        _redraw(data, construct_ai_message(data['language_code'], data['chat_id']))

    return set_summary_language


def toggle_auto_summary(data: ControllerParams):
    """Summaries of new episodes on or off (app/service/ai/auto.py)."""
    db_users = SQLighter(db_path)
    try:
        enabled = not db_users.get_user_flag(data['chat_id'], ai_auto.FLAG)
        db_users.set_user_flag(data['chat_id'], ai_auto.FLAG, 1 if enabled else 0)
    finally:
        db_users.close()
    rights = entitlements.of(data['chat_id'])
    without_plan = enabled and not rights.ai
    text = get_message('summaryAutoNeedsPlan' if without_plan else 'summaryAutoOn' if enabled else 'summaryAutoOff',
                       data['language_code'])
    if without_plan and rights.grant:
        text = get_message('aiGrantNoAi', data['language_code']) + ' ' + text
    notify(data['callback'], data['message'], text, alert=without_plan)
    _redraw(data, construct_ai_message(data['language_code'], data['chat_id']))


def toggle_paid_models(data: ControllerParams):
    """Better models on or off (app/service/ai/paid_models.py); a button left from when the chat paid and
    had a plan: the screen is drawn again without it."""
    kind = _paid_models_standing(data['chat_id'])
    if kind not in paid_models.SWITCH:
        notify(data['callback'], data['message'], get_message('screenOutdated', data['language_code']))
    else:
        enabled = kind != paid_models.ON
        _set_flag(data['chat_id'], paid_models.FLAG, 1 if enabled else 0)
        notify(data['callback'], data['message'],
               get_message('paidModelsOn' if enabled else 'paidModelsOff', data['language_code']))
    _redraw(data, construct_ai_message(data['language_code'], data['chat_id']))


def use_separate_episode_format(data: ControllerParams):
    """The button under the one-time note after the first rich message."""
    db_users = SQLighter(db_path)
    try:
        db_users.set_episode_format(data['chat_id'], SEPARATE)
        db_users.mark_rich_hint_sent(data['chat_id'])
    finally:
        db_users.close()

    done = get_message("richHintDone", data['language_code'])
    notify(data['callback'], data['message'], episode_format_label(data['language_code'], SEPARATE))
    if data['callback'] is not None and data['callback'].message is not None:
        try:
            from agent.bot_telebot import bot
            bot.edit_message_text(
                done, data['chat_id'], data['callback'].message.message_id, reply_markup=None)
            return
        except Exception:
            pass
    render_messages(data['chat_id'], [{'type': 'text', 'text': done}])
