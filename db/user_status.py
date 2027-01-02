"""Small user-status operations that participate in the caller's transaction."""
import datetime
import sqlite3


def mark_user_deleted(connection: sqlite3.Connection, telegram_id: int) -> bool:
    """Soft-delete an existing user without changing subscriptions or committing."""
    updated = connection.execute(
        "UPDATE users SET deleted_at = ? WHERE telegramId = ? AND deleted_at IS NULL",
        (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), str(telegram_id)),
    )
    return updated.rowcount > 0


def restore_user(connection: sqlite3.Connection, telegram_id: int) -> bool:
    """The person is back: what the mark held goes on from where it was. Does not commit."""
    updated = connection.execute(
        "UPDATE users SET deleted_at = NULL WHERE telegramId = ? AND deleted_at IS NOT NULL", (str(telegram_id),))
    return updated.rowcount > 0
