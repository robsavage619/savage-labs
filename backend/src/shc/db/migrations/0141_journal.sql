-- Daily journal. Fixed answers, pain and soreness stay on daily_checkin; these hold the rest.
-- `date` is the morning the answer was given, so "yesterday" behaviors line up with that
-- night's recovery, the same keying the WHOOP journal history uses.
CREATE TABLE IF NOT EXISTS journal_question (
    key         VARCHAR PRIMARY KEY,
    text        VARCHAR NOT NULL,
    purpose     VARCHAR NOT NULL,
    start_date  DATE NOT NULL,
    end_date    DATE NOT NULL,
    status      VARCHAR NOT NULL DEFAULT 'proposed',  -- proposed | approved | rejected
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS journal_answer (
    date        DATE NOT NULL,
    key         VARCHAR NOT NULL,
    value       DOUBLE NOT NULL,
    answered_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (date, key)
);

-- `about_date` is the day the dose was actually skipped or taken.
CREATE TABLE IF NOT EXISTS medication_exception (
    about_date  DATE NOT NULL,
    name        VARCHAR NOT NULL,
    kind        VARCHAR NOT NULL,  -- skipped | extra | taken (as-needed)
    dose        VARCHAR,
    PRIMARY KEY (about_date, name)
);
