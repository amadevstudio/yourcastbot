# -*- coding: utf-8 -*-
"""The rules of "For you" over a real database: new on top, seen below, nothing twice (feed.py, catalogue.py,
db/recommendations.py, app/jobs/recommendations.py).

Run from the repo root: python app/service/recommend/test_feed.py
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, _ROOT)
import config  # noqa: E402
from app.jobs import recommendations as job  # noqa: E402
from app.service import recommend  # noqa: E402
from app.service.recommend import catalogue, feed  # noqa: E402
from db import episodes, recommendations as storage  # noqa: E402
from db.connection import connect_sqlite  # noqa: E402
from db.migrate import migrate  # noqa: E402

DAY = feed.DAY
MONDAY = 1_800_000_000 - 1_800_000_000 % DAY + 9 * 3600  # nine in the morning
ANN = 501
ME = storage.chat(ANN)
SHOWS = 40  # 1..40 of the catalog; 41 by a bare RSS link; 42 dead; 43 in Persian
RSS, DEAD, PERSIAN = 41, 42, 43


class FeedTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, 'test.sqlite')
        c = connect_sqlite(self.db)
        with open(os.path.join(_ROOT, 'tools', 'botsim', 'schema.sql'), encoding='utf-8') as schema:
            c.executescript(schema.read())
        c.commit()
        c.close()
        migrate(self.db)
        fresh, dead = datetime.utcnow().isoformat(), (datetime.utcnow() - timedelta(days=200)).isoformat()
        c = connect_sqlite(self.db)
        with c:
            c.executemany('INSERT INTO genres (id, name) VALUES (?,?)', ((n, 'Genre %d' % n) for n in range(1, 9)))
            for show in range(1, SHOWS + 4):
                c.execute('INSERT INTO channels (id, itunes_id, name, last_date) VALUES (?,?,?,?)',
                          (show, None if show == RSS else 1000 + show, 'پادکست' if show == PERSIAN else 'Show %d' % show,
                           dead if show == DEAD else fresh))
                c.execute('INSERT INTO genre_to_podcast (podcast_id, genre_id) VALUES (?,?)', (show, show % 8 + 1))
            for person in range(600, 640):  # everybody follows show 1 and a few others
                c.execute("INSERT INTO users (telegramId, lang) VALUES (?, 'en')", (person,))
                for show in {1, RSS, DEAD, PERSIAN, person % SHOWS + 1, person * 3 % SHOWS + 1}:
                    self._follow(c, person, show)
            c.execute("INSERT INTO users (telegramId, lang) VALUES (?, 'en')", (ANN,))
            self._follow(c, ANN, 1)
        c.close()
        for show in range(1, SHOWS + 4):
            episodes.remember('Newest of %d' % show, 'Show %d' % show, {'tp': 'rec', 'id': show, 'dh_n': 'h%d_1' % show},
                              self.db, channel_id=show, latest_cursor='c')
        catalogue.forget()
        with patch.object(config, 'recommendations', 'off'):
            job.night(self.db, MONDAY)

    def tearDown(self):
        catalogue.forget()
        self.tmp.cleanup()

    @staticmethod
    def _follow(c, person, show):
        c.execute('INSERT INTO user_channel_cs (user_telegram_id, channel_id, notify) VALUES (?,?,1)', (person, show))

    def follow(self, show):
        c = connect_sqlite(self.db)
        with c:
            self._follow(c, ANN, show)
        c.close()

    def look(self, now):
        """The person opens the list and sees all of it."""
        found = feed.look(ME, 'en-US', now, self.db)
        feed.seen(ME, [card.show_id for card in found.new], now, self.db)
        return [card.show_id for card in found.new], [card.show_id for card in found.seen]

    def test_new_on_top_and_what_was_seen_below(self):
        monday, earlier = self.look(MONDAY)
        self.assertEqual((len(monday), earlier), (feed.FIRST, []))
        self.assertEqual(self.look(MONDAY + 3600), (monday, []), "the same day it stays where it is")
        tuesday, earlier = self.look(MONDAY + DAY)
        self.assertEqual(len(tuesday), feed.DAILY)
        self.assertEqual(sorted(earlier), sorted(monday))
        self.assertFalse(set(tuesday) & set(monday), "nothing comes twice")

    def test_picked_ones_land_right_under_the_new(self):
        before, _ = self.look(MONDAY)
        self.assertEqual(feed.pick_more(ME, 'en', MONDAY + 60, self.db), feed.MORE)
        after, _ = self.look(MONDAY + 61)
        self.assertEqual(after[:len(before)], before, "nothing on the screen jumps")
        self.assertEqual(len(after), feed.FIRST + feed.MORE)

    def test_a_week_away_is_three_new_ones_not_twenty(self):
        self.look(MONDAY)
        for day in range(1, 8):
            feed.prepare(ME, 'en', MONDAY + day * DAY, self.db)
        self.assertEqual(feed.unseen(ME, self.db), feed.DAILY)

    def test_followed_and_hidden_leave_at_once_and_hidden_never_returns(self):
        first, second, *_ = self.look(MONDAY)[0]
        self.follow(first)
        feed.hide(ME, second, self.db)
        left, _ = self.look(MONDAY + 60)
        self.assertFalse({first, second} & set(left))
        for day in (1, 200, 400):
            feed.prune(self.db, MONDAY + day * DAY)
            while feed.pick_more(ME, 'en', MONDAY + day * DAY, self.db):
                pass
            self.assertNotIn(second, sum(self.look(MONDAY + day * DAY), []))

    def test_two_weeks_seen_then_it_rests_and_may_come_again(self):
        old, _ = self.look(MONDAY)
        self.assertTrue(set(old) <= set(self.look(MONDAY + 14 * DAY)[1]))
        self.assertFalse(set(old) & set(sum(self.look(MONDAY + 16 * DAY), [])))
        feed.prune(self.db, MONDAY + 100 * DAY)
        self.assertTrue(set(old) <= {row['show_id'] for row in storage.rows_of(ME, self.db)}, "resting: not advised again")
        feed.prune(self.db, MONDAY + 106 * DAY)
        self.assertFalse(set(old) & {row['show_id'] for row in storage.rows_of(ME, self.db)})

    def test_the_good_ones_come_to_an_end(self):
        self.look(MONDAY)
        while feed.pick_more(ME, 'en', MONDAY, self.db):
            pass
        advised = {row['show_id'] for row in storage.rows_of(ME, self.db)}
        self.assertFalse(advised & {1, RSS, DEAD, PERSIAN}, "not one's own, a private feed, a dead or unreadable one")
        self.assertEqual(feed.pick_more(ME, 'en', MONDAY, self.db), 0)

    def test_similar_is_about_one_show(self):
        alike = feed.similar(2, ME, 'en', self.db)
        self.assertTrue(alike and len(alike) <= feed.SIMILAR)
        self.assertFalse({card.show_id for card in alike} & {1, 2, RSS, DEAD, PERSIAN})
        self.assertTrue(all(card.because == 'Show 2' and card.title for card in alike))
        feed.hide(ME, alike[0].show_id, self.db)
        self.assertNotIn(alike[0].show_id, [card.show_id for card in feed.similar(2, ME, 'en', self.db)])

    def test_a_show_that_leaves_takes_its_advice_and_is_not_named(self):
        shown, _ = self.look(MONDAY)
        c = connect_sqlite(self.db)
        with c:
            c.execute('DELETE FROM channels WHERE id IN (1, ?)', (shown[0],))
        c.close()
        found = feed.look(ME, 'en', MONDAY + 60, self.db)
        self.assertEqual([card.show_id for card in found.new], shown[1:])
        self.assertTrue(all(card.because != 'Show 1' and card.reason in ('', 'popular') for card in found.new))

    def test_a_taste_of_a_show_we_no_longer_have(self):
        """2026-12-25, on a copy of production's data: an episode taken once, its show gone since, broke the whole list."""
        c = connect_sqlite(self.db)
        with c:
            c.execute('INSERT INTO genre_to_podcast (podcast_id, genre_id) VALUES (777, 3)')  # left behind by an old show
            c.execute('DELETE FROM user_channel_cs WHERE user_telegram_id=?', (ANN,))
            self._follow(c, ANN, 777)
        c.close()
        catalogue.forget()
        found = feed.look(ME, 'en', MONDAY, self.db).new
        self.assertEqual(len(found), feed.FIRST)
        self.assertTrue(all(card.because is None for card in found))

    def _audience(self, show, language, count):
        c = connect_sqlite(self.db)
        with c:
            for person in range(count):
                c.execute('INSERT INTO users (telegramId, lang) VALUES (?,?)', (70000 + 100 * show + person, language))
                self._follow(c, 70000 + 100 * show + person, show)
        c.close()
        catalogue.forget()

    def test_popular_is_not_called_personal(self):
        self.assertTrue(feed.look(ME, 'en', MONDAY, self.db).personal)
        self.assertFalse(feed.look(storage.chat(777), 'en', MONDAY, self.db).personal, "follows nothing: popular ones, and it is said")
        self.assertFalse(feed.look(storage.chat(778), 'uz', MONDAY, self.db).personal)
        self.assertEqual(len(feed.look(storage.chat(778), 'uz', MONDAY, self.db).new), feed.FIRST, "a language nobody speaks here")

    def test_a_person_deleted_for_good_leaves_nothing(self):
        from db.sqliteAdapter import SQLighter
        feed.look(ME, 'en', MONDAY, self.db)
        db = SQLighter(self.db)
        try:
            db.delete_user_tg(ANN, hard=True)
        finally:
            db.close()
        self.assertEqual(storage.rows_of(ME, self.db), [])

    def test_a_show_of_another_language_is_for_who_follows_that_language(self):
        self._audience(30, 'de', 50)  # loved by Germans, and followed by a few with Telegram in English
        self._audience(31, 'de', 50)
        said = [row.show_id for row in feed.look(ME, 'en', MONDAY, self.db).new]
        self.assertFalse({30, 31} & set(said))
        self.follow(30)
        while feed.pick_more(ME, 'en', MONDAY, self.db):
            pass
        self.assertIn(31, [row['show_id'] for row in storage.rows_of(ME, self.db)])

    def test_a_delicate_show_is_for_who_follows_one(self):
        c = connect_sqlite(self.db)
        with c:
            c.execute("INSERT INTO genres (id, name) VALUES (99, 'Sexuality')")
            c.executemany('INSERT INTO genre_to_podcast (podcast_id, genre_id) VALUES (?, 99)', ((30,), (31,)))
        c.close()
        self._audience(30, 'en', 50)
        self._audience(31, 'en', 50)
        self.assertFalse({30, 31} & {row.show_id for row in feed.look(ME, 'en', MONDAY, self.db).new})
        self.follow(30)
        feed.pick_more(ME, 'en', MONDAY, self.db)
        self.assertIn(31, [row['show_id'] for row in storage.rows_of(ME, self.db)])

    def test_a_show_gone_since_the_shelf_was_read(self):
        catalogue.shelf(self.db)  # kept for an hour
        c = connect_sqlite(self.db)
        with c:
            c.execute('DELETE FROM channels WHERE id BETWEEN 2 AND 20')
        c.close()
        found = feed.look(ME, 'en', MONDAY, self.db).new
        self.assertTrue(found and all(card.show_id > 20 or card.show_id == 1 for card in found))
        storage.add(ME, [(5, 'popular', None)], 'mix1', MONDAY, self.db)  # chosen, then gone before it was kept
        self.assertNotIn(5, [row['show_id'] for row in storage.rows_of(ME, self.db)])

    def test_two_requests_at_once_add_once(self):
        import threading
        looks = [threading.Thread(target=feed.look, args=(ME, 'en', MONDAY, self.db)) for _ in range(4)]
        [one.start() for one in looks]
        [one.join() for one in looks]
        self.assertEqual(len(storage.rows_of(ME, self.db)), feed.FIRST)

    def test_a_person_of_the_web_app_without_a_chat(self):
        c = connect_sqlite(self.db)
        with c:
            c.execute("INSERT INTO web_subs (account_id, show_key, created_at) VALUES (7, 'i1002', 0)")
        c.close()
        person = storage.account(7)
        self.assertEqual(storage.followed_by(person, self.db), {2})
        self.assertNotIn(2, [card.show_id for card in feed.look(person, 'en', MONDAY, self.db).new])

    def test_the_night_prepares_who_is_here_and_only_whom_it_is_open_to(self):
        c = connect_sqlite(self.db)
        with c:
            c.executemany('INSERT INTO user_activity (user_telegram_id, at) VALUES (?, ?)', ((ANN, 4e9), (600, 4e9), (601, 1)))
        c.close()
        with patch.object(config, 'recommendations', 'creator'), patch.object(config, 'creatorId', ANN):
            self.assertEqual(job.night(self.db, MONDAY)['people'], 1)
            self.assertTrue(recommend.opened(ANN) and not recommend.opened(600))
        with patch.object(config, 'recommendations', 'all'):
            self.assertEqual(job.night(self.db, MONDAY)['people'], 2)
        self.assertEqual(feed.unseen(storage.chat(601), self.db), 0)

    def test_when_the_night_is(self):
        night = MONDAY - 9 * 3600 + 3 * 3600 + 20 * 60  # 03:20 UTC
        self.assertTrue(job.due(None, MONDAY), "never counted: at once")
        self.assertTrue(job.due(night - DAY, night))
        self.assertTrue(job.due(night - 10 * 3600, night), "counted in the evening by a first start: the night is still a night")
        self.assertFalse(job.due(night, night + 600))
        self.assertFalse(job.due(night - DAY, night - 20 * 60), "at 03:00 the tariffs tick")
        self.assertTrue(job.due(night, night + 2 * DAY + 5 * 3600), "a server that slept through it")


if __name__ == '__main__':
    unittest.main()
