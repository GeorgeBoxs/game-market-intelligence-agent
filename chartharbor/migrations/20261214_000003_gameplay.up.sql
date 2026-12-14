CREATE TABLE play_sources (
    id INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    provider TEXT NOT NULL CHECK (provider IN ('build', 'appbrain')),
    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    coverage TEXT NOT NULL CHECK (coverage IN ('complete', 'partial', 'unknown')),
    version TEXT,
    inventory TEXT NOT NULL
);
CREATE INDEX sources_by_listing ON play_sources (listing_id, provider, id DESC);

CREATE TABLE play_plans (
    id INTEGER PRIMARY KEY,
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    country TEXT NOT NULL CHECK (length(country) = 2),
    observation_id INTEGER,
    fingerprint TEXT NOT NULL UNIQUE CHECK(length(fingerprint) = 64),
    document TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (observation_id,listing_id) REFERENCES ad_listings(observation_id,listing_id)
);
CREATE INDEX plans_by_listing ON play_plans (listing_id, country, id);
CREATE INDEX plans_by_observation ON play_plans (observation_id, listing_id);

CREATE TABLE play_sessions (
    id INTEGER PRIMARY KEY,
    plan_id INTEGER NOT NULL REFERENCES play_plans(id),
    session_key TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK (revision > 0),
    fingerprint TEXT NOT NULL CHECK(length(fingerprint) = 64),
    recording_hash TEXT CHECK (length(recording_hash) = 64),
    header TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (plan_id, session_key, revision)
);
CREATE INDEX sessions_by_video ON play_sessions (recording_hash, plan_id);

CREATE TABLE play_events (
    session_id INTEGER NOT NULL REFERENCES play_sessions(id),
    seq INTEGER NOT NULL CHECK (seq >= 0),
    elapsed_ms INTEGER NOT NULL CHECK (elapsed_ms >= 0),
    code TEXT NOT NULL CHECK (code IN ('input','action','choice','cycle','repeat','source','sink','block','offer','switch')),
    details TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);
CREATE INDEX events_by_code ON play_events (session_id, code, elapsed_ms);
PRAGMA user_version = 3;
