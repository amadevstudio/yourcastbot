-- Podcasts advised to people (app/service/recommend, db/recommendations.py). A show takes its rows along.
CREATE TABLE IF NOT EXISTS show_neighbours (
    show_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    near_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    score REAL NOT NULL,
    common INTEGER NOT NULL,
    PRIMARY KEY (show_id, near_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS show_neighbours_near ON show_neighbours(near_id);
CREATE TABLE IF NOT EXISTS advice (
    person TEXT NOT NULL,
    show_id INTEGER NOT NULL REFERENCES channels(id) ON DELETE CASCADE,
    reason TEXT NOT NULL,
    because_id INTEGER REFERENCES channels(id) ON DELETE SET NULL,
    algorithm TEXT NOT NULL,
    place INTEGER NOT NULL,
    added_at REAL NOT NULL,
    seen_at REAL,
    hidden_at REAL,
    PRIMARY KEY (person, show_id)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS advice_show ON advice(show_id);
CREATE INDEX IF NOT EXISTS advice_because ON advice(because_id);
