-- Personal capability aspirations. Separate from clinician targets: a goal never feeds a
-- marker's status, gates or the planner. marker is NULL for an unmapped aspiration, which
-- carries text and a year only.
CREATE TABLE IF NOT EXISTS capability_goals (
    id            VARCHAR PRIMARY KEY,
    label         VARCHAR NOT NULL,
    horizon_year  INTEGER NOT NULL,
    marker        VARCHAR,
    desired_value DOUBLE,
    unit          VARCHAR,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    archived_at   TIMESTAMPTZ
);
