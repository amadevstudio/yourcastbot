# -*- coding: utf-8 -*-
"""Episodes live as long as somebody uses them; what belongs to an episode or a show leaves with it (db/episodes.py,
db/tg_files.py, db/migrations/00027).

Run from the repo root: python db/test_episodes.py
"""
import importlib.util
import os
import sys
import tempfile
import time
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
from db import episodes, listening, tg_files  # noqa: E402
from db.connection import connect_sqlite  # noqa: E402

DAY = 86400


def button(show, episode_hash):
    return {'tp': 'rec', 'id': show, 'dh_n': episode_hash + '_1'}


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, 'test.sqlite')
        self.run_sql('CREATE TABLE channels(id INTEGER PRIMARY KEY AUTOINCREMENT UNIQUE, name TEXT)',
                     "INSERT INTO channels VALUES (17,'One'),(18,'Two')")

    def tearDown(self):
        self.tmp.cleanup()

    def run_sql(self, *statements):
        c = connect_sqlite(self.db)
        with c:
            for sql in statements:
                c.execute(sql)
        c.close()

    def rows(self, sql):
        c = connect_sqlite(self.db)
        try:
            return [tuple(row) for row in c.execute(sql)]
        finally:
            c.close()


class EpisodesTest(Case):
    def test_seen_again_is_the_same_row_and_keeps_what_it_knew(self):
        first = episodes.remember('Old title', 'One', button(17, 'aaa'), self.db, channel_id=17, seconds=60, audio='https://a/1.mp3')
        self.assertEqual(first, episodes.remember('New title', 'One', button(17, 'aaa'), self.db, image='https://a/1.jpg'))
        self.assertEqual(self.rows('SELECT title, channel_id, seconds, audio, image FROM episodes'),
                         [('New title', 17, 60, 'https://a/1.mp3', 'https://a/1.jpg')])

    def test_an_episode_of_a_show_that_is_not_ours_has_no_show(self):
        episodes.remember('Found by search', 'Far', {'tp': 'rec', 'iid': '99', 'dh_n': 'bbb_1'}, self.db, channel_id=404)
        self.assertEqual(self.rows('SELECT source, channel_id FROM episodes'), [('itunes:99', None)])

    def test_the_days_count_from_the_last_use(self):
        old = episodes.remember('Old', 'One', button(17, 'old'), self.db, channel_id=17)
        self.run_sql('UPDATE episodes SET seen_at=%f' % (time.time() - 89 * DAY))
        listening.prune(self.db)
        episodes.remember('Old', 'One', button(17, 'old'), self.db)  # an old episode somebody opened: 90 days more
        listening.prune(self.db, now=time.time() + 89 * DAY)
        self.assertEqual(self.rows('SELECT id FROM episodes'), [(old,)])
        listening.prune(self.db, now=time.time() + 91 * DAY)
        self.assertEqual(self.rows('SELECT id FROM episodes'), [])

    def test_the_newest_of_a_show_stays_whatever_its_age(self):
        newest = episodes.remember('Newest', 'One', button(17, 'new'), self.db, channel_id=17, latest_cursor='c')
        episodes.remember('Other', 'One', button(17, 'oth'), self.db, channel_id=17)
        listening.prune(self.db, now=time.time() + 400 * DAY)
        self.assertEqual(self.rows('SELECT id FROM episodes'), [(newest,)])

    def test_a_show_takes_its_own_along_and_nobody_elses(self):
        for show in (17, 18):
            episode = episodes.remember('E', 'S', button(show, 'aaa'), self.db, channel_id=show, latest_cursor='c')
            listening.flag_digest([101], show, 'c', self.db)
            tg_files.keep('audio', 'https://a/%d.mp3' % show, 'AUDIO%d' % show, episode_id=episode, database=self.db)
            tg_files.keep('img', 'https://a/%d.jpg' % show, 'COVER%d' % show, channel_id=show, database=self.db)
        self.run_sql('DELETE FROM channels WHERE id=17')
        self.assertEqual(self.rows('SELECT channel_id FROM episodes'), [(18,)])
        self.assertEqual(self.rows('SELECT channel_id FROM channel_episode'), [(18,)])
        self.assertEqual(self.rows('SELECT channel_id FROM digest_episodes'), [(18,)])
        self.assertEqual(self.rows('SELECT file_id FROM tg_files ORDER BY file_id'), [('AUDIO18',), ('COVER18',)])


