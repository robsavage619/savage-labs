-- Shadow Coach ledger: forecasts frozen before the outcome, scored later.
-- Append-only: a correction is a new outcome revision, never an overwrite.
CREATE TABLE IF NOT EXISTS shadow_predictions (
    target_date    DATE        NOT NULL,
    target         VARCHAR     NOT NULL,
    model_id       VARCHAR     NOT NULL,
    version        INTEGER     NOT NULL,
    issued_at      TIMESTAMPTZ NOT NULL,
    input_cutoff   DATE        NOT NULL,
    input_snapshot VARCHAR,
    training_n     INTEGER,
    prediction     DOUBLE,
    skip_reason    VARCHAR,
    PRIMARY KEY (target_date, target, model_id, version)
);

CREATE TABLE IF NOT EXISTS shadow_outcomes (
    target_date DATE        NOT NULL,
    target      VARCHAR     NOT NULL,
    revision    INTEGER     NOT NULL,
    actual      DOUBLE,
    observed_at TIMESTAMPTZ NOT NULL,
    status      VARCHAR     NOT NULL CHECK (status IN ('observed', 'unavailable')),
    reason      VARCHAR,
    PRIMARY KEY (target_date, target, revision)
);
