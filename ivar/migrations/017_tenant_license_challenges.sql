-- One-time cryptographic challenges for tenant device activation.
CREATE TABLE IF NOT EXISTS tenant_license_challenges (
  challenge_id TEXT PRIMARY KEY,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  generation INTEGER NOT NULL,
  code_hash TEXT NOT NULL,
  public_key TEXT NOT NULL,
  nonce TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tenant_license_challenges_expiry ON tenant_license_challenges(expires_at);
