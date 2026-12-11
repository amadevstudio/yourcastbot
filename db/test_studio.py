# -*- coding: utf-8 -*-
"""Podcasts made from a link or a file (db/studio.py): a start reserves the minutes once, within the
30 days' quota, one podcast at a time per chat; another chat's or a forged ref starts nothing; done is
charged what was made, never more than reserved; failed is charged nothing; the text goes when a row
ends; drafts expire.

Run from the repo root: python db/test_studio.py
"""
import concurrent.futures
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from db import studio  # noqa: E402

CHAT, OTHER = 7301, 7302
NOW = 1_800_000_000.0
LIMIT = 20 * 60


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _draft(db, chat=CHAT, at=NOW):
    return studio.create_draft(chat, 'file', 'notes.pdf', 'Notes', 'word ' * 500, database=db, now=at)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, 'studio.sqlite')
        ref = _draft(db)
        _assert(studio.job(ref, OTHER, database=db) is None, "another chat does not see the draft")
        _assert(studio.start(ref, OTHER, 5, LIMIT, database=db, now=NOW) == studio.GONE,
                "another chat's tap starts nothing")
        _assert(studio.start('0' * 12, CHAT, 5, LIMIT, database=db, now=NOW) == studio.GONE, "a forged ref starts nothing")
        _assert(studio.start(ref, CHAT, 25, LIMIT, database=db, now=NOW) == studio.QUOTA,
                "more minutes than the quota: refused, nothing reserved")
        _assert(studio.used_seconds(CHAT, NOW, db) == 0, "a refused start reserves nothing")

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: studio.start(ref, CHAT, 10, LIMIT, database=db, now=NOW), range(4)))
        _assert(results.count(studio.STARTED) == 1, "four taps at once start it once")
        _assert(studio.used_seconds(CHAT, NOW, db) == 600, "the minutes are reserved at the start")

        second = _draft(db)
        _assert(studio.start(second, CHAT, 5, LIMIT, database=db, now=NOW) == studio.BUSY,
                "one podcast at a time per chat")
        _assert(studio.cancel(ref, CHAT, database=db) is False, "a started podcast is no draft to cancel")

        claimed = studio.claim(database=db, now=NOW)
        _assert(claimed is not None and claimed['ref'] == ref and claimed['text'], "the worker claims it with its text")
        _assert(studio.claim(database=db, now=NOW + 60) is None, "a leased row is not claimed twice")
        _assert(studio.claim(database=db, now=NOW + studio.LEASE_SECONDS + 1)['attempts'] == 2,
                "a lease that ran out is claimed again")
        studio.finish(claimed['id'], 9999, 0.12, database=db, now=NOW + 100)
        done = studio.job(ref, database=db)
        _assert(done['status'] == studio.DONE and done['charged'] == 600, "charged what was made, never above the reserve")
        _assert(studio.readable(ref, CHAT, db) is not None and studio.readable(ref, OTHER, db) is None,
                "the text stays for the card's summary and full text, the chat's own only")

        _assert(studio.start(second, CHAT, 10, LIMIT, database=db, now=NOW + 200) == studio.STARTED,
                "the next one starts once the first is done")
        _assert(studio.used_seconds(CHAT, NOW + 200, db) == 1200, "done counts as made, the new one as reserved")
        third = _draft(db)
        claimed = studio.claim(database=db, now=NOW + 300)
        _assert(studio.retry_or_fail(claimed, 0.01, database=db) is False, "a first failure goes back to the queue")
        claimed = studio.claim(database=db, now=NOW + 400)
        _assert(studio.retry_or_fail(claimed, 0.02, database=db) is True, "the second failure is final")
        failed = studio.job(second, database=db)
        _assert(failed['status'] == studio.FAILED and abs(failed['cost_usd'] - 0.03) < 1e-9,
                "failed: what it cost is kept")
        _assert(studio.used_seconds(CHAT, NOW + 400, db) == 600, "a failed podcast is charged nothing")
        _assert(studio.used_seconds(CHAT, NOW + studio.QUOTA_DAYS * 86400 + 101, db) == 0,
                "the minutes come back after 30 days")

        _assert(studio.cancel(third, OTHER, database=db) is False, "another chat cannot cancel the draft")
        _assert(studio.cancel(third, CHAT, database=db) is True and studio.readable(third, CHAT, db) is None,
                "cancelled: no summary or text from it")

        old = _draft(db, at=NOW - studio.DRAFT_SECONDS - 1)
        _assert(studio.cleanup(database=db, now=NOW) == 1, "a draft older than a day expires")
        _assert(studio.job(third, database=db)['text'] is None, "a cancelled draft's text goes at the next cleanup")
        expired = studio.job(old, database=db)
        _assert(expired['status'] == studio.EXPIRED and expired['text'] is None, "expired: the text goes")
        _assert(studio.start(old, CHAT, 5, LIMIT, database=db, now=NOW) == studio.GONE, "an expired draft starts nothing")
        refs = [_draft(db, chat=OTHER, at=NOW + i) for i in range(studio.MAX_DRAFTS + 2)]
        live = [ref for ref in refs if studio.job(ref, database=db)['status'] == studio.DRAFT]
        _assert(live == refs[-studio.MAX_DRAFTS:] and studio.job(refs[0], database=db)['text'] is None,
                "a chat keeps its newest drafts only, the older ones lose their text")
        studio.cleanup(database=db, now=NOW + studio.FORGET_SECONDS + 500)
        forgotten = studio.job(ref, database=db)
        _assert(forgotten['title'] == '' and forgotten['origin'] == 'file' and forgotten['charged'] == 600,
                "a week after it ended the title and the file name are forgotten, the numbers stay")
        digest = studio.job(refs[-1], database=db)['text_hash']
        _assert(digest == studio.text_hash('word ' * 500) and studio.job(refs[-2], database=db)['text_hash'] == digest,
                "the same text has the same hash, whoever sent it")
        studio.remember(digest, studio.SUMMARY, 'original', 'In short: words.', 0.002, database=db, now=NOW)
        _assert(studio.cached(digest, studio.SUMMARY, 'original', db) == 'In short: words.'
                and studio.cached(digest, studio.SUMMARY, 'ru', db) is None, "a summary is cached per language")
        fresh = _draft(db, chat=OTHER, at=NOW + studio.FORGET_SECONDS + 600)
        later = NOW + studio.FORGET_SECONDS + 700
        _assert(studio.served(fresh, OTHER, db, now=later) and studio.used_seconds(OTHER, later, db) == 0
                and studio.served(fresh, OTHER, db, now=later) is False, "a podcast from the cache: done once, no minutes")
        _assert(studio.readable(fresh, OTHER, db) is not None, "its text still serves the card")
        studio.cleanup(database=db, now=later + studio.TEXT_SECONDS)
        _assert(studio.job(fresh, database=db)['text'] is None, "a day after it was sent the text goes")
        _assert(studio.cached(digest, studio.SUMMARY, 'original', db) is not None, "the cache keeps what was made")
        studio.cleanup(database=db, now=NOW + studio.CACHE_DAYS * 86400 + studio.FORGET_SECONDS)
        _assert(studio.cached(digest, studio.SUMMARY, 'original', db) is None, "and forgets it after CACHE_DAYS")

        fresh = _draft(db)
        studio.start(fresh, CHAT, 5, LIMIT, database=db, now=NOW)
        attempt = studio.claim(database=db, now=NOW)
        studio.retry_or_fail(attempt, 0.01, database=db)
        attempt = studio.claim(database=db, now=NOW)
        studio.finish(attempt['id'], 60, 0.02, database=db, now=NOW)
        _assert(abs(studio.job(fresh, database=db)['cost_usd'] - 0.03) < 1e-9,
                "a successful retry keeps the total cost of both attempts")
    print("all studio tests passed")


if __name__ == "__main__":
    main()
