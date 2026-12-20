# -*- coding: utf-8 -*-
"""An ERR names where the exception was raised, not only where it was caught.

A handler that catches a whole route's failure used to log only its own line
(telebotAnswerer.py:145), so "'NoneType' object has no attribute 'get'"
could not be traced to the screen that raised it.

Run from the repo root: python lib/tools/test_logger_place.py
"""
import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import config  # noqa: E402
from lib.tools import logger as logger_module  # noqa: E402
from lib.tools.logger import Logger  # noqa: E402


def _assert(cond, label):
    if not cond:
        raise AssertionError(label)
    print("ok  %s" % label)


def _raises():
    return None.get('x')


def _logged(fn):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            fn()
        except Exception as e:
            Logger().err("route:", e)
    return out.getvalue()


def main():
    config.server = False
    line = _logged(_raises)
    _assert("test_logger_place.py:" in line and " > test_logger_place.py:" in line,
            "caught and raised places are both named: %r" % line.strip())
    raised_at = line.split(" > ")[1].split()[0]
    _assert(raised_at == "test_logger_place.py:%d" % (_raises.__code__.co_firstlineno + 1),
            "the raised place is the line of the bad call")

    check_redact()
    check_writer()
    print("all logger place checks passed")


def check_redact():
    """Every secret config holds, by its value, and the keys' formats: an error quotes a key as easily."""
    fake = types.SimpleNamespace(openrouter_api_key="or-fixture-key-0001", payment_p2="robo-fixture-pw",
                                 tariff_secret_start_cmd_period=7, lang="en", diag_token="short")
    _assert(logger_module.config_secrets(fake) == ["or-fixture-key-0001", "robo-fixture-pw"],
            "the settings named like secrets, strings of 8+ characters")
    saved = logger_module._SECRETS
    logger_module._SECRETS = logger_module.config_secrets(fake)
    try:
        line = logger_module.redact("POST failed: key=or-fixture-key-0001 pw robo-fixture-pw en")
        _assert("fixture" not in line and line.endswith(" en"), "a secret by its value: %r" % line)
    finally:
        logger_module._SECRETS = saved
    keys = ["sk-or-v1-" + "a1" * 32, "ghp_" + "A" * 36, "github_pat_" + "B" * 40, "y0_" + "C" * 40,
            "123456789:AAH" + "x" * 32]
    line = logger_module.redact(" | ".join(keys))
    _assert(not any(key in line for key in keys), "OpenRouter, GitHub, Yandex keys and the bot token: %r" % line)


def check_writer():
    """The writer outlives a failed write, and a disk that does not take lines drops them, never the memory."""
    saved = config.server
    config.server = True
    try:
        # the writer threads may still flush a line while the folder goes: a race of the test, not the logger
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            log = Logger(base_dir=tmp, file="w")
            with contextlib.redirect_stderr(io.StringIO()):
                log.log("no folder yet")
                time.sleep(0.3)
            os.mkdir(os.path.join(tmp, "log"))
            log.log("after the failure")
            for _ in range(50):
                if os.listdir(os.path.join(tmp, "log")):
                    break
                time.sleep(0.05)
            _assert(os.listdir(os.path.join(tmp, "log")), "a failed write does not end the writer")

            stuck = threading.Event()
            logger_module.open = lambda *a, **k: stuck.wait(5) and None
            bounded, logger_module.QUEUE_LINES = logger_module.QUEUE_LINES, 1
            try:
                slow = Logger(base_dir=tmp, file="s")
                for n in range(6):
                    slow.log("line", n)
                    time.sleep(0.02)
                _assert(slow.dropped >= 3, "a stuck disk: lines past the queue are dropped (%d)" % slow.dropped)
            finally:
                stuck.set()
                del logger_module.open
                logger_module.QUEUE_LINES = bounded
    finally:
        config.server = saved


if __name__ == "__main__":
    main()
