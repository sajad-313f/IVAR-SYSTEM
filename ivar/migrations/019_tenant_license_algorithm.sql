-- Add algorithm marker for Ed25519 desktop keys and P-256 Secure Enclave keys.
ALTER TABLE tenant_license_challenges ADD COLUMN algorithm TEXT NOT NULL DEFAULT 'Ed25519';
