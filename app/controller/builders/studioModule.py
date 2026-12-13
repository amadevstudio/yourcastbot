"""The menu's Studio page (route `studio`): what can be sent to the bot to be made into something else.

One section for what works the same way to the user: send material, pick what to make of it. Voice
messages (app/service/ai/voice.py: a summary or the full text) and, while the studio is on
(app/service/studio), a link to an article or a GitHub repository or a file (a summary, the full text or
a podcast). Before 2026-12-12 voice messages had a page of their own and the studio had none: it was found
only by sending a file or a link.

The page says what the chat's own plan gives (AI hours for audio left, podcast minutes left, or where they
come with a plan), the limits and privacy in a collapsed quote, and opens the AI page of /settings (the
summaries' languages are there and nowhere else). A link typed on this page is taken as in search (the
route `search` reads it: studio, or a podcast's page); a file or a voice message is taken on any screen.
"""
from app.i18n.messages import get_message
from app.routes.message_tools import go_back_inline_markup
from app.routes.ptypes import ControllerParams
from lib.telegram.general.message_master import render_messages

def _plan_lines(chat_id, lang, studio_on) -> list[str]:
    from app.service.ai import quota
    from app.service.ai.offer import length_text
    from app.service.plan import entitlements
    rights = entitlements.of(chat_id)
    if not rights.ai:
        return [get_message('studioPageNoAi' if studio_on else 'studioPageNoAiVoice', lang)]
    hours = quota.check(chat_id, 0)
    lines = [get_message('studioPageAiLeft', lang).format(
        left=length_text(hours.left, lang), limit=length_text(hours.limit, lang))]
    if studio_on:
        from db import studio
        limit = int(rights.get('studio_minutes') or 0) * 60
        if limit:
            left = max(limit - studio.used_seconds(chat_id), 0)
            lines.append(get_message('studioPageMinutesLeft', lang).format(left=left // 60, limit=limit // 60))
        else:
            lines.append(get_message('studioPagePaidOnly', lang))
    return lines


def construct_studio_message(lang, chat_id) -> dict:
    import config
    from app.service.studio import screens as studio_screens, source
    studio_on = studio_screens.enabled()
    kinds = ['studioPageVoice'] + (['studioPageLink', 'studioPageRepo', 'studioPageFile'] if studio_on else [])
    text = get_message('studioPageTitle', lang) + '\n\n' + get_message('studioPageIntro', lang) + '\n'
    text += '\n'.join(get_message(key, lang) for key in kinds)
    if studio_on:
        text += '\n\n' + get_message('studioPagePodcast', lang).format(minutes=max(config.studio_length_caps))
    text += '\n\n' + '\n'.join(_plan_lines(chat_id, lang, studio_on))
    details = [get_message('studioPageVoiceDetails', lang)]
    if studio_on:
        details.append(get_message('studioPageStudioDetails', lang).format(mb=source.MAX_FILE_BYTES // (1024 * 1024)))
    text += '\n\n<blockquote expandable>' + '\n\n'.join(details) + '</blockquote>'
    keyboard = studio_screens.example_rows(lang)  # what a podcast sounds like, before anything is sent
    keyboard += [[{'text': get_message('studioPageAiSettings', lang), 'callback_data': {'tp': 'settsSum'}}]]
    return {'type': 'text', 'text': text, 'disable_web_page_preview': True,
            'reply_markup': keyboard + go_back_inline_markup(lang)}


def open_studio(data: ControllerParams):
    render_messages(data['chat_id'], [construct_studio_message(data['language_code'], data['chat_id'])])


def show_in_place(chat_id, lang, message_id, route='studio'):
    """A message outside the route map (a studio card, a voice card) becomes the chat's screen: the Studio
    page (stack menu, studio) or the menu, drawn on it, and it is the message route taps edit from now on
    (else "AI settings" or Back on it would edit the screen stored before, up the chat)."""
    from app.controller.builders.menuModule import construct_menu_message
    from app.repository.storage import storage
    from lib.telegram.general.message_master import message_editor
    screen = (construct_studio_message(lang, chat_id) if route == 'studio'
              else construct_menu_message(lang, chat_id)[0])
    storage.clear_user_storage(chat_id)
    storage.add_user_state(chat_id, 'menu')
    if route == 'studio':
        storage.add_user_state(chat_id, 'studio')
    try:
        message_editor(chat_id, screen, message_id)
    except Exception:  # too old to edit: the screen as a message of its own
        render_messages(chat_id, [screen], resending=True)
        return
    storage.set_user_message_structures(chat_id, [{'id': message_id, 'type': screen['type']}])
    storage.del_user_resend_flag(chat_id)
