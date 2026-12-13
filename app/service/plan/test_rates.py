# -*- coding: utf-8 -*-
"""What an AI call is reckoned to cost (rates.py): config's defaults, the admin's edits over them,
checked, and every reader asking the module (the budget's check, Studio's voices).

Temporary file DB only. Run from the repo root:
python app/service/plan/test_rates.py
"""
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import config  # noqa: E402
from app.service.plan import rates  # noqa: E402


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print('ok  %s' % label)


def test_edits(path):
    _assert(rates.all_rates(path) == {name: float(getattr(config, name)) for name in rates.RATES},
            "no edits: config's rates")
    kept = rates.save({'ai_paid_transcribe_usd_hour': 0.3, 'ai_call_usd': config.ai_call_usd}, path)
    _assert(kept == {'ai_paid_transcribe_usd_hour': 0.3}, 'a rate equal to the default is not kept')
    _assert(rates.get('ai_paid_transcribe_usd_hour', path) == 0.3, 'the edit is read')
    _assert(rates.get('ai_call_usd', path) == config.ai_call_usd, 'the rest stay the defaults')
    for bad in ({'nope': 1}, {'ai_call_usd': 0}, {'ai_call_usd': -1}, {'ai_call_usd': True},
                {'ai_call_usd': '0.1'}, {'ai_call_usd': 1000}):
        try:
            rates.save(bad, path)
        except ValueError:
            continue
        raise AssertionError('refused: %r' % bad)
    print('ok  unknown, zero, negative, boolean, text and huge rates are refused')
    _assert(rates.get('ai_paid_transcribe_usd_hour', path) == 0.3, 'a refused save changes nothing')
    rates.save({}, path)
    _assert(rates.overrides(path) == {}, '{} resets every rate')


def test_readers():
    from app.service.ai import quota
    saved = dict(rates._cache)
    try:
        rates._cache.update(at=10 ** 12, value={'ai_paid_transcribe_usd_hour': 1.0, 'ai_call_usd': 0.5})
        _assert(abs(quota.transcribe_cost(3600, paid_model=True) - 1.5) < 1e-9,
                "the budget's check reckons the paid model at the admin's rate")
        _assert(abs(quota.transcribe_cost(3600) - (config.ai_transcribe_usd_hour + 0.5)) < 1e-9,
                "Whisper at config's, the call at the admin's")
    finally:
        rates._cache.clear()
        rates._cache.update(saved)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        test_edits(os.path.join(tmp, 'kv.db'))
    test_readers()
    print('all rates tests passed')
