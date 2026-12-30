-- 0001: the schema as it stood in Dec 2026 (formerly backend/schema.sql).
-- Applied once by src/migrate.ts; never edit after it has shipped. Add a new file instead.

-- Extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- Enum Types
CREATE TYPE user_role AS ENUM ('FARMER', 'BUYER', 'ADMIN');
CREATE TYPE subscription_tier AS ENUM ('FREE', 'PREMIUM');
CREATE TYPE listing_status AS ENUM ('ACTIVE', 'PENDING_SALE', 'SOLD', 'CANCELLED');
CREATE TYPE transaction_status AS ENUM ('PENDING', 'ESCROW', 'COMPLETED', 'DISPUTED', 'REFUNDED');
CREATE TYPE order_status AS ENUM ('DRAFT', 'PENDING_APPROVAL', 'APPROVED', 'SHIPPED', 'DELIVERED', 'CANCELLED');

-- 1. Users Table
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    phone_number VARCHAR(20) UNIQUE NOT NULL,
    role user_role NOT NULL DEFAULT 'FARMER',
    full_name VARCHAR(100),
    preferred_language VARCHAR(10) DEFAULT 'en', -- e.g., 'hi', 'ta', 'te'
    village VARCHAR(100),
    district VARCHAR(100),
    state VARCHAR(50),
    is_verified BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 2. Farms Table
CREATE TABLE farms (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    farmer_id UUID REFERENCES users(id) ON DELETE CASCADE,
    name VARCHAR(100) NOT NULL,
    land_size_acres DECIMAL(10, 2) NOT NULL,
    soil_type VARCHAR(50),
    primary_water_source VARCHAR(50),
    latitude DECIMAL(10, 8),
    longitude DECIMAL(11, 8),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 3. Crops Table
CREATE TABLE crops (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    farm_id UUID REFERENCES farms(id) ON DELETE CASCADE,
    crop_type VARCHAR(100) NOT NULL, -- e.g., 'Wheat', 'Tomato'
    season VARCHAR(20), -- e.g., 'Kharif', 'Rabi'
    sowing_date DATE,
    expected_harvest_date DATE,
    area_acres DECIMAL(10, 2),
    expected_yield_kg DECIMAL(10, 2),
    status VARCHAR(50) DEFAULT 'GROWING', -- GROWING, HARVESTED, FAILED
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 4. Sensors Table (IoT Module)
CREATE TABLE sensors (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    farm_id UUID REFERENCES farms(id) ON DELETE CASCADE,
    device_id VARCHAR(100) UNIQUE NOT NULL,
    sensor_type VARCHAR(50) NOT NULL, -- MOISTURE, TEMPERATURE, EC
    status VARCHAR(50) DEFAULT 'ACTIVE',
    last_reading_at TIMESTAMP WITH TIME ZONE,
    latitude DECIMAL(10, 8),
    longitude DECIMAL(11, 8),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 5. Sensor Readings Table (Optimized for TimescaleDB ultimately)
CREATE TABLE sensor_readings (
    id BIGSERIAL PRIMARY KEY,
    sensor_id UUID REFERENCES sensors(id) ON DELETE CASCADE,
    reading_value DECIMAL(10, 2) NOT NULL,
    unit VARCHAR(20),
    recorded_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 6. Marketplace Listings Table
CREATE TABLE listings (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    farmer_id UUID REFERENCES users(id) ON DELETE CASCADE,
    crop_type VARCHAR(100) NOT NULL,
    quantity_kg DECIMAL(10, 2) NOT NULL,
    quality_grade VARCHAR(20), -- e.g., 'A', 'B', 'PREMIUM'
    desired_price_per_kg DECIMAL(10, 2) NOT NULL,
    pickup_location VARCHAR(255),
    available_from_date DATE NOT NULL,
    status listing_status DEFAULT 'ACTIVE',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 7. Input Orders Table (Fertilisers, seeds etc.)
CREATE TABLE orders (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    farmer_id UUID REFERENCES users(id) ON DELETE CASCADE,
    item_type VARCHAR(100) NOT NULL, -- 'FERTILISER', 'PESTICIDE', 'SEED'
    item_name VARCHAR(100) NOT NULL,
    quantity DECIMAL(10, 2) NOT NULL,
    unit VARCHAR(20) NOT NULL, -- e.g., 'kg', 'litres'
    total_cost DECIMAL(10, 2),
    supplier_id UUID, -- References a supplier in the users table theoretically
    status order_status DEFAULT 'DRAFT',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- 8. Transactions / Contracts Table
CREATE TABLE transactions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    listing_id UUID REFERENCES listings(id),
    buyer_id UUID REFERENCES users(id) ON DELETE RESTRICT,
    agreed_price_per_kg DECIMAL(10, 2) NOT NULL,
    total_amount DECIMAL(12, 2) NOT NULL,
    contract_pdf_url VARCHAR(255),
    status transaction_status DEFAULT 'PENDING',
    payment_reference VARCHAR(100),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indexes for performance
CREATE INDEX idx_farms_farmer_id ON farms(farmer_id);
CREATE INDEX idx_crops_farm_id ON crops(farm_id);
CREATE INDEX idx_sensor_readings_sensor_id_time ON sensor_readings(sensor_id, recorded_at DESC);
CREATE INDEX idx_listings_crop_status ON listings(crop_type, status);
CREATE INDEX idx_transactions_buyer_id ON transactions(buyer_id);
