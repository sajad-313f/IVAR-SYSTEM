-- Existing installations register the original owner and developer accounts
-- in the primary tenant as platform operators.
INSERT OR IGNORE INTO platform_operators(user_id, created_at)
SELECT u.id, datetime('now')
FROM users u
WHERE u.role IN ('owner', 'developer_super_admin')
  AND u.tenant_id = (SELECT MIN(id) FROM tenants)
ORDER BY CASE u.role WHEN 'owner' THEN 0 ELSE 1 END, u.id;

-- On a fresh install the owner is created after migrations have run.
CREATE TRIGGER IF NOT EXISTS platform_operator_first_owner
AFTER INSERT ON users
WHEN NEW.role = 'owner'
 AND NEW.tenant_id = (SELECT MIN(id) FROM tenants)
 AND NOT EXISTS (SELECT 1 FROM platform_operators)
BEGIN
  INSERT OR IGNORE INTO platform_operators(user_id, created_at)
  VALUES(NEW.id, datetime('now'));
END;

-- The first developer account created by first-run setup is also the system operator.
CREATE TRIGGER IF NOT EXISTS platform_operator_first_developer
AFTER INSERT ON users
WHEN NEW.role = 'developer_super_admin'
 AND NEW.tenant_id = (SELECT MIN(id) FROM tenants)
 AND NOT EXISTS (
   SELECT 1 FROM platform_operators p
   JOIN users u ON u.id=p.user_id
   WHERE u.role='developer_super_admin' AND u.tenant_id=NEW.tenant_id
 )
BEGIN
  INSERT OR IGNORE INTO platform_operators(user_id, created_at)
  VALUES(NEW.id, datetime('now'));
END;
