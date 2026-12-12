-- Accepted plan revisions. `workout_plans` keeps the latest plan per date (and its
-- created_at is overwritten on resubmit), so a plan written after a session started
-- was indistinguishable from one written before. A revision row is written once, when
-- a plan is accepted, and is never updated except for its delivery columns, so the
-- plan-to-workout link can ask "what was accepted before this session began".
CREATE TABLE IF NOT EXISTS plan_revisions (
    plan_date           DATE        NOT NULL,
    revision            INTEGER     NOT NULL,
    accepted_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    plan_hash           VARCHAR     NOT NULL,
    plan_json           VARCHAR     NOT NULL,
    source              VARCHAR     NOT NULL,
    objective_version   INTEGER,
    decision_json       VARCHAR,
    superseded_revision INTEGER,
    delivery_status     VARCHAR     NOT NULL DEFAULT 'saved_locally',
    delivery_key        VARCHAR,
    delivered_at        TIMESTAMPTZ,
    delivery_detail     VARCHAR,
    PRIMARY KEY (plan_date, revision)
);
