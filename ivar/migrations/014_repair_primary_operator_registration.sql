-- Repair operator registration on databases where migration 012 was already applied
-- before its bootstrap logic was corrected. Only the first owner and first developer
-- in the primary tenant are system operators; customer-tenant owners are never promoted.
INSERT OR IGNORE INTO platform_operators(user_id, created_at)
SELECT u.id, datetime('now')
FROM users u
WHERE u.tenant_id = (SELECT MIN(id) FROM tenants)
  AND u.role = 'owner'
  AND u.id = (
    SELECT MIN(x.id) FROM users x
    WHERE x.tenant_id = u.tenant_id AND x.role = 'owner'
  );

INSERT OR IGNORE INTO platform_operators(user_id, created_at)
SELECT u.id, datetime('now')
FROM users u
WHERE u.tenant_id = (SELECT MIN(id) FROM tenants)
  AND u.role = 'developer_super_admin'
  AND u.id = (
    SELECT MIN(x.id) FROM users x
    WHERE x.tenant_id = u.tenant_id AND x.role = 'developer_super_admin'
  );
