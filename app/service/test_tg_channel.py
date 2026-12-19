# -*- coding: utf-8 -*-
"""A chat connects only a channel it administers, where the bot may post, that nobody else holds.

Before 2026-12-19 `getChat` was the only check: any chat could connect another user's channel
(one the bot is an admin of) and have the bot post its feeds there.

Run: python app/service/test_tg_channel.py
"""
import os
import sqlite3
import sys
import tempfile
from types import SimpleNamespace as NS

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from app.service import tg_channel  # noqa: E402

BOT_ID = 9000
OWNER = 101
STRANGER = 202
CHANNEL = -1001234567890


class FakeApi:
    def __init__(self, chat_type='channel', members=None, bot=None, missing=False, hidden=False):
        self.user = NS(id=BOT_ID)
        self.chat_type = chat_type
        self.members = members if members is not None else {OWNER: 'creator'}
        self.bot = bot if bot is not None else NS(status='administrator', can_post_messages=True)
        self.missing = missing
        self.hidden = hidden

    def get_chat(self, raw_id):
        if self.missing:
            raise RuntimeError('Bad Request: chat not found')
        return NS(id=CHANNEL, type=self.chat_type, username='somechannel', title='Some channel')

    def get_chat_member(self, chat_id, user_id):
        assert chat_id == CHANNEL, 'members are asked by the numeric id, not by what was typed'
        if self.hidden:
            raise RuntimeError('Bad Request: member list is inaccessible')
        if user_id == BOT_ID:
            return self.bot
        return NS(status=self.members.get(user_id, 'left'))


def free(keys):
    return False


def held(keys):
    return True


def test_owner_of_the_channel_connects_it():
    status, chat = tg_channel.check(FakeApi(), OWNER, '@somechannel', free)
    assert status == tg_channel.OK and chat.id == CHANNEL
    status, _ = tg_channel.check(FakeApi(members={OWNER: 'administrator'}), OWNER, str(CHANNEL), free)
    assert status == tg_channel.OK


def test_a_stranger_does_not():
    for member in ('member', 'left', 'kicked', 'restricted'):
        status, _ = tg_channel.check(FakeApi(members={STRANGER: member}), STRANGER, '@somechannel', free)
        assert status == tg_channel.NOT_ADMIN, member


def test_only_channels():
    for chat_type in ('group', 'supergroup', 'private'):
        status, _ = tg_channel.check(FakeApi(chat_type=chat_type), OWNER, '-100', free)
        assert status == tg_channel.NOT_CHANNEL, chat_type


def test_the_bot_must_be_able_to_post():
    for bot in (NS(status='member'), NS(status='administrator', can_post_messages=False),
                NS(status='administrator')):
        status, _ = tg_channel.check(FakeApi(bot=bot), OWNER, '@somechannel', free)
        assert status == tg_channel.BOT_CANT_POST, bot


def test_not_found_and_hidden_members():
    assert tg_channel.check(FakeApi(missing=True), OWNER, '@nope', free) == (tg_channel.NOT_FOUND, None)
    status, _ = tg_channel.check(FakeApi(hidden=True), OWNER, '@somechannel', free)
    assert status == tg_channel.NOT_FOUND


def test_held_by_another_chat():
    asked = []

    def held_by_other(keys):
        asked.append(keys)
        return True
    status, _ = tg_channel.check(FakeApi(), OWNER, '@somechannel', held_by_other)
    assert status == tg_channel.HELD_BY_OTHER
    assert asked == [[str(CHANNEL), '@somechannel']], asked


def test_forwarded_channel_id():
    assert tg_channel.channel_id_from_forward(1234567890) == -1001234567890
    assert tg_channel.channel_id_from_forward(-1001234567890) == -1001234567890
    assert tg_channel.channel_id_from_forward('@x') == '@x'


def test_database_held_by_other():
    try:
        from db.sqliteAdapter import SQLighter
    except ImportError as e:  # the adapter needs the bot's requirements
        print('skip database part: %s' % e)
        return
    path = os.path.join(tempfile.mkdtemp(), 'channels.db')
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE tg_channels (id INTEGER PRIMARY KEY, user_id TEXT, tg_id TEXT, active INTEGER)')
    conn.execute("INSERT INTO tg_channels (user_id, tg_id, active) VALUES ('101', '-1001234567890', 1)")
    conn.execute("INSERT INTO tg_channels (user_id, tg_id, active) VALUES ('303', '@oldname', 1)")
    conn.commit()
    conn.close()
    db = SQLighter(path)
    try:
        assert not db.tgChannelHeldByOther(101, ['-1001234567890', '@somechannel'])
        assert db.tgChannelHeldByOther(202, ['-1001234567890'])
        assert db.tgChannelHeldByOther(202, ['-1', '@oldname'])
        assert not db.tgChannelHeldByOther(202, [])
    finally:
        db.close()


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items()) if name.startswith('test_')]
    for name, fn in tests:
        fn()
        print('ok  ' + name)


if __name__ == '__main__':
    main()
