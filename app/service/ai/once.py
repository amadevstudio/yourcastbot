# -*- coding: utf-8 -*-
"""One episode's AI for Stars, without a plan (sales path 7(a), the owner's call 2026-12-20).

Monthly plans at the moment of need sold nothing (the pack of episodes at the free week's limit: 0 of 30;
the $1 Bronze under requested episodes: 0 of 20), while ~45 chats a month without a plan tap Summary or
Transcript and hear only the plans. So that tap now offers first the thing asked for: this episode's
summary and transcript for `config.ai_once_cents` (~20 Stars), every plan's invoice still under it.

- Offered to a chat with no AI in its plan (none, or a grant), for an episode of a podcast (never a
  voice message: those are the chat's own), when what the audio is reckoned to cost (quota.transcribe_cost
  of its length, an hour when the feed has none) fits what the price brings (payout_share, ai_budget_share),
  as a plan's budget would; else the plans alone, as before.
- The button (`ONCE_ACTION` in the route `recs`, the episode's ref, the audio message, what was asked)
  sends the invoice. The pre-checkout accepts it only at today's price, for an episode the chat may see
  and has not bought (a second charge would buy nothing).
- The payment (db/ai_once.py) is no plan: no balance, no plan's rights, no referral award. Once credited,
  what was asked is queued at once as a tap of a plan would be (a status line replying to the audio);
  from then on Summary and Transcript of that episode are the chat's, whatever its plan: a request that
  failed is tapped again for nothing, and the worker does not ask the quota for the audio's measured
  length (ai_watcher.admission).
Read it by: `recs` taps with action `aio`, `payment {method: telegramStarsAi}`, rows of that service type.
Lock: python db/test_ai_once.py, python tools/botsim/test_ai_once.py (bot requirements).
"""
import config
from app.i18n.messages import get_message
from app.service.ai import quota as ai_quota

ONCE_ACTION = 'aio'
SUMMARY, TRANSCRIPT = 's', 't'


def price_stars() -> int:
    from app.service.payment.starsPaymentModule import get_stars_withdraw_rate_x1000, stars_for_balance
    return stars_for_balance(int(config.ai_once_cents), get_stars_withdraw_rate_x1000())


def fits(episode) -> bool:
    """Is one episode's AI sold for this episode: on, a podcast's, and its audio reckoned within what
    the price brings?"""
    cents = int(getattr(config, 'ai_once_cents', 0) or 0)
    if cents <= 0 or episode is None or episode.get('owner_chat') is not None:
        return False
    brings = cents / 100.0 * config.payout_share.get('telegramStarsAi', 1.0) * config.ai_budget_share
    return ai_quota.transcribe_cost(ai_quota.seconds_needed(episode)) <= brings


def button_data(ref, audio_message_id, kind) -> dict:
    """Within Telegram's 64 bytes: the action, a 16-character ref, the audio message, s or t."""
    data = {'tp': ONCE_ACTION, 'r': str(ref), 'k': kind}
    if audio_message_id:
        data['m'] = int(audio_message_id)
    return data


def offer_rows(episode, audio_message_id, kind, language_code) -> list:
    """The button that buys this episode's AI, a row of its own; [] when it is not sold for it."""
    if not fits(episode):
        return []
    try:
        stars = price_stars()
    except Exception:  # no rate: the plans alone, as before
        return []
    return [[{'text': get_message('aiOnceButton', language_code).format(stars=stars),
              'callback_data': button_data(episode['ref'], audio_message_id, kind)}]]


def offer_line(language_code) -> str:
    return get_message('aiOnceLine', language_code).format(stars=price_stars())


def bought(chat_id, ref) -> bool:
    from db import ai_once
    return ai_once.bought(chat_id, ref)


def covers(chat_id, ref) -> bool:
    """The quota's stand-in: this chat bought this episode's AI (never fails a request: False)."""
    if not ref:
        return False
    try:
        return bought(chat_id, ref)
    except Exception:
        return False


def paid_quota() -> ai_quota.Quota:
    """What the bought episode is charged: no plan's hours."""
    return ai_quota.Quota(True, 0, 0, 0, 0)
