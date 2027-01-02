# -*- coding: utf-8 -*-
"""A person blocks the bot and comes back, in botsim: marked at once by Telegram's update, still marked by an inline
query (it works for somebody who blocked the bot), live again when they let the bot back. Without the update the next
refused message marks them, and so does "can't initiate conversation" (used the bot inline only).

Needs the bot's and botsim's requirements. Run from the repo root: python tools/botsim/test_blocked.py
"""
import os
import sqlite3
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

USER = 8701


def main():
    try:
        from tools.botsim import sim
    except Exception as e:  # CI has no bot requirements
        print("skip blocked walk (%s)" % e.__class__.__name__)
        return
    sim.boot(network=False)
    try:
        import config
        from unittest.mock import patch
        from telebot.apihelper import ApiTelegramException
        from app.routes.middleware.default_middleware import get_user
        from lib.telegram.general import message_master

        def marked():
            db = sqlite3.connect(config.db_path)
            try:
                return db.execute("SELECT deleted_at FROM users WHERE telegramId = ?", (USER,)).fetchone()[0] is not None
            finally:
                db.close()

        def names(step):
            return [event[0] for event in step.analytics if event[0].startswith('bot_')]

        ann = sim.BotSim(user_id=USER, lang='en')
        ann.send('/start')
        assert not marked()

        step = ann.block()
        assert marked() and not step.new and names(step) == ['bot_blocked'], (step.analytics, step.log)
        print("ok  a block marks the chat at once, nothing is sent")
        get_user(USER, can_write=False)  # what an inline query asks for
        assert marked()
        print("ok  an inline query leaves the mark")
        step = ann.unblock()
        assert not marked() and names(step) == ['bot_unblocked'], step.analytics
        print("ok  let back: live again")

        ann.user.tg.blocked.add(USER)  # a block whose update was lost
        assert message_master.outer_sender(USER, [{'type': 'text', 'text': 'hello'}]) == []
        assert marked()
        ann.user.tg.blocked.discard(USER)
        step = ann.send('/menu')
        assert step.new and not marked()
        print("ok  without the update the refused message marks it, a message from the person brings it back")

        refused = ApiTelegramException('sendMessage', None, {
            'error_code': 403, 'description': "Forbidden: bot can't initiate conversation with a user"})
        with patch.object(message_master, 'message_master', side_effect=refused):
            assert message_master.outer_sender(USER, [{'type': 'text', 'text': 'hello'}]) == []
        assert marked()
        print("ok  a person who never started the bot is not written to again")
    finally:
        sim.shutdown()


if __name__ == '__main__':
    main()
