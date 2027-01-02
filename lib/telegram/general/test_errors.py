# -*- coding: utf-8 -*-
"""Telegram error classification. No network.

Run from the repo root: python lib/telegram/general/test_errors.py
"""
import datetime
import email.utils
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from lib.telegram.general.errors import (  # noqa: E402
    message_to_edit_not_found, user_unavailable_error,
    audio_source_gone, expected_send_noise, message_to_delete_not_found,
    entities_parse_error, file_refused, telegram_server_error, channel_gone_error,
    enclosure_retry_after, ENCLOSURE_WAIT_MAX)


def _assert_eq(got, expected, label):
    if got != expected:
        raise AssertionError("%s: expected %r, got %r" % (label, expected, got))
    print("ok  %s = %r" % (label, got))


class _HostRefused(Exception):
    """requests' HTTPError from raise_for_status: the text and the response's headers."""
    def __init__(self, code, headers):
        super().__init__("%s Client Error: Too Many Requests for url: https://cdn.example/ep.mp3" % code)
        self.response = type('Response', (), {'headers': headers})()


def check_enclosure_rate_limit():
    week = email.utils.format_datetime(
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=8), usegmt=True)
    over_quota = _HostRefused(429, {'Retry-After': week, 'x-over-quota': 'yes'})
    _assert_eq(audio_source_gone(over_quota), True, "enclosure 429 for a week is gone for now")
    _assert_eq(enclosure_retry_after(over_quota) > 7 * 86400, True, "a Retry-After date is seconds from now")
    short = _HostRefused(429, {'Retry-After': '120'})
    _assert_eq(enclosure_retry_after(short), 120, "Retry-After seconds")
    _assert_eq(audio_source_gone(short), False, "enclosure 429 for two minutes retries")
    _assert_eq(audio_source_gone(_HostRefused(429, {'Retry-After': str(ENCLOSURE_WAIT_MAX)})), True,
               "an hour's wait is gone for now")
    bare = _HostRefused(429, {})
    _assert_eq((enclosure_retry_after(bare), audio_source_gone(bare)), (None, False),
               "enclosure 429 without Retry-After retries")
    _assert_eq(enclosure_retry_after(_HostRefused(429, {'Retry-After': 'soon'})), None, "junk Retry-After")
    _assert_eq(expected_send_noise(bare), True, "enclosure 429 is expected noise, not ERR")
    _assert_eq(enclosure_retry_after(RuntimeError("Too Many Requests: retry after 5")), None,
               "Telegram's 429 is not the host's")
    _assert_eq(enclosure_retry_after(_HostRefused(403, {'Retry-After': '120'})), None, "only a 429 waits")


