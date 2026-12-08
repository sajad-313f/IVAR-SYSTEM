-- Backfill tenant-scoped business names for customer tenants created before this fix.
-- Existing settings are preserved, including the primary IVAR GAMING tenant.
INSERT INTO settings(tenant_id, key, value)
SELECT t.id, 'business_name', t.name
FROM tenants t
WHERE NOT EXISTS (
    SELECT 1 FROM settings s
    WHERE s.tenant_id = t.id AND s.key = 'business_name'
);
