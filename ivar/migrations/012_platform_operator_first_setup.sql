-- The first owner created for the primary tenant is the single platform operator.
-- Existing installations keep the explicit assignment made by migration 011.
CREATE TRIGGER IF NOT EXISTS platform_operator_first_owner
AFTER INSERT ON users
WHEN NEW.role = 'owner'
 AND NEW.tenant_id = (SELECT MIN(id) FROM tenants)
 AND NOT EXISTS (SELECT 1 FROM platform_operators)
BEGIN
  INSERT OR IGNORE INTO platform_operators(user_id, created_at)
  VALUES(NEW.id, datetime('now'));
END;
