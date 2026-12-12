-- Persistent coach questions: a request to a Lab specialist, its owner, state and answer.
-- One open (non-terminal) question per fingerprint is enforced in code under the single
-- write lock (DuckDB has no partial unique index). `version` is bumped on every transition
-- so a stale or competing writer gets a 409. Events are keyed so a replay is idempotent;
-- each new event is also written to the lab notebook through research.note.
CREATE TABLE IF NOT EXISTS coach_questions (
    id                VARCHAR PRIMARY KEY,
    decision_key      VARCHAR NOT NULL,
    subject_key       VARCHAR NOT NULL,
    owner             VARCHAR NOT NULL,
    question          VARCHAR NOT NULL,
    phase             VARCHAR NOT NULL,
    movement          VARCHAR NOT NULL,
    outcome           VARCHAR NOT NULL,
    comparator        VARCHAR NOT NULL,
    horizon           VARCHAR NOT NULL,
    fingerprint       VARCHAR NOT NULL,
    state             VARCHAR NOT NULL DEFAULT 'queued',
    priority          INTEGER NOT NULL DEFAULT 50,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    next_review_at    TIMESTAMPTZ,
    expires_at        TIMESTAMPTZ,
    source_revision   VARCHAR,
    evidence_refs     VARCHAR NOT NULL DEFAULT '[]',
    candidate_actions VARCHAR NOT NULL DEFAULT '[]',
    answer_kind       VARCHAR,
    answer_refs       VARCHAR,
    missing_inputs    VARCHAR NOT NULL DEFAULT '[]',
    version           INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS coach_question_events (
    event_key    VARCHAR PRIMARY KEY,
    question_id  VARCHAR NOT NULL,
    occurred_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    event        VARCHAR NOT NULL,
    from_state   VARCHAR,
    to_state     VARCHAR NOT NULL,
    version      INTEGER NOT NULL,
    actor        VARCHAR NOT NULL,
    reason       VARCHAR,
    note_id      VARCHAR
);

CREATE TABLE IF NOT EXISTS coach_proposals (
    id            VARCHAR PRIMARY KEY,
    question_id   VARCHAR NOT NULL,
    current_json  VARCHAR NOT NULL,
    proposed_json VARCHAR NOT NULL,
    scope         VARCHAR NOT NULL,
    reason        VARCHAR NOT NULL,
    expires_at    TIMESTAMPTZ NOT NULL,
    state         VARCHAR NOT NULL DEFAULT 'pending',
    version       INTEGER NOT NULL DEFAULT 1,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    decided_at    TIMESTAMPTZ
);
