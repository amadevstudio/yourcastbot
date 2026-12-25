# -*- coding: utf-8 -*-
"""The web process gives up root before it answers anyone: it is the one part of the bot open to the whole world, and
it parses whatever feeds hold. The other roles still run as root, so nothing root reads as code may be written here.

`enter()`, once, after every import and before the port: the user USER (made by the deploy), no other groups, no way
back (no_new_privs). It may
- read the code, not constants.py nor its compiled copy: what it needs of them is in memory already;
- read and write the database, by the group of its files alone. Their folder is code too (db/*.py): it may pass
  through it, never write in it. SQLite needs to make -wal and -shm there when nobody has the database open, so one
  connection opened as root stays open for the life of the process: they are always there;
  Nor may it list that folder, and Python finds a module by listing: every module of db/ is imported before, or a
  handler that imports one later answers 500 (/api/me/ai did, 2026-12-23);
- write in web_data/, its own folder, where root never reads: its copies of feeds.
Its log lines go to stdout (the supervisor's out.log): a log folder it could write would let it point a log's name at
a file of root's.
Not as root (a developer's machine, the tests): nothing happens.
Lock: python app/web/test_sandbox.py (as root)
"""
import ctypes
import importlib
import os
import pkgutil
import pwd

import config
import db
from app.service.podcast import feed_cache
from db.connection import connect_sqlite
from lib.tools.logger import Logger, logger

USER = 'yourcast-web'
PR_SET_NO_NEW_PRIVS = 38
_kept = []  # the connection opened as root


def share_database(database, group):
    """The database's files for this group; its folder to pass through only."""
    os.chown(os.path.dirname(database), -1, group)
    os.chmod(os.path.dirname(database), 0o710)
    for path in (database, database + '-wal', database + '-shm'):
        if os.path.exists(path):  # SQLite gives new ones the owner, group and mode of the database
            os.chown(path, -1, group)
            os.chmod(path, 0o660)


def import_database_code():
    for module in pkgutil.iter_modules(db.__path__):
        if not module.name.startswith('test_'):
            importlib.import_module('db.' + module.name)


def enter(user=USER) -> bool:
    """True when the process is the user's now. Raises when it was root and could not stop being it: the web never
    runs as root."""
    if os.geteuid() != 0:
        return False
    try:
        account = pwd.getpwnam(user)
    except KeyError:
        raise SystemExit('web: no user %s (the deploy makes it: docs/web-app.md)' % user)

    own = os.path.join(config.work_dir, 'web_data')
    os.makedirs(own, exist_ok=True)
    os.chown(own, account.pw_uid, account.pw_gid)
    os.chmod(own, 0o700)
    share_database(config.db_path, account.pw_gid)
    connection = connect_sqlite(config.db_path)
    connection.execute('SELECT COUNT(*) FROM sqlite_master').fetchone()  # opens -wal and -shm
    _kept.append(connection)
    share_database(config.db_path, account.pw_gid)

    feed_cache.use(own)
    Logger.to_files = False
    import_database_code()

    os.setgroups([])
    os.setresgid(account.pw_gid, account.pw_gid, account.pw_gid)
    os.setresuid(account.pw_uid, account.pw_uid, account.pw_uid)
    os.environ['HOME'] = own
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise SystemExit('web: no_new_privs refused')
    if os.getuid() == 0 or os.geteuid() == 0 or 0 in os.getgroups():
        raise SystemExit('web: still root')
    logger.log('web runs as', user)
    return True
