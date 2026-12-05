-- Money taken out of the till to buy things during the shift (sugar, tea, Pepsi, water ...).
-- A row is never deleted: a wrong one is voided with a reason, so the books always show what happened.
CREATE TABLE till_purchases(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  register_id INTEGER NOT NULL REFERENCES cash_registers(id),
  description TEXT NOT NULL,
  qty_text TEXT,
  kind TEXT NOT NULL DEFAULT 'supplies' CHECK(kind IN ('supplies','goods','other')),
  amount INTEGER NOT NULL CHECK(amount>0),
  created_by INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  late INTEGER NOT NULL DEFAULT 0,            -- entered after the register was already closed
  voided INTEGER NOT NULL DEFAULT 0,
  voided_by INTEGER,
  voided_at TEXT,
  void_reason TEXT
);
CREATE INDEX till_purchases_reg ON till_purchases(register_id, voided);
CREATE INDEX till_purchases_tenant ON till_purchases(tenant_id, created_at);
ALTER TABLE cash_registers ADD COLUMN note TEXT;
-- Printers: one can be the default one for receipts and shift reports.
ALTER TABLE printers ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0;
UPDATE printers SET is_default=1 WHERE id IN (SELECT MIN(id) FROM printers WHERE active=1 GROUP BY tenant_id);
