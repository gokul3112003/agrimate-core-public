-- 0002: phone OTP challenges in the database (ADR-0009) and listing rules (ADR-0010).

-- One row per code sent. Only a hash of the code is stored.
CREATE TABLE otp_challenges (
    id BIGSERIAL PRIMARY KEY,
    phone_number VARCHAR(20) NOT NULL,
    code_hash CHAR(64) NOT NULL,              -- sha256(pepper || phone || code), hex
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
    attempts SMALLINT NOT NULL DEFAULT 0,
    consumed_at TIMESTAMP WITH TIME ZONE,
    provider VARCHAR(20) NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_otp_challenges_phone_created ON otp_challenges(phone_number, created_at DESC);

-- Quantities and prices must be positive; the API validates too, the database is the backstop.
ALTER TABLE listings ADD CONSTRAINT listings_quantity_positive CHECK (quantity_kg > 0);
ALTER TABLE listings ADD CONSTRAINT listings_price_positive CHECK (desired_price_per_kg > 0);
ALTER TABLE orders ADD CONSTRAINT orders_quantity_positive CHECK (quantity > 0);

CREATE INDEX idx_listings_farmer_id ON listings(farmer_id, created_at DESC);
CREATE INDEX idx_listings_status_created ON listings(status, created_at DESC);
CREATE INDEX idx_orders_farmer_id ON orders(farmer_id, created_at DESC);
