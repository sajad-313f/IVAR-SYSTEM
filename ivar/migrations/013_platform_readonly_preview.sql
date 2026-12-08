-- Short-lived, read-only access tokens for the platform owner's customer-version preview.
CREATE TABLE IF NOT EXISTS platform_preview_tokens (
  token_hash TEXT PRIMARY KEY,
  operator_user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_platform_preview_expiry
  ON platform_preview_tokens(expires_at);
