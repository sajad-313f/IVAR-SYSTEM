-- The first owner created during a fresh setup is the single platform operator.
-- Existing installations keep their explicit platform_operators assignments.
CREATE TRIGGER IF NOT EXISTS platform_operator_first_owner
AFTER INSERT ON users
WHEN NEW.id = 1
 AND NEW.role = 'owner'
 AND NEW.tenant_id = (SELECT MIN(id) FROM tenants)
BEGIN
  INSERT OR IGNORE INTO platform_operators(user_id, created_at)
  VALUES(NEW.id, datetime('now'));
END;
