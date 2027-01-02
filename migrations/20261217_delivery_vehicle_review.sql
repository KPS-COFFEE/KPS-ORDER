-- Delivery vehicle cases and immutable decisions. No financial or historical rewrites.
CREATE TABLE IF NOT EXISTS delivery_vehicle_cases (
 id text PRIMARY KEY, brand_id text NOT NULL, driver_id text NOT NULL REFERENCES users(id),
 vehicle_id text NOT NULL REFERENCES fleet_vehicles(id), shift_id text REFERENCES shifts(id),
 category text NOT NULL CHECK (category IN ('meter','fuel','other')),
 message text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
 decision_id text
);
CREATE UNIQUE INDEX IF NOT EXISTS delivery_vehicle_pending ON delivery_vehicle_cases
 (brand_id,driver_id,vehicle_id,coalesce(shift_id,''),category) WHERE decision_id IS NULL;
CREATE TABLE IF NOT EXISTS delivery_vehicle_decisions (
 id text PRIMARY KEY, brand_id text NOT NULL, driver_id text NOT NULL REFERENCES users(id),
 vehicle_id text NOT NULL REFERENCES fleet_vehicles(id), shift_id text REFERENCES shifts(id),
 actor_id text NOT NULL REFERENCES users(id), actor_name text NOT NULL,
 case_id text UNIQUE REFERENCES delivery_vehicle_cases(id),
 action text NOT NULL CHECK (action IN ('review','reject','meter','correct')),
 reason text NOT NULL, original jsonb NOT NULL, approved jsonb NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS delivery_vehicle_decisions_history ON delivery_vehicle_decisions(brand_id,created_at DESC);
CREATE INDEX IF NOT EXISTS delivery_vehicle_reviews ON delivery_vehicle_decisions(shift_id,vehicle_id,created_at DESC);
CREATE TABLE IF NOT EXISTS delivery_vehicle_reviewers (
 brand_id text NOT NULL, actor_id text NOT NULL REFERENCES users(id), PRIMARY KEY(brand_id,actor_id)
);
-- Owner-designated existing administrative account only. Never resolve by display name.
INSERT INTO delivery_vehicle_reviewers(brand_id,actor_id)
 SELECT brand_id,id FROM users WHERE id='staff_bddb6d09dace4b9dad8a6081d4080899'
 AND role='admin' AND active AND brand_id='kps'
 ON CONFLICT DO NOTHING;
