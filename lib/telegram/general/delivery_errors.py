"""Delivery failure reasons, independent of how each sender handles them."""
from enum import StrEnum

from requests.exceptions import ConnectionError as RequestsConnectionError, Timeout as RequestsTimeout


class DeliveryReason(StrEnum):
    BOT_BLOCKED = "bot_blocked"
    USER_DEACTIVATED = "user_deactivated"
    NEVER_STARTED = "never_started"
    INVALID_RECIPIENT = "invalid_recipient"
    CHANNEL_SKIPPED = "channel_skipped"
    CHANNEL_GONE = "channel_gone"
    CHAT_NOT_FOUND = "chat_not_found"
    GROUP_REMOVED = "group_removed"
    GROUP_MIGRATED = "group_migrated"
    GROUP_DELETED = "group_deleted"
    RATE_LIMITED = "rate_limited"
    TRANSIENT = "transient"
    UNKNOWN = "unknown"


# NEVER_STARTED: used the bot only inline (@bot in another chat); a bot may not write first
PRIVATE_USER_UNAVAILABLE = frozenset({
    DeliveryReason.BOT_BLOCKED, DeliveryReason.USER_DEACTIVATED, DeliveryReason.NEVER_STARTED,
})
CHAT_UNAVAILABLE = PRIVATE_USER_UNAVAILABLE | {
    DeliveryReason.CHAT_NOT_FOUND, DeliveryReason.GROUP_REMOVED,
    DeliveryReason.GROUP_MIGRATED, DeliveryReason.GROUP_DELETED,
}

# Canonical descriptions are declared once; the prefix below derives precisely the
# original case-sensitive substring matching for serialized legacy Bot API errors.
_BOT_API = {
    (403, "bot was blocked by the user"): DeliveryReason.BOT_BLOCKED,
    (403, "user is deactivated"): DeliveryReason.USER_DEACTIVATED,
    (403, "bot can't initiate conversation with a user"): DeliveryReason.NEVER_STARTED,
    (400, "chat not found"): DeliveryReason.CHAT_NOT_FOUND,
    (403, "bot was kicked from the group chat"): DeliveryReason.GROUP_REMOVED,
    (403, "bot was kicked from the supergroup chat"): DeliveryReason.GROUP_REMOVED,
    (403, "bot is not a member of the group chat"): DeliveryReason.GROUP_REMOVED,
    (403, "bot is not a member of the supergroup chat"): DeliveryReason.GROUP_REMOVED,
    (403, "the group chat was deleted"): DeliveryReason.GROUP_DELETED,
    (400, "group chat was upgraded to a supergroup chat"): DeliveryReason.GROUP_MIGRATED,
}
_PREFIX = {400: "Bad Request: ", 403: "Forbidden: "}
_LEGACY_TEXT = {
    **{_PREFIX[code] + description: reason for (code, description), reason in _BOT_API.items()},
    "GROUP_CHAT_UPGRADED": DeliveryReason.GROUP_MIGRATED,
    "PEER_ID_INVALID": DeliveryReason.CHAT_NOT_FOUND,
    "Bad Request: CHAT_ID_EMPTY": DeliveryReason.CHAT_NOT_FOUND,
    "bot is not a member of the channel": DeliveryReason.CHANNEL_GONE,
    "need administrator rights in the channel": DeliveryReason.CHANNEL_GONE,
    "bot was kicked from the channel": DeliveryReason.CHANNEL_GONE,
    "Could not find the input entity for PeerChannel": DeliveryReason.CHANNEL_GONE,
}
_TELETHON = {
    "UserIsBlockedError": DeliveryReason.BOT_BLOCKED,
    "InputUserDeactivatedError": DeliveryReason.USER_DEACTIVATED,
    "ChannelPrivateError": DeliveryReason.CHANNEL_GONE,
    "ChatWriteForbiddenError": DeliveryReason.CHANNEL_GONE,
    "ChatAdminRequiredError": DeliveryReason.CHANNEL_GONE,
}


def confirmed_delivery_reason(error) -> DeliveryReason:
    """Classify a structured Bot API error; arbitrary exception text is not proof."""
    code = getattr(error, "error_code", None)
    if type(code) is int:
        # Keep imported only when needed: legacy readers don't require a Bot API client.
        try:
            from telebot.apihelper import ApiTelegramException
        except ImportError:
            ApiTelegramException = ()

        if isinstance(error, ApiTelegramException):
            if code == 429:
                return DeliveryReason.RATE_LIMITED
            if 500 <= code < 600:
                return DeliveryReason.TRANSIENT
            description = getattr(error, "description", "")
            if isinstance(description, str):
                prefix = _PREFIX.get(code, "").lower()
                normalized = description.strip().lower().removeprefix(prefix)
                return _BOT_API.get((code, normalized), DeliveryReason.UNKNOWN)
    if isinstance(error, (TimeoutError, ConnectionError, RequestsTimeout, RequestsConnectionError)):
        return DeliveryReason.TRANSIENT
    return DeliveryReason.UNKNOWN


def api_retry_after(error) -> int | None:
    """Only Telegram's explicit 429 rejection is safe to repeat after a delay."""
    if confirmed_delivery_reason(error) != DeliveryReason.RATE_LIMITED:
        return None
    parameters = error.result_json.get("parameters")
    nested = parameters.get("retry_after") if isinstance(parameters, dict) else None
    for wait in (nested, getattr(error, "retry_after", None), getattr(error, "seconds", None)):
        if type(wait) is int and wait >= 0:
            return wait
    return None


def matches_delivery_reason(error, accepted: frozenset[DeliveryReason]) -> bool:
    """Keep Telethon and serialized-error fallbacks for existing senders."""
    if confirmed_delivery_reason(error) in accepted:
        return True
    if _TELETHON.get(type(error).__name__) in accepted:
        return True
    detail = str(error)
    return any(reason in accepted and snippet in detail for snippet, reason in _LEGACY_TEXT.items())
