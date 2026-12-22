-- The web app (app/web, db/web.py): accounts of people who sign in from a browser. A person without a
-- chat with the bot is here only, never in `users`: the bot's jobs write to every row there.
CREATE TABLE IF NOT EXISTS web_accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL DEFAULT '',
    lang TEXT,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS web_identities (
    provider TEXT NOT NULL,          -- telegram | google
    subject TEXT NOT NULL,           -- the Telegram user id; Google's sub
    account_id INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '',  -- what the account page shows: @name, a masked address
    created_at REAL NOT NULL,
    PRIMARY KEY (provider, subject)
);
CREATE INDEX IF NOT EXISTS web_identities_account ON web_identities(account_id);
CREATE TABLE IF NOT EXISTS web_sessions (
    token_hash TEXT PRIMARY KEY,
    account_id INTEGER NOT NULL,
    created_at REAL NOT NULL,
    used_at REAL NOT NULL,
    expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS web_sessions_account ON web_sessions(account_id);
CREATE TABLE IF NOT EXISTS web_logins (  -- a sign-in on its way at a provider: used once
    state_hash TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    verifier TEXT NOT NULL,
    nonce TEXT NOT NULL,
    browser_hash TEXT NOT NULL,
    account_id INTEGER,                  -- set: the provider is being added to this account
    return_to TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS web_init_data (hash TEXT PRIMARY KEY, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS web_subs (  -- shows followed without a chat with the bot, or past its free limit
    account_id INTEGER NOT NULL,
    show_key TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (account_id, show_key)
);
CREATE TABLE IF NOT EXISTS web_progress (
    account_id INTEGER NOT NULL,
    show_key TEXT NOT NULL,
    episode TEXT NOT NULL,
    title TEXT NOT NULL,
    show_title TEXT NOT NULL,
    image TEXT NOT NULL DEFAULT '',
    audio TEXT NOT NULL,
    position REAL NOT NULL,
    duration REAL NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    PRIMARY KEY (account_id, show_key, episode)
);
CREATE INDEX IF NOT EXISTS web_progress_recent ON web_progress(account_id, updated_at);
CREATE TABLE IF NOT EXISTS web_shows (  -- names and covers for lists: `channels` keeps no cover
    show_key TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT '',
    updated_at REAL NOT NULL
);
