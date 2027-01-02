-- Optional device slip attached atomically to an immutable settlement revision.
CREATE TABLE accounting_terminal_evidence (
    report_id text NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    brand_id text NOT NULL,
    recorded_by text NOT NULL,
    recorded_at timestamptz NOT NULL DEFAULT now(),
    jpeg bytea NOT NULL CHECK (octet_length(jpeg) BETWEEN 1 AND 1048576),
    PRIMARY KEY (report_id, revision)
);
