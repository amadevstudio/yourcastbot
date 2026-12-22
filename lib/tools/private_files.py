# -*- coding: utf-8 -*-
"""Secrets readable by their owner only: constants.py holds every key, the Telethon sessions log in as the
bot. They were 0644 (audit 2026-12-18): any local user could read them. Written 0600 from now on, and
set so at each start for files made before.

What only this user may change: the code, the database, the logs. They were writable by anyone (2026-12-22): nginx's
user could replace a module and root would run it at the next start."""
import glob
import os

SECRET_FILES = ("constants.py", "constant_texts.py")
SECRET_COPIES = "__pycache__/constant*.pyc"  # Python's own copies of the two hold the same keys
SECRET_DIRS = ("telethon_sessions",)


def write_private(path, text) -> None:
    """Write `text` to `path`, readable by its owner only (an existing file is truncated and set so)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as out:
        os.fchmod(out.fileno(), 0o600)
        out.write(text)


def secure(base_dir) -> list:
    """Set the secrets under `base_dir` to the owner's only (folders 0700, files 0600); what it changed.
    Links are not followed: only what is really there."""
    changed = []

    def chmod(path, mode):
        if not os.path.islink(path) and os.stat(path).st_mode & 0o777 != mode:
            os.chmod(path, mode)
            changed.append(path)

    for name in SECRET_DIRS:
        folder = os.path.join(base_dir, name)
        if os.path.isdir(folder):
            chmod(folder, 0o700)
            for entry in os.listdir(folder):
                path = os.path.join(folder, entry)
                if os.path.isfile(path):
                    chmod(path, 0o600)
    for name in SECRET_FILES:
        path = os.path.join(base_dir, name)
        if os.path.isfile(path):
            chmod(path, 0o600)
    for path in glob.glob(os.path.join(base_dir, SECRET_COPIES)):
        chmod(path, 0o600)
    return changed


def close(base_dir, database) -> list:
    """Nobody but the owner (and a group given on purpose: app/web/sandbox.py) changes the code's folder or reads the
    database and the logs. What it changed."""
    changed = []
    closed = [(base_dir, 0o002), (os.path.join(base_dir, "log"), 0o007), (os.path.dirname(database), 0o007)]
    closed += [(database + end, 0o007) for end in ("", "-wal", "-shm")]
    for path, others in closed:
        if os.path.exists(path) and not os.path.islink(path):
            mode = os.stat(path).st_mode & 0o777
            wanted = (mode & ~others) | (0o700 if os.path.isdir(path) else 0o600)
            if mode != wanted:
                os.chmod(path, wanted)
                changed.append(path)
    return changed
