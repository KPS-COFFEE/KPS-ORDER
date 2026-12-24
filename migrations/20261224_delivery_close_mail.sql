-- Only references and delivery state. Never copy customer or payment data.
CREATE TABLE delivery_close_mail (
    brand_id text NOT NULL CHECK (brand_id IN ('kps','enbishan')),
    shift_id text NOT NULL,
    report_id text NOT NULL UNIQUE,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','sending','accepted','uncertain')),
    attempts int NOT NULL DEFAULT 0,
    due_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (brand_id,shift_id)
);
-- Seed exactly the latest approved manager report per brand for verification.
INSERT INTO delivery_close_mail(brand_id,shift_id,report_id)
SELECT DISTINCT ON (brand_id) brand_id,shift_id,id FROM closure_reports
WHERE kind='manager' AND brand_id IN ('kps','enbishan')
AND snapshot->'shift'->>'status'='closed'
ORDER BY brand_id,created_at DESC,id DESC;
