-- PostgreSQL schema for EnergyTrack Manufacturing Energy Analytics
CREATE TABLE IF NOT EXISTS manufacturing_records (
    sort_order SERIAL,
    record_id VARCHAR(32) PRIMARY KEY,
    record_date VARCHAR(16) NOT NULL,
    machine_id VARCHAR(32) NOT NULL,
    product VARCHAR(64) NOT NULL,
    shift VARCHAR(32) NOT NULL,
    energy_interval_start VARCHAR(32) NOT NULL,
    energy_interval_end VARCHAR(32) NOT NULL,
    production_interval_start VARCHAR(32) NOT NULL,
    production_interval_end VARCHAR(32) NOT NULL,
    energy_consumed VARCHAR(32) DEFAULT '',
    units_produced VARCHAR(32) DEFAULT '',
    maintenance_status VARCHAR(64) DEFAULT 'Normal',
    maintenance_date VARCHAR(32) DEFAULT '',
    maintenance_description TEXT DEFAULT '',
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_manufacturing_records_date
    ON manufacturing_records (record_date);
