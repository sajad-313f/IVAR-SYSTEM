-- Existing installations with a nonstandard user ID still bootstrap their first system owner.
INSERT OR IGNORE INTO platform_operators(user_id, created_at)
SELECT u.id, datetime('now')
FROM users u
WHERE u.role IN ('owner', 'developer_super_admin')
  AND u.tenant_id = (SELECT MIN(id) FROM tenants)
  AND NOT EXISTS (SELECT 1 FROM platform_operators)
ORDER BY u.id
LIMIT 1;

-- On a fresh install the owner is created after migrations have run.
CREATE TRIGGER IF NOT EXISTS platform_operator_first_owner
AFTER INSERT ON users
WHEN NEW.role IN ('owner', 'developer_super_admin')
 AND NEW.tenant_id = (SELECT MIN(id) FROM tenants)
 AND NOT EXISTS (SELECT 1 FROM platform_operators)
BEGIN
  INSERT OR IGNORE INTO platform_operators(user_id, created_at)
  VALUES(NEW.id, datetime('now'));
END;
