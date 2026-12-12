-- Scientific Adversary: one append-only row per deterministic check of a result.
-- The natural key is what was challenged: the frozen spec, the data cutoff and the
-- check with its version, so a rerun of the same result never counts twice.
CREATE TABLE IF NOT EXISTS research_challenges (
    id                VARCHAR PRIMARY KEY,
    hypothesis_id     VARCHAR NOT NULL,
    spec_hash         VARCHAR NOT NULL,
    cutoff            DATE    NOT NULL,
    check_id          VARCHAR NOT NULL,
    version           INTEGER NOT NULL,
    status            VARCHAR NOT NULL,   -- pass | fragile | invalid | skipped
    n                 INTEGER,
    effect            DOUBLE,
    ci_low            DOUBLE,
    ci_high           DOUBLE,
    reason            VARCHAR,
    source_result_id  VARCHAR,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (hypothesis_id, spec_hash, cutoff, check_id, version)
);