class TelegramFilesTest(Case):
    def test_a_file_is_found_by_its_address_until_its_days_are_over(self):
        tg_files.keep('audio', 'https://a/1.mp3', 'F1', database=self.db)
        self.assertEqual(tg_files.get('audio', 'https://a/1.mp3', self.db), 'F1')
        self.assertIsNone(tg_files.get('img', 'https://a/1.mp3', self.db))
        self.assertIsNone(tg_files.get('audio', 'https://a/1.mp3', self.db, now=time.time() + 91 * DAY))

    def test_a_new_file_of_the_address_keeps_the_owner(self):
        episode = episodes.remember('E', 'S', button(17, 'aaa'), self.db, channel_id=17)
        tg_files.keep('audio', 'https://a/1.mp3', 'F1', episode_id=episode, database=self.db)
        tg_files.keep('audio', 'https://a/1.mp3', 'F2', database=self.db)
        self.assertEqual(self.rows('SELECT file_id, episode_id FROM tg_files'), [('F2', episode)])

    def test_a_show_has_one_cover(self):
        tg_files.keep('img', 'https://a/old.jpg', 'OLD', database=self.db)
        tg_files.cover_of(17, 'https://a/old.jpg', self.db)
        tg_files.keep('img', 'https://a/new.jpg', 'NEW', database=self.db)
        tg_files.cover_of(17, 'https://a/new.jpg', self.db)
        self.assertEqual(self.rows('SELECT file_id, channel_id FROM tg_files'), [('NEW', 17)])


class MigrationTest(Case):
    """What production had on 2026-12-25, moved."""

    def test_rows_move_with_their_ids_and_orphans_stay_behind(self):
        now = time.time()
        self.run_sql(
            'CREATE TABLE listening_episodes (id INTEGER PRIMARY KEY, source TEXT NOT NULL, episode_hash TEXT NOT NULL, '
            'title TEXT NOT NULL, show_name TEXT NOT NULL, callback_json TEXT NOT NULL, seen_at REAL NOT NULL, UNIQUE(source,episode_hash))',
            'CREATE TABLE channel_episode (channel_id INTEGER PRIMARY KEY, episode_id INTEGER NOT NULL, episode_cursor TEXT NOT NULL)',
            'CREATE TABLE digest_episodes (user_telegram_id INTEGER NOT NULL, channel_id INTEGER NOT NULL, episode_id INTEGER NOT NULL, '
            'revision TEXT NOT NULL, created_at REAL NOT NULL, PRIMARY KEY(user_telegram_id,channel_id))',
            'CREATE TABLE telegram_cache (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires_at REAL NOT NULL)',
            "INSERT INTO listening_episodes VALUES (5,'id:17','aaa','A','One','{}',%f),(6,'id:404','bbb','B','Gone','{}',%f)" % (now, now),
            "INSERT INTO channel_episode VALUES (17,5,'c'),(404,6,'c')",
            "INSERT INTO digest_episodes VALUES (101,17,5,'r',%f),(101,404,6,'r',%f)" % (now, now),
            "INSERT INTO telegram_cache VALUES ('audio:https://a/1.mp3','\"F1\"',%f),('img:https://a/x.jpg','\"OLD\"',%f),"
            "('strCache:q','[1]',%f)" % (now + DAY, now - DAY, now + DAY))
        path = os.path.join(_ROOT, 'db', 'migrations', '00027_episodes_and_tg_files.py')
        spec = importlib.util.spec_from_file_location('m27', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        c = connect_sqlite(self.db)
        c.execute('BEGIN IMMEDIATE')
        module.upgrade(c)
        c.commit()
        self.assertEqual(c.execute('PRAGMA foreign_key_check').fetchall(), [])
        c.close()
        self.assertEqual(self.rows('SELECT id, channel_id FROM episodes ORDER BY id'), [(5, 17), (6, None)])
        self.assertEqual(self.rows('SELECT channel_id, episode_id FROM channel_episode'), [(17, 5)])
        self.assertEqual(self.rows('SELECT channel_id, episode_id FROM digest_episodes'), [(17, 5)])
        self.assertEqual(self.rows('SELECT kind, link, file_id FROM tg_files'), [('audio', 'https://a/1.mp3', 'F1')])
        self.assertEqual(self.rows('SELECT key FROM telegram_cache'), [('strCache:q',)])
        self.assertEqual(self.rows("SELECT name FROM sqlite_master WHERE name LIKE 'old_%' OR name='listening_episodes'"), [])
        listening.connect(self.db).close()  # the code's own idea of the tables agrees with the migration's


if __name__ == '__main__':
    unittest.main()
