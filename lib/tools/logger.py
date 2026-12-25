import sys
import os
import datetime
import queue
import re
import threading

import config


# A bot token, "<bot id>:<secret>". telebot puts it in every request URL, and a
# requests error quotes the URL: a WARN on 2026-10-26 wrote the whole token to
# the sender log, which /api/diag/errors serves.
BOT_TOKEN = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")


# Other keys by their format (OpenRouter, GitHub, Yandex OAuth), and every secret config holds by its value:
# a key is quoted by an error as easily as the bot's token (audit 2026-12-18).
KEY_FORMATS = re.compile(r"sk-or-v1-[0-9a-f]{32,}|github_pat_\w{30,}|gh[pousr]_[A-Za-z0-9]{30,}|y0_[\w-]{30,}")
SECRET_NAME = re.compile(r"token|key|secret|hash|password|_p\d", re.IGNORECASE)
QUEUE_LINES = 10_000  # a disk that does not take lines must not fill the memory with them


def config_secrets(source=config) -> list:
    """Values of the settings named like secrets, longest first (8 characters at least: no common word)."""
    values = {value for name, value in vars(source).items()
              if isinstance(value, str) and len(value) >= 8 and SECRET_NAME.search(name)}
    return sorted(values, key=len, reverse=True)


_SECRETS = config_secrets()


def redact(text: str) -> str:
    for secret in _SECRETS:
        if secret in text:
            text = text.replace(secret, "<secret>")
    return KEY_FORMATS.sub("<key>", BOT_TOKEN.sub("<bot token>", text))


# class Logger(metaclass=Singleton):
class Logger:
    LEVELS = {
        "log": "LOG",
        "warn": "WARN",
        "err": "ERR",
        "debug": "DEBUG"
    }

    to_files = True  # False: every logger of the process prints (app/web/sandbox.py: it may not write in log/)

    def __init__(self, base_dir=None, file="out"):
        if base_dir is None:
            self.__bot_path = config.work_dir
        else:
            self.__bot_path = base_dir

        self.file = file
        self.__set_dated_filename()

        self.__write_queue = queue.Queue(maxsize=QUEUE_LINES)
        self.dropped = 0

        write_thread = threading.Thread(target=self.__writer)
        write_thread.daemon = True
        write_thread.start()

    def __writer(self):
        while True:
            result = self.__write_queue.get()
            try:
                with open(f"{self.__bot_path}/log/{self.dated_file}.log", "ab") as f:  # add in binary mode
                    f.write(result.encode('utf-8'))
            except Exception as e:  # a full disk, a folder gone: the line is lost, never the writer
                try:
                    sys.stderr.write("logger: %s: %s\n" % (type(e).__name__, e))
                except Exception:
                    pass

    def __set_dated_filename(self, now=None):
        if now is None:
            now = datetime.datetime.now()
        dated_filename = self.file + "_" + now.strftime("%d_%m_%Y")
        self.dated_file = dated_filename

    # [12:49:41 26.06.1998] LEVEL arg1 args2
    def __out_log(self, *args, level="log"):
        result = ""

        now = datetime.datetime.now()

        human_now = "[" + now.strftime("%H:%M:%S %d.%m.%Y") + "]"
        result += human_now + " "

        result += (self.LEVELS[level] if level in self.LEVELS else "EMLVL") + " "

        if len(args) > 0:
            for arg in args:
                result += str(arg) + " "
            result = result[0:-1]

        result = redact(result) + "\n"

        if config.server and self.file is not None and Logger.to_files:
            self.__set_dated_filename(now)
            try:
                self.__write_queue.put_nowait(result)
            except queue.Full:
                self.dropped += 1
        else:
            print(result, flush=True)

    def log(self, *args):
        self.__out_log(*args, level="log")

    def warn(self, *args):
        self.__out_log(*args, level="warn")

    def debug(self, *args):
        if not config.server:
            self.__out_log(*args, level="debug")

    # works only in error
    # args (for self.__out_log) = [arg1, arg2, | Details:, exc_type exc_obj caught.py:N > raised.py:M]
    def err(self, *args, dont_raise: bool = True):
        if dont_raise or config.server:
            exc_type, exc_obj, exc_tb = sys.exc_info()

            details = str(exc_type) + " " + str(exc_obj)
            if exc_tb is not None:
                details += " " + _tb_place(exc_tb)
                # Where it was raised, not only where it was caught: a handler
                # that logs a whole route's failure otherwise names only itself
                inner_tb = exc_tb
                while inner_tb.tb_next is not None:
                    inner_tb = inner_tb.tb_next
                if inner_tb is not exc_tb:
                    details += " > " + _tb_place(inner_tb)

            self.__out_log(
                *args, "| Details:", details, "\n", level="err")
        else:
            raise args[0]

    def custom_err(self, *args):
        self.__out_log(*args, level="err")



def _tb_place(tb) -> str:
    return os.path.split(tb.tb_frame.f_code.co_filename)[1] + ":" + str(tb.tb_lineno)


logger = Logger()
