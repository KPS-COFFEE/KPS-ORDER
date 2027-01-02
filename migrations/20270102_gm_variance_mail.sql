-- Only new business events. No historical replay on rollout.
CREATE TABLE IF NOT EXISTS gm_variance_queue (
    audit_id text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now(),
    next_try timestamptz NOT NULL DEFAULT now(),
    processed_at timestamptz,
    recipient_id text,
    mail_id text UNIQUE
);
CREATE INDEX IF NOT EXISTS gm_variance_ready ON gm_variance_queue(next_try, audit_id)
    WHERE processed_at IS NULL;

CREATE OR REPLACE FUNCTION queue_gm_variance() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO gm_variance_queue(audit_id) VALUES(NEW.id) ON CONFLICT DO NOTHING;
    RETURN NEW;
END;
$$;
CREATE TRIGGER queue_gm_variance_after_event AFTER INSERT ON audit_events
FOR EACH ROW WHEN (NEW.created_at >= CURRENT_TIMESTAMP AND NEW.action IN (
    'cash_bag.counted', 'accounting.driver_settlement.cash_received',
    'accounting.driver_settlement.balance_approved','accounting.driver_settlement.cash_corrected',
    'shared_manager.physical_received','shared_driver.physical_received',
    'shift.submit','custody.confirm'))
EXECUTE FUNCTION queue_gm_variance();
