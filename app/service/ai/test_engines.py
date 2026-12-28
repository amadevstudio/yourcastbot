# -*- coding: utf-8 -*-
"""The prompts results are made by, and the dates that make older results old. Run: python app/service/ai/test_engines.py"""
import hashlib
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from app.service.ai import engines, summary  # noqa: E402
from app.service.studio import brief, script  # noqa: E402

# what each part's results are made by, as it was when somebody last looked at engines.CHANGED
KNOWN = {
    engines.SUMMARY: '7f7e2e874418',
    engines.STUDIO_SUMMARY: 'f11800fa5111',
    engines.STUDIO_PODCAST: '251aac27bd3d',
}


def _assert(ok, what):
    assert ok, what
    print('ok -', what)


def _print(*texts) -> str:
    return hashlib.sha256(repr(texts).encode('utf-8')).hexdigest()[:12]


def main():
    now = {
        engines.SUMMARY: _print(summary.SYSTEM, summary.KINDS, summary.PARTS, summary.WITH_MARKS, summary.WITHOUT_MARKS),
        engines.STUDIO_SUMMARY: _print(brief.SYSTEM, brief.REPO_SYSTEM),
        engines.STUDIO_PODCAST: _print(script.SYSTEM, script.REPO_SYSTEM),
    }
    for part, known in KNOWN.items():
        _assert(now[part] == known, "%s is made as before (else: are its results better now? Then set its date in "
                                    "engines.CHANGED; either way put %r here)" % (part, now[part]))
    changed = engines.CHANGED[engines.SUMMARY]
    _assert(engines.old(engines.SUMMARY, changed - 1) and not engines.old(engines.SUMMARY, changed)
            and not engines.old(engines.SUMMARY, None), "made before the change is old, made since is not")
    _assert(all(date is None or date <= time.time() for date in engines.CHANGED.values()),
            "no date is ahead: what is made now would be old at once, and made anew without end")
    kept, engines.CHANGED[engines.STUDIO_PODCAST] = engines.CHANGED[engines.STUDIO_PODCAST], None
    _assert(not engines.old(engines.STUDIO_PODCAST, 0), "a part that never changed has nothing old")
    engines.CHANGED[engines.STUDIO_PODCAST] = kept
    print('\nall engine checks passed')


if __name__ == '__main__':
    main()
