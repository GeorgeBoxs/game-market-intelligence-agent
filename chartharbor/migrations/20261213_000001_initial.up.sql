CREATE TABLE listings (
    id INTEGER PRIMARY KEY,
    store TEXT NOT NULL CHECK (store IN ('ios', 'android')),
    app_id TEXT NOT NULL CHECK (length(app_id) > 0),
    UNIQUE (store, app_id)
);

CREATE TABLE snapshots (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    store TEXT NOT NULL CHECK (store IN ('ios', 'android')),
    country TEXT NOT NULL CHECK (length(country) = 2),
    category TEXT NOT NULL CHECK (category IN ('games', 'strategy')),
    depth INTEGER NOT NULL CHECK (depth BETWEEN 1 AND 100),
    day TEXT NOT NULL CHECK (length(day) = 10),
    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (provider, store, country, category, depth, day)
);

CREATE TABLE positions (
    snapshot_id INTEGER NOT NULL REFERENCES snapshots(id) ON DELETE CASCADE,
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    rank INTEGER NOT NULL CHECK (rank BETWEEN 1 AND 100),
    name TEXT NOT NULL,
    publisher TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, rank),
    UNIQUE (snapshot_id, listing_id)
);

CREATE INDEX positions_by_listing ON positions (listing_id, snapshot_id);

CREATE TABLE estimates (
    id INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    provider TEXT NOT NULL,
    country TEXT NOT NULL CHECK (length(country) = 2 OR country = 'GLOBAL'),
    start_day TEXT NOT NULL CHECK (length(start_day) = 10),
    end_day TEXT NOT NULL CHECK (length(end_day) = 10 AND end_day >= start_day),
    metric TEXT NOT NULL CHECK (metric IN ('downloads', 'revenue')),
    value REAL NOT NULL CHECK (value >= 0),
    unit TEXT NOT NULL,
    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (listing_id, provider, country, start_day, end_day, metric, unit)
);

CREATE INDEX estimates_by_recency ON estimates (listing_id, end_day DESC);
PRAGMA user_version = 1;