def main():
    check_enclosure_rate_limit()
    unavailable = [
        "Forbidden: bot was blocked by the user",
        "Bad Request: chat not found",
        "Forbidden: user is deactivated",
        "Forbidden: bot can't initiate conversation with a user",  # used it inline only, never started it
        "Forbidden: bot was kicked from the group chat",
        "Forbidden: bot was kicked from the supergroup chat",
        "A request to the Telegram API was unsuccessful. Error code: 400. "
        "Description: Bad Request: group chat was upgraded to a supergroup chat",
        "GROUP_CHAT_UPGRADED",
        "Bad Request: PEER_ID_INVALID",
        "Forbidden: the group chat was deleted",
    ]
    for text in unavailable:
        _assert_eq(user_unavailable_error(text), True, text[:48])

    still_alive = [
        "Too Many Requests: retry after 37",
        "Bad Request: message text is empty",
        "failed to get HTTP URL content",
        "Bad Request: message to edit not found",
    ]
    for text in still_alive:
        _assert_eq(user_unavailable_error(text), False, text[:48])

    # The agent's Telethon errors: the class says it, the text is its own
    # ("User is blocked (caused by SendMediaRequest)"). Their names, no telethon here.
    for name, text in (("UserIsBlockedError", "User is blocked (caused by SendMediaRequest)"),
                       ("InputUserDeactivatedError", "The specified user was deleted")):
        error = type(name, (Exception,), {})(text)
        _assert_eq(user_unavailable_error(error), True, name)
        _assert_eq(expected_send_noise(error), True, name + " is WARN, not ERR")
    not_found = type("ValueError", (Exception,), {})("Could not find the input entity for PeerUser")
    _assert_eq(user_unavailable_error(not_found), False, "agent cannot resolve a chat: not blocked")

    # A channel the bot is no longer in: Bot API wording and the agent's Telethon classes.
    for error in ("Bad Request: bot is not a member of the channel chat",
                  "Forbidden: bot was kicked from the channel chat",
                  "Bad Request: need administrator rights in the channel chat",
                  "Could not find the input entity for PeerChannel(channel_id=1)",
                  type("ChannelPrivateError", (Exception,), {})("The channel specified is private"),
                  type("ChatWriteForbiddenError", (Exception,), {})("You can't write in this chat"),
                  type("ChatAdminRequiredError", (Exception,), {})("Chat admin privileges are required")):
        _assert_eq(channel_gone_error(error), True, "channel gone: " + str(error)[:40])
    _assert_eq(channel_gone_error(not_found), False, "agent cannot resolve a user: not a channel")
    _assert_eq(channel_gone_error("Too Many Requests: retry after 5"), False, "flood: not a channel")

    stale_edit = [
        "Bad Request: message to edit not found",
        "Bad Request: MESSAGE_ID_INVALID",
        "A request to the Telegram API was unsuccessful. Error code: 400. "
        "Description: Bad Request: MESSAGE_ID_INVALID",
        "message identifier is not specified",
    ]
    for text in stale_edit:
        _assert_eq(message_to_edit_not_found(text), True, text[:48])
        _assert_eq(user_unavailable_error(text), False, "not blocked: " + text[:32])
    _assert_eq(
        message_to_edit_not_found("Too Many Requests: retry after 3"),
        False, "flood is not a stale edit")
    gateway = ("A request to the Telegram API was unsuccessful. Error code: 502. "
               "Description: Bad Gateway")
    _assert_eq(telegram_server_error(gateway), True, "502 is a telegram server error")
    _assert_eq(expected_send_noise(gateway), True, "502 is expected noise (WARN)")
    _assert_eq(
        telegram_server_error("Error code: 400. Description: Bad Request: message text is empty"),
        False, "400 is our bug, not telegram's")
    _assert_eq(telegram_server_error("Error code: 5023"), False, "no false 5xx match")

    _assert_eq(
        expected_send_noise("Forbidden: bot was blocked by the user"),
        True, "blocked is expected noise")
    _assert_eq(
        expected_send_noise("Too Many Requests: retry after 37"),
        True, "429 is expected noise")
    _assert_eq(
        expected_send_noise("Bad Request: MESSAGE_ID_INVALID"),
        True, "stale edit is expected noise")
    _assert_eq(
        expected_send_noise(RuntimeError(
            "HTTPSConnectionPool(host='x', port=443): Max retries exceeded "
            "(Caused by ReadTimeoutError(Read timed out.))")),
        True, "cdn timeout is expected noise")
    _assert_eq(
        audio_source_gone(RuntimeError(
            "HTTPSConnectionPool(host='x', port=443): Max retries exceeded "
            "(Caused by ReadTimeoutError(Read timed out.))")),
        True, "cdn timeout is a gone enclosure")
    _assert_eq(
        expected_send_noise(RuntimeError("disk I/O error")),
        False, "unexpected stays unexpected")

    # Status message: an edit racing the sender's own delete, and the delete
    # of a message the user already removed. Both are stale, not bugs.
    race = ("A request to the Telegram API was unsuccessful. Error code: 400. "
            "Description: Bad Request: not Found")
    _assert_eq(message_to_edit_not_found(race), True, "edit racing delete is a stale edit")
    _assert_eq(user_unavailable_error(race), False, "edit race does not mark the user deleted")
    gone_delete = "Bad Request: message to delete not found"
    _assert_eq(message_to_delete_not_found(gone_delete), True, "stale delete detected")
    _assert_eq(expected_send_noise(gone_delete), True, "stale delete is expected noise")
    _assert_eq(user_unavailable_error("Bad Request: chat not found"), True, "chat not found still blocks")
    _assert_eq(message_to_edit_not_found("Bad Request: chat not found"), False,
               "chat not found is not a stale edit")

    # The enclosure URL is refused: terminal, like 404. "Try later" codes retry.
    for code in ("400", "401", "403", "404", "410", "451"):
        text = "%s Client Error: Bad Request for url: https://cdn.example/ep.mp3" % code
        _assert_eq(audio_source_gone(RuntimeError(text)), True, "enclosure %s is gone" % code)
    for code in ("408", "425", "429"):
        text = "%s Client Error: Too Many Requests for url: https://cdn.example/ep.mp3" % code
        _assert_eq(audio_source_gone(RuntimeError(text)), False, "enclosure %s retries" % code)
    _assert_eq(audio_source_gone(RuntimeError("500 Server Error: for url: https://cdn.example/ep.mp3")),
               False, "enclosure 5xx retries")
    _assert_eq(audio_source_gone("Bad Request: message text is empty"), False,
               "Telegram 400 is not an enclosure refusal")

    # URL-level refusals end the URL step for every recipient; per-chat errors do not.
    for text in ("Bad Request: failed to get HTTP URL content",
                 "Bad Request: wrong file identifier/HTTP URL specified",
                 "Request Entity Too Large"):
        _assert_eq(file_refused(text), True, "url refused: " + text[:40])
    for text in ("Too Many Requests: retry after 5", "Forbidden: bot was blocked by the user",
                 "Bad Request: not enough rights to send audio"):
        _assert_eq(file_refused(text), False, "per chat, not url: " + text[:40])

    parse = ("Bad Request: can't parse entities: Unclosed start tag \"span\" "
             "at byte offset 950")
    _assert_eq(entities_parse_error(parse), True, "unclosed tag is a parse error")
    _assert_eq(entities_parse_error("Bad Request: message is too long"), False,
               "too long is not a parse error")
    print("all error classification checks passed")


if __name__ == "__main__":
    main()
