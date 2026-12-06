-- Employee accounts can be a cashier (job='cashier'): same as an employee, plus taking payment.
-- A user removed from the Users page is kept as a tombstone (deleted_at) so old invoices and shift reports still show who served them.
ALTER TABLE users ADD COLUMN job TEXT;
ALTER TABLE users ADD COLUMN deleted_at TEXT;
-- Managers could take payment before payment became its own permission (module checkout): keep it for them.
INSERT OR IGNORE INTO user_permissions(user_id,module,actions) SELECT id,'checkout','view,create' FROM users WHERE role='manager';
