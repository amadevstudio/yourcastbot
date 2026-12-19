"""Who may connect a Telegram channel to the bot.

A connected channel gets the episodes of the podcasts its owner binds to it, posted by the bot.
So a chat connects only a channel (not a group, not a private chat) that it administers, where
the bot is an administrator allowed to post, and that no other chat has connected. Before
2026-12-19 the bot asked only `getChat`: anyone could connect any channel the bot was an admin of
(another user's) and post there.
"""
OK = 'ok'
NOT_FOUND = 'notFound'          # Telegram does not show the channel or its members to the bot
NOT_CHANNEL = 'notChannel'
NOT_ADMIN = 'notAdmin'          # the chat is not an administrator of the channel
BOT_CANT_POST = 'botCantPost'   # the bot is not an administrator allowed to post
HELD_BY_OTHER = 'heldByOther'   # another chat connected it

ADMIN_STATUSES = ('creator', 'administrator')


def channel_id_from_forward(channel_id):
    """Telethon's forward header names a channel by its bare id; the Bot API's id is -100<id>."""
    if isinstance(channel_id, int) and channel_id > 0:
        return int('-100%d' % channel_id)
    return channel_id


def keys(chat) -> list[str]:
    """What a channel may be stored as: its numeric id, and for rows from before, its @username."""
    found = [str(chat.id)]
    username = getattr(chat, 'username', None)
    if username:
        found.append('@' + str(username))
    return found


def check(api, user_chat_id, raw_id, held_by_other) -> tuple[str, object]:
    """(status, chat). `api` is the Bot API client (telebot's), `held_by_other(keys)` asks the
    database whether another chat holds the channel under one of those keys."""
    try:
        chat = api.get_chat(raw_id)
    except Exception:
        return NOT_FOUND, None
    if chat is None:
        return NOT_FOUND, None
    if getattr(chat, 'type', None) != 'channel':
        return NOT_CHANNEL, chat
    try:
        member = api.get_chat_member(chat.id, int(user_chat_id))
    except Exception:
        # the bot sees a channel's members only as its administrator
        return NOT_FOUND, chat
    if getattr(member, 'status', None) not in ADMIN_STATUSES:
        return NOT_ADMIN, chat
    try:
        me = api.get_chat_member(chat.id, api.user.id)
    except Exception:
        return NOT_FOUND, chat
    if getattr(me, 'status', None) != 'administrator' or not getattr(me, 'can_post_messages', False):
        return BOT_CANT_POST, chat
    if held_by_other(keys(chat)):
        return HELD_BY_OTHER, chat
    return OK, chat
