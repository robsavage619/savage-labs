-- Seven-day input row on Training: what Rob says he can do on a given local day.
-- NULL minutes = unknown (never zero); 0 = explicitly unavailable. `version` is bumped
-- on every write so a stale editor gets a 409 instead of overwriting a newer entry.
CREATE TABLE IF NOT EXISTS training_availability (
    local_date     DATE PRIMARY KEY,
    gym_minutes    INTEGER,
    court_minutes  INTEGER,
    court_priority VARCHAR,
    locked         BOOLEAN NOT NULL DEFAULT FALSE,
    version        INTEGER NOT NULL DEFAULT 1,
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
