-- Adaptive Measurement: one voluntary, expiring question at a time. A request is a
-- draft until Rob accepts it; the single-row slot table is what makes "one accepted
-- at a time" a key constraint rather than a check-then-write race.
CREATE TABLE IF NOT EXISTS measurement_requests (
    id              VARCHAR PRIMARY KEY,
    opportunity_id  VARCHAR NOT NULL,
    metric          VARCHAR NOT NULL,
    unit            VARCHAR NOT NULL,
    prompt          VARCHAR NOT NULL,
    eligibility     VARCHAR NOT NULL,
    starts_on       DATE,
    ends_on         DATE,
    state           VARCHAR NOT NULL DEFAULT 'draft',  -- draft | accepted | declined | stopped | expired
    decided_at      TIMESTAMPTZ,
    success_rule    VARCHAR NOT NULL,
    version         INTEGER NOT NULL DEFAULT 1,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (opportunity_id, metric, version)
);

CREATE TABLE IF NOT EXISTS measurement_active (
    slot        INTEGER PRIMARY KEY CHECK (slot = 1),
    request_id  VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS measurement_responses (
    request_id        VARCHAR NOT NULL,
    local_date        DATE    NOT NULL,
    value             INTEGER,                 -- NULL for a visible skip
    recorded_at       TIMESTAMPTZ NOT NULL,
    valid             BOOLEAN NOT NULL,
    exclusion_reason  VARCHAR,
    PRIMARY KEY (request_id, local_date)
);
