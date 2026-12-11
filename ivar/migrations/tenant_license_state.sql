-- Independent activation state for every customer tenant. Existing global owner state is retained untouched.
CREATE TABLE IF NOT EXISTS tenant_license_state (
    tenant_id INTEGER PRIMARY KEY REFERENCES tenants(id) ON DELETE CASCADE,
    token TEXT,
    lid TEXT,
    gen INTEGER,
    device TEXT,
    venue TEXT,
    owner TEXT,
    srv TEXT,
    issued_at TEXT,
    activated_at TEXT,
    min_gen INTEGER NOT NULL DEFAULT 0,
    released_at TEXT,
    revoked_at TEXT,
    revoked_reason TEXT,
    last_check_at TEXT,
    last_check_status TEXT
);
