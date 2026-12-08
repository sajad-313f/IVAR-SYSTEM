-- Persist the registered public key and reject API requests without proof of device-key possession.
ALTER TABLE tenant_licenses ADD COLUMN active_public_key TEXT;
ALTER TABLE tenant_licenses ADD COLUMN active_algorithm TEXT NOT NULL DEFAULT 'Ed25519';
CREATE TABLE IF NOT EXISTS tenant_license_request_nonces (
  nonce TEXT PRIMARY KEY,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tenant_license_request_nonces_created ON tenant_license_request_nonces(created_at);

-- Existing customer tenants start unissued; the platform operator's own tenant stays exempt.
INSERT OR IGNORE INTO tenant_licenses(tenant_id,status,generation,created_at,updated_at)
SELECT t.id,'unissued',0,strftime('%Y-%m-%dT%H:%M:%SZ','now'),strftime('%Y-%m-%dT%H:%M:%SZ','now')
FROM tenants t
WHERE NOT EXISTS (
  SELECT 1 FROM platform_operators po JOIN users u ON u.id=po.user_id WHERE u.tenant_id=t.id
);
