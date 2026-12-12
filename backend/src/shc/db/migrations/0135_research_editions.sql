-- Weekly conference (kind 'conference') and, later, the quarterly journal share one
-- append-only edition table. The same source hash never writes a second row; changed
-- sources append a revision, so an earlier edition is never overwritten.
CREATE TABLE IF NOT EXISTS research_editions (
    kind              VARCHAR     NOT NULL,
    period_start      DATE        NOT NULL,
    revision          INTEGER     NOT NULL,
    period_end        DATE        NOT NULL,
    generated_at      TIMESTAMPTZ NOT NULL,
    definition_version INTEGER    NOT NULL,
    source_manifest   VARCHAR     NOT NULL,
    payload           VARCHAR     NOT NULL,
    content_hash      VARCHAR     NOT NULL,
    PRIMARY KEY (kind, period_start, revision)
);
