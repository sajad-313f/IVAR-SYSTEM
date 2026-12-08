-- Support Secure Enclave P-256 device keys from the native iPad companion.
ALTER TABLE tenant_license_challenges ADD COLUMN algorithm TEXT NOT NULL DEFAULT 'Ed25519';
