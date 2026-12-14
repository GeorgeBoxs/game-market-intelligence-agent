CREATE TABLE ad_runs (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    country TEXT NOT NULL CHECK (length(country) = 2),
    scope TEXT NOT NULL,
    captured_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    outcome TEXT NOT NULL CHECK (outcome IN ('complete', 'partial', 'empty', 'failed', 'sample')),
    result_count INTEGER NOT NULL CHECK (result_count >= 0)
);

CREATE TABLE creatives (
    id INTEGER PRIMARY KEY,
    provider TEXT NOT NULL,
    country TEXT NOT NULL CHECK (length(country) = 2),
    ad_id TEXT NOT NULL,
    UNIQUE (provider, country, ad_id)
);

CREATE TABLE ad_observations (
    id INTEGER PRIMARY KEY,
    creative_id INTEGER NOT NULL REFERENCES creatives(id),
    run_id INTEGER NOT NULL REFERENCES ad_runs(id),
    advertiser TEXT NOT NULL,
    title TEXT NOT NULL,
    format TEXT NOT NULL,
    network TEXT NOT NULL,
    status TEXT NOT NULL,
    cta TEXT NOT NULL,
    first_seen TEXT,
    last_seen TEXT,
    start_date TEXT,
    end_date TEXT,
    impressions INTEGER CHECK (impressions >= 0),
    impressions_low INTEGER CHECK (impressions_low >= 0),
    impressions_high INTEGER CHECK (impressions_high >= impressions_low AND impressions_high >= 0),
    score REAL CHECK (score >= 0),
    reach TEXT,
    UNIQUE (creative_id, run_id)
);
CREATE INDEX observations_by_run ON ad_observations (run_id);

CREATE TABLE ad_listings (
    observation_id INTEGER NOT NULL REFERENCES ad_observations(id),
    listing_id INTEGER NOT NULL REFERENCES listings(id),
    PRIMARY KEY (observation_id, listing_id)
);
CREATE INDEX ads_by_listing ON ad_listings (listing_id, observation_id);

CREATE TABLE ad_assets (
    observation_id INTEGER NOT NULL REFERENCES ad_observations(id),
    kind TEXT NOT NULL,
    fingerprint TEXT NOT NULL CHECK (length(fingerprint) = 64),
    PRIMARY KEY (observation_id, kind, fingerprint)
);
CREATE INDEX assets_by_fingerprint ON ad_assets (kind, fingerprint);

CREATE TABLE creative_reviews (
    creative_id INTEGER PRIMARY KEY REFERENCES creatives(id),
    hook TEXT NOT NULL,
    mechanic TEXT NOT NULL,
    hypothesis TEXT NOT NULL,
    reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE clip_analyses (
    sha256 TEXT PRIMARY KEY NOT NULL CHECK (length(sha256) = 64),
    features TEXT NOT NULL,
    analyzed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE creative_clips (
    creative_id INTEGER NOT NULL REFERENCES creatives(id),
    sha256 TEXT NOT NULL REFERENCES clip_analyses(sha256),
    PRIMARY KEY (creative_id, sha256)
);
CREATE INDEX creatives_by_clip ON creative_clips (sha256);
PRAGMA user_version = 2;
