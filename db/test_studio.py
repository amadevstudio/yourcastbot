# -*- coding: utf-8 -*-
"""Podcasts made from a link or a file (db/studio.py): a start reserves the minutes once, within the
30 days' quota, one podcast at a time per chat, as a row of its own that carries the card; another
chat's or a forged ref starts nothing; done is charged what was made, never more than reserved; failed
is charged nothing; the card makes another length after the first; Cancel drops the text of every row
that holds it; the text goes a day after it was sent; drafts expire.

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


def _start(ref, chat, minutes, limit, **kwargs):
    return studio.start(ref, chat, minutes, limit, message_id=77, **kwargs)[0]


def main():
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, 'studio.sqlite')
        ref = _draft(db)
        _assert(studio.job(ref, OTHER, database=db) is None, "another chat does not see the draft")
        _assert(_start(ref, OTHER, 5, LIMIT, database=db, now=NOW) == studio.GONE,
                "another chat's tap starts nothing")
        _assert(_start('0' * 12, CHAT, 5, LIMIT, database=db, now=NOW) == studio.GONE, "a forged ref starts nothing")
        _assert(_start(ref, CHAT, 25, LIMIT, database=db, now=NOW) == studio.QUOTA,
                "more minutes than the quota: refused, nothing reserved")
        _assert(studio.used_seconds(CHAT, NOW, db) == 0, "a refused start reserves nothing")

        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: _start(ref, CHAT, 10, LIMIT, database=db, now=NOW), range(4)))
        _assert(results.count(studio.STARTED) == 1, "four taps at once start it once")
        _assert(studio.used_seconds(CHAT, NOW, db) == 600, "the minutes are reserved at the start")

        second = _draft(db)
        _assert(_start(second, CHAT, 5, LIMIT, database=db, now=NOW) == studio.BUSY,
                "one podcast at a time per chat")
        _assert(studio.job(ref, database=db)['status'] == studio.DRAFT, "the card's draft stays a draft: its podcast is a row of its own")

        claimed = studio.claim(database=db, now=NOW)
        _assert(claimed is not None and claimed['ref'] != ref and claimed['text'] and claimed['card_message'] == 77,
                "the worker claims it with its text and the card to edit")
        _assert(studio.claim(database=db, now=NOW + 60) is None, "a leased row is not claimed twice")
        _assert(studio.claim(database=db, now=NOW + studio.LEASE_SECONDS + 1)['attempts'] == 2,
                "a lease that ran out is claimed again")
        studio.finish(claimed['id'], 9999, 0.12, database=db, now=NOW + 100)
        made_ref = claimed['ref']
        done = studio.job(made_ref, database=db)
        _assert(done['status'] == studio.DONE and done['charged'] == 600, "charged what was made, never above the reserve")
        _assert(studio.readable(ref, CHAT, db) is not None and studio.readable(ref, OTHER, db) is None,
                "the text stays for the card's summary and full text, the chat's own only")

        _assert(_start(second, CHAT, 10, LIMIT, database=db, now=NOW + 200) == studio.STARTED,
                "the next one starts once the first is done")
        _assert(studio.used_seconds(CHAT, NOW + 200, db) == 1200, "done counts as made, the new one as reserved")
        third = _draft(db)
        claimed = studio.claim(database=db, now=NOW + 300)
        _assert(studio.retry_or_fail(claimed, 0.01, database=db) is False, "a first failure goes back to the queue")
        claimed = studio.claim(database=db, now=NOW + 400)
        _assert(studio.retry_or_fail(claimed, 0.02, database=db) is True, "the second failure is final")
        failed = studio.job(claimed['ref'], database=db)
        _assert(failed['status'] == studio.FAILED and abs(failed['cost_usd'] - 0.03) < 1e-9,
                "failed: what it cost is kept")
        _assert(studio.used_seconds(CHAT, NOW + 400, db) == 600, "a failed podcast is charged nothing")
        _assert(studio.used_seconds(CHAT, NOW + studio.QUOTA_DAYS * 86400 + 101, db) == 0,
                "the minutes come back after 30 days")

        _assert(studio.cancel(third, OTHER, database=db) is False, "another chat cannot cancel the draft")
        _assert(studio.cancel(third, CHAT, database=db) is True and studio.readable(third, CHAT, db) is None,
                "cancelled: no summary or text from it")

        old = _draft(db, at=NOW - studio.DRAFT_SECONDS - 1)
        _assert(studio.cleanup(database=db, now=NOW) >= 1, "a draft older than a day expires")
        _assert(studio.job(third, database=db)['text'] is None, "a cancelled draft's text goes at the next cleanup")
        expired = studio.job(old, database=db)
        _assert(expired['status'] == studio.EXPIRED and expired['text'] is None, "expired: the text goes")
        _assert(_start(old, CHAT, 5, LIMIT, database=db, now=NOW) == studio.GONE, "an expired draft starts nothing")
        refs = [_draft(db, chat=OTHER, at=NOW + i) for i in range(studio.MAX_DRAFTS + 2)]
        live = [ref for ref in refs if studio.job(ref, database=db)['status'] == studio.DRAFT]
        _assert(live == refs[-studio.MAX_DRAFTS:] and studio.job(refs[0], database=db)['text'] is None,
                "a chat keeps its newest drafts only, the older ones lose their text")
        studio.cleanup(database=db, now=NOW + studio.FORGET_SECONDS + 500)
        forgotten = studio.job(made_ref, database=db)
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
        _assert(studio.readable(fresh, OTHER, db) is not None, "a fresh card has text")
        studio.cleanup(database=db, now=later + studio.TEXT_SECONDS)
        _assert(studio.job(fresh, database=db)['text'] is None, "a day after it was sent the text goes")
        _assert(studio.cached(digest, studio.SUMMARY, 'original', db) is not None, "the cache keeps what was made")
        studio.cleanup(database=db, now=NOW + studio.CACHE_DAYS * 86400 + studio.FORGET_SECONDS)
        _assert(studio.cached(digest, studio.SUMMARY, 'original', db) is None, "and forgets it after CACHE_DAYS")

        fresh = _draft(db)
        _start(fresh, CHAT, 5, LIMIT, database=db, now=NOW)
        attempt = studio.claim(database=db, now=NOW)
        studio.retry_or_fail(attempt, 0.01, database=db)
        attempt = studio.claim(database=db, now=NOW)
        studio.finish(attempt['id'], 60, 0.02, database=db, now=NOW)
        _assert(abs(studio.job(attempt['ref'], database=db)['cost_usd'] - 0.03) < 1e-9,
                "a successful retry keeps the total cost of both attempts")
        card = _draft(db, chat=OTHER)
        result, made = studio.start(card, OTHER, 3, LIMIT, message_id=88, database=db, now=NOW)
        _assert(result == studio.STARTED and studio.claim(database=db, now=NOW)['ref'] == made,
                "a started podcast is the worker's at once")
        studio.finish(studio.job(made, database=db)['id'], 170, 0, db, now=NOW)
        _assert(_start(made, OTHER, 6, LIMIT, database=db, now=NOW + 70) == studio.STARTED,
                "the card, carried by the podcast's row now, makes another length after the first")
        studio.finish(studio.claim(database=db, now=NOW + 70)['id'], 300, 0, db, now=NOW + 80)
        _assert(studio.cancel(made, OTHER, database=db) is True, "Cancel on the card")
        _assert(all(studio.job(r, database=db)['text'] is None for r in (card, made))
                and studio.job(card, database=db)['status'] == studio.CANCELLED
                and studio.job(made, database=db)['status'] == studio.DONE,
                "drops the text of every row that holds it; a podcast made stays done (its minutes count)")
        _assert(studio.cancel(made, OTHER, database=db) is False, "a second Cancel finds nothing")
        busy = _draft(db, chat=OTHER, at=NOW + 90)
        _, running = studio.start(busy, OTHER, 1, LIMIT * 10, message_id=89, database=db, now=NOW + 90)
        _assert(studio.cancel(running, OTHER, database=db) is False and studio.job(running, database=db)['text'],
                "the text of a podcast on its way is not dropped: the worker reads it")
    print("all studio tests passed")


if __name__ == "__main__":
    main()
