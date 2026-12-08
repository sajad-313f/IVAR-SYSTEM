-- Persist the registered public key and reject API requests without proof of device-key possession.
ALTER TABLE tenant_licenses ADD COLUMN active_public_key TEXT;
ALTER TABLE tenant_licenses ADD COLUMN active_algorithm TEXT NOT NULL DEFAULT 'Ed25519';
CREATE TABLE IF NOT EXISTS tenant_license_request_nonces (
  nonce TEXT PRIMARY KEY,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tenant_license_request_nonces_created ON tenant_license_request_nonces(created_at);
