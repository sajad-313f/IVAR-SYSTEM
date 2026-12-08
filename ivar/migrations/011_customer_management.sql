-- Platform customer management. Only the original system owner is bootstrapped as an operator.
CREATE TABLE IF NOT EXISTS platform_operators (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  created_at TEXT NOT NULL
);
INSERT OR IGNORE INTO platform_operators(user_id, created_at)
SELECT u.id, datetime('now')
FROM users u
WHERE u.id = 1 AND u.role IN ('owner','developer_super_admin')
  AND u.tenant_id = (SELECT MIN(id) FROM tenants);

CREATE TABLE IF NOT EXISTS tenant_features (
  tenant_id INTEGER NOT NULL REFERENCES tenants(id) ON DELETE CASCADE,
  feature_key TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
  updated_at TEXT NOT NULL,
  PRIMARY KEY(tenant_id, feature_key)
);
