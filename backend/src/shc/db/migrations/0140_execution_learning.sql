-- P5: what Rob actually did against each accepted plan revision, an immutable log of
-- baseline vs candidate plan decisions (shadow mode), and the shared daily question
-- budget. Nothing here feeds the planner, the gates or a prompt.

-- One row per (plan revision, movement, processing version). Re-running the import
-- updates the same row; a new processing version appends beside it.
CREATE TABLE IF NOT EXISTS execution_features (
    plan_date          DATE        NOT NULL,
    revision           INTEGER     NOT NULL,
    movement           VARCHAR     NOT NULL,
    processing_version INTEGER     NOT NULL,
    workout_id         VARCHAR,
    state              VARCHAR     NOT NULL,
    planned_position   INTEGER,
    actual_position    INTEGER,
    prescribed_sets    INTEGER,
    working_sets       INTEGER,
    total_reps         INTEGER,
    top_weight_kg      DOUBLE,
    avg_rpe            DOUBLE,
    equipment          VARCHAR,
    substituted_for    VARCHAR,
    session_minutes    DOUBLE,
    delivery_status    VARCHAR,
    updated_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (plan_date, revision, movement, processing_version)
);

-- Insert-only: a decision is logged before its outcome exists and never edited.
CREATE TABLE IF NOT EXISTS plan_decision_log (
    plan_date           DATE        NOT NULL,
    arm                 VARCHAR     NOT NULL,  -- baseline | candidate
    revision            INTEGER,
    decision_json       VARCHAR     NOT NULL,
    forecast_json       VARCHAR,
    cutoff_at           TIMESTAMPTZ NOT NULL,
    disagreement_reason VARCHAR,
    logged_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (plan_date, arm)
);

-- Append-only outcomes; a correction is a new row with late_correction = TRUE.
CREATE TABLE IF NOT EXISTS plan_decision_outcomes (
    plan_date       DATE        NOT NULL,
    metric          VARCHAR     NOT NULL,
    value           DOUBLE,
    recorded_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    late_correction BOOLEAN     NOT NULL DEFAULT FALSE
);

-- Every question shown to Rob, whichever flow asked (coach or measurement).
CREATE TABLE IF NOT EXISTS ask_log (
    id             VARCHAR     PRIMARY KEY,
    kind           VARCHAR     NOT NULL,  -- coach | measurement | pilot
    subject_key    VARCHAR     NOT NULL,
    asked_on       DATE        NOT NULL,
    asked_at       TIMESTAMPTZ NOT NULL,
    mandatory      BOOLEAN     NOT NULL DEFAULT FALSE,
    outcome        VARCHAR,               -- answered | skipped | dismissed
    outcome_at     TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS ask_optout (
    subject_key VARCHAR     PRIMARY KEY,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS collection_pilots (
    id            VARCHAR     PRIMARY KEY,
    what_changes  VARCHAR     NOT NULL,
    effort        VARCHAR     NOT NULL,
    endpoint      VARCHAR     NOT NULL,
    starts_on     DATE        NOT NULL,
    stops_on      DATE        NOT NULL,
    notify_opt_in BOOLEAN     NOT NULL DEFAULT FALSE,
    state         VARCHAR     NOT NULL DEFAULT 'proposed',  -- proposed | active | stopped | expired
    eligible_days INTEGER     NOT NULL DEFAULT 0,
    valid_days    INTEGER     NOT NULL DEFAULT 0,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS collection_pilot_active (
    slot     INTEGER PRIMARY KEY CHECK (slot = 1),
    pilot_id VARCHAR NOT NULL
);
