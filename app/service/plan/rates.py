# -*- coding: utf-8 -*-
"""What an AI call is reckoned to cost before it is made, USD: the plan budget's check
(app/service/ai/quota.py), Studio's voices (charged to the usage ledger at this rate) and the
worst month on the admin's pages.

The defaults are config.py's. The admin edits them on the page "Tariffs" (bot_runtime_kv
OVERRIDES_KEY, {rate: value}, only what differs from the default); every process reads the
edits within CACHE_SECONDS, as plan profiles (features.py).
Lock: python app/service/plan/test_rates.py
"""
import json
import threading
import time

import config
from db import runtime_kv
from lib.tools.logger import logger

# every rate: what it reckons
RATES = {
    'ai_transcribe_usd_hour': 'an hour of audio by Whisper',
    'ai_paid_transcribe_usd_hour': 'an hour of audio by the paid speech model, the dearest of its chain',
    'ai_call_usd': "a model call: a summary's or a question's",
    'studio_tts_usd_minute': "a minute of a Studio podcast's voices (the ledger is charged at it)",
}
OVERRIDES_KEY = 'ai_rates'
CACHE_SECONDS = 60
MAX_USD = 100.0

_cache = {'at': 0.0, 'value': {}}
_cache_lock = threading.Lock()


def defaults() -> dict:
    return {name: float(getattr(config, name)) for name in RATES}


def overrides(database=None, fresh=False) -> dict:
    """The admin's edits, {rate: value}; {} when there are none or they cannot be read."""
    with _cache_lock:
        if database is None and not fresh and time.time() - _cache['at'] < CACHE_SECONDS:
            return _cache['value']
        try:
            value = json.loads(runtime_kv.get_kv(OVERRIDES_KEY, database=database) or '{}')
            value = {k: float(v) for k, v in value.items() if k in RATES} if isinstance(value, dict) else {}
        except Exception as e:  # never a reason for a call to be reckoned at nothing
            logger.warn("ai rates:", type(e).__name__, e)
            value = {}
        if database is None:
            _cache.update(at=time.time(), value=value)
        return value


def all_rates(database=None) -> dict:
    return {**defaults(), **overrides(database)}


def get(name, database=None) -> float:
    return all_rates(database)[name]


def save(edited, database=None) -> dict:
    """The admin's rates (what equals the default is not kept; {} resets them all).
    ValueError says what is wrong: an unknown rate, not a number, not above 0 or above MAX_USD."""
    base = defaults()
    kept = {}
    for name, value in (edited or {}).items():
        if name not in RATES:
            raise ValueError('unknown rate: %s' % name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 < value <= MAX_USD:
            raise ValueError('%s: a number above 0, at most %g' % (name, MAX_USD))
        if float(value) != base[name]:
            kept[name] = float(value)
    runtime_kv.set_kv(OVERRIDES_KEY, json.dumps(kept), database=database)
    if database is None:
        with _cache_lock:
            _cache.update(at=time.time(), value=kept)
    return kept
