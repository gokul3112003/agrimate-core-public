-- 0020: shared per-IP counters for the sign-in routes (ADR-0009 addendum).
-- One row per (hashed key, fixed time window). The API increments it with a single
-- INSERT ... ON CONFLICT DO UPDATE, so every API instance sees the same count.
-- `key` is a keyed hash (never a raw IP address); rows older than a day are swept by the API.
-- (Numbered 0020 on purpose, so it cannot collide with migrations other branches add after 0003.)
CREATE TABLE auth_rate_limits (
    key TEXT NOT NULL,
    window_start TIMESTAMP WITH TIME ZONE NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (key, window_start)
);
CREATE INDEX idx_auth_rate_limits_window ON auth_rate_limits(window_start);
