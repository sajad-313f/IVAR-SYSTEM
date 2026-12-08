-- Per-customer device licensing. Independent of the legacy installation-wide license_state.
CREATE TABLE IF NOT EXISTS tenant_licenses (
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL UNIQUE REFERENCES tenants(id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'unissued' CHECK(status IN ('unissued','pending','active','suspended')),
  generation INTEGER NOT NULL DEFAULT 0,
  active_device_id TEXT,
  active_device_label TEXT,
  activated_at TEXT,
  last_seen_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tenant_license_codes (
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  generation INTEGER NOT NULL,
  code_hash TEXT NOT NULL UNIQUE,
  code_hint TEXT NOT NULL,
  issued_by INTEGER REFERENCES users(id),
  issued_at TEXT NOT NULL,
  expires_at TEXT,
  consumed_at TEXT,
  revoked_at TEXT,
  UNIQUE(tenant_id, generation)
);
CREATE INDEX IF NOT EXISTS idx_tenant_license_codes_tenant ON tenant_license_codes(tenant_id, generation DESC);
