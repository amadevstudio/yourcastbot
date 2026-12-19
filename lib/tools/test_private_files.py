# -*- coding: utf-8 -*-
"""The keys and the bot's sessions are readable by their owner only.

Run from the repo root: python lib/tools/test_private_files.py
"""
import os
import stat
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from lib.tools import private_files  # noqa: E402


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        sessions = os.path.join(tmp, "telethon_sessions")
        os.mkdir(sessions, 0o755)
        os.chmod(sessions, 0o755)
        for name in ("bot.session", "uploader.string"):
            with open(os.path.join(sessions, name), "w") as f:
                f.write("fixture")
            os.chmod(os.path.join(sessions, name), 0o644)
        for name in ("constants.py", "config.py"):
            with open(os.path.join(tmp, name), "w") as f:
                f.write("x = 1\n")
            os.chmod(os.path.join(tmp, name), 0o644)
        outside = os.path.join(tmp, "elsewhere.txt")
        with open(outside, "w") as f:
            f.write("not a secret")
        os.chmod(outside, 0o644)
        os.symlink(outside, os.path.join(sessions, "link"))

        changed = private_files.secure(tmp)
        _assert(_mode(sessions) == 0o700 and _mode(os.path.join(sessions, "bot.session")) == 0o600
                and _mode(os.path.join(sessions, "uploader.string")) == 0o600, "the sessions: the owner's only")
        _assert(_mode(os.path.join(tmp, "constants.py")) == 0o600, "constants.py: the owner's only")
        _assert(_mode(os.path.join(tmp, "config.py")) == 0o644 and _mode(outside) == 0o644,
                "other files and a link's target are left as they are")
        _assert(len(changed) == 4 and private_files.secure(tmp) == [], "set once; a second start changes nothing")

        path = os.path.join(sessions, "new.string")
        private_files.write_private(path, "one")
        _assert(_mode(path) == 0o600, "a new session file is written 0600")
        os.chmod(path, 0o644)
        private_files.write_private(path, "two")
        _assert(_mode(path) == 0o600 and open(path).read() == "two", "and one rewritten is set so again")
    print("all private files checks passed")


if __name__ == "__main__":
    main()
