import config
from db.connection import connect_sqlite


def sender_language(sender, chat_id):
    """What Telegram says the sender's app speaks. It may name no sender: then what the chat had before."""
    if sender is not None:
        return getattr(sender, 'lang_code', None)
    connection = connect_sqlite(config.db_path)
    try:
        row = connection.execute("SELECT lang FROM users WHERE telegramId = ?", (str(chat_id),)).fetchone()
    finally:
        connection.close()
    return row[0] if row else None


def user_language(lang):
    try:
        if lang is None:
            return "en"
        else:
            return str(lang)
    except Exception:
        return "en"
