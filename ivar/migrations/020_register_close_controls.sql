-- Register close safety, cancellation credentials/permissions, offer tracking and immutable shift report snapshots.
CREATE TABLE register_security(tenant_id INTEGER PRIMARY KEY REFERENCES tenants(id),pin_hash TEXT NOT NULL,updated_by INTEGER,updated_at TEXT NOT NULL);
CREATE TABLE order_cancel_permissions(tenant_id INTEGER NOT NULL REFERENCES tenants(id),user_id INTEGER NOT NULL REFERENCES users(id),granted_by INTEGER,created_at TEXT NOT NULL,PRIMARY KEY(tenant_id,user_id));
ALTER TABLE orders ADD COLUMN offer_id INTEGER REFERENCES offers(id);
CREATE TABLE offer_usages(id INTEGER PRIMARY KEY,tenant_id INTEGER NOT NULL,offer_id INTEGER NOT NULL REFERENCES offers(id),order_id INTEGER NOT NULL UNIQUE REFERENCES orders(id),user_id INTEGER,discount_amount INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL);
CREATE INDEX offer_usages_tenant_idx ON offer_usages(tenant_id,offer_id,created_at);
CREATE TABLE shift_reports(id INTEGER PRIMARY KEY,tenant_id INTEGER NOT NULL REFERENCES tenants(id),register_id INTEGER NOT NULL UNIQUE REFERENCES cash_registers(id),report_json TEXT NOT NULL,created_at TEXT NOT NULL);
