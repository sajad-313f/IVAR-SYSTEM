-- Customer management, tenant feature releases, and isolated read-only previews.
CREATE TABLE IF NOT EXISTS platform_operators(
  user_id INTEGER PRIMARY KEY REFERENCES users(id),
  created_at TEXT NOT NULL
);
-- Safely bootstrap the sole existing owner only when this database has exactly one owner account.
INSERT OR IGNORE INTO platform_operators(user_id,created_at)
SELECT id, datetime('now') FROM users
WHERE role='owner'
  AND id=(SELECT MIN(id) FROM users WHERE role='owner')
  AND (SELECT COUNT(*) FROM users WHERE role='owner')=1;

CREATE TABLE IF NOT EXISTS tenant_features(
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  feature_key TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
  version INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL,
  updated_by INTEGER REFERENCES users(id),
  PRIMARY KEY(tenant_id,feature_key)
);
CREATE TABLE IF NOT EXISTS tenant_feature_releases(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  feature_key TEXT NOT NULL,
  enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
  version INTEGER NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL,
  created_by INTEGER REFERENCES users(id)
);
CREATE INDEX IF NOT EXISTS tenant_feature_releases_idx ON tenant_feature_releases(tenant_id,created_at DESC);

CREATE TABLE IF NOT EXISTS platform_preview_sessions(
  id INTEGER PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  operator_id INTEGER NOT NULL REFERENCES users(id),
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS platform_preview_lookup_idx ON platform_preview_sessions(token_hash,operator_id,expires_at,revoked);
