-- 0021: rules the schema left to the application. Each is also checked in code (src/phone.ts, zod
-- schemas, listingRules.ts); the database is the last line when a script, a console session or a future
-- code path forgets. Every constraint is added NOT VALID and then VALIDATEd: if old rows break a rule the
-- migration stops and rolls back with the constraint's name, instead of leaving a rule half-enforced.

-- Phone numbers are stored in one form (src/phone.ts): +91 then ten digits starting 6-9.
ALTER TABLE users ADD CONSTRAINT users_phone_format CHECK (phone_number ~ '^\+91[6-9][0-9]{9}$') NOT VALID;
ALTER TABLE users ADD CONSTRAINT users_language_known
    CHECK (preferred_language IS NULL OR preferred_language IN ('en', 'hi', 'ta', 'te', 'pa', 'mr')) NOT VALID;

ALTER TABLE farms ADD CONSTRAINT farms_land_size_positive CHECK (land_size_acres > 0) NOT VALID;
ALTER TABLE farms ADD CONSTRAINT farms_latitude_range CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90) NOT VALID;
ALTER TABLE farms ADD CONSTRAINT farms_longitude_range CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180) NOT VALID;

ALTER TABLE crops ADD CONSTRAINT crops_area_positive CHECK (area_acres IS NULL OR area_acres > 0) NOT VALID;
ALTER TABLE crops ADD CONSTRAINT crops_yield_not_negative CHECK (expected_yield_kg IS NULL OR expected_yield_kg >= 0) NOT VALID;
ALTER TABLE crops ADD CONSTRAINT crops_status_known CHECK (status IS NULL OR status IN ('GROWING', 'HARVESTED', 'FAILED')) NOT VALID;
ALTER TABLE crops ADD CONSTRAINT crops_harvest_after_sowing
    CHECK (sowing_date IS NULL OR expected_harvest_date IS NULL OR expected_harvest_date >= sowing_date) NOT VALID;

ALTER TABLE sensors ADD CONSTRAINT sensors_latitude_range CHECK (latitude IS NULL OR latitude BETWEEN -90 AND 90) NOT VALID;
ALTER TABLE sensors ADD CONSTRAINT sensors_longitude_range CHECK (longitude IS NULL OR longitude BETWEEN -180 AND 180) NOT VALID;

ALTER TABLE orders ADD CONSTRAINT orders_cost_not_negative CHECK (total_cost IS NULL OR total_cost >= 0) NOT VALID;

ALTER TABLE transactions ADD CONSTRAINT transactions_price_positive CHECK (agreed_price_per_kg > 0) NOT VALID;
ALTER TABLE transactions ADD CONSTRAINT transactions_total_not_negative CHECK (total_amount >= 0) NOT VALID;

ALTER TABLE otp_challenges ADD CONSTRAINT otp_attempts_not_negative CHECK (attempts >= 0) NOT VALID;

ALTER TABLE users VALIDATE CONSTRAINT users_phone_format;
ALTER TABLE users VALIDATE CONSTRAINT users_language_known;
ALTER TABLE farms VALIDATE CONSTRAINT farms_land_size_positive;
ALTER TABLE farms VALIDATE CONSTRAINT farms_latitude_range;
ALTER TABLE farms VALIDATE CONSTRAINT farms_longitude_range;
ALTER TABLE crops VALIDATE CONSTRAINT crops_area_positive;
ALTER TABLE crops VALIDATE CONSTRAINT crops_yield_not_negative;
ALTER TABLE crops VALIDATE CONSTRAINT crops_status_known;
ALTER TABLE crops VALIDATE CONSTRAINT crops_harvest_after_sowing;
ALTER TABLE sensors VALIDATE CONSTRAINT sensors_latitude_range;
ALTER TABLE sensors VALIDATE CONSTRAINT sensors_longitude_range;
ALTER TABLE orders VALIDATE CONSTRAINT orders_cost_not_negative;
ALTER TABLE transactions VALIDATE CONSTRAINT transactions_price_positive;
ALTER TABLE transactions VALIDATE CONSTRAINT transactions_total_not_negative;
ALTER TABLE otp_challenges VALIDATE CONSTRAINT otp_attempts_not_negative;

-- Foreign keys that had no index: deleting a user or listing scanned the whole child table.
CREATE INDEX idx_transactions_listing_id ON transactions(listing_id);
CREATE INDEX idx_sensors_farm_id ON sensors(farm_id);
CREATE INDEX idx_orders_supplier_id ON orders(supplier_id) WHERE supplier_id IS NOT NULL;
