-- The newest episode of shows the web app reads (app/web/latest.py): the bot's updater polls only the shows
-- a chat follows, and a person who signed in with Google alone has no chat.
CREATE TABLE IF NOT EXISTS web_latest (
    show_key TEXT PRIMARY KEY,
    episode TEXT NOT NULL,
    title TEXT NOT NULL,
    show_title TEXT NOT NULL,
    published TEXT NOT NULL,
    checked_at REAL NOT NULL
);
