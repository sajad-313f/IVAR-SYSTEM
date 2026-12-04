-- Table-centred ordering: an order can belong to a table (device) even before/without a timed game session.
ALTER TABLE orders ADD COLUMN device_id INTEGER REFERENCES devices(id);
CREATE INDEX orders_device_idx ON orders(device_id, status);
-- Existing session orders keep working: backfill from their session so history shows the table.
UPDATE orders SET device_id=(SELECT s.device_id FROM game_sessions s WHERE s.order_id=orders.id ORDER BY s.id DESC LIMIT 1)
 WHERE device_id IS NULL AND EXISTS (SELECT 1 FROM game_sessions s WHERE s.order_id=orders.id);

-- Price plans per device type: fixed blocks ("30 min = X", "1 hour = Y") and open time billed by the clock.
CREATE TABLE price_plans(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('pc','ps5','console','billiard','vip','other')),
  name TEXT NOT NULL,
  minutes INTEGER CHECK(minutes IS NULL OR minutes>0),   -- NULL = open time
  price INTEGER NOT NULL CHECK(price>=0),                -- fixed block: price of the block; open time: price per hour
  sort INTEGER NOT NULL DEFAULT 0,
  UNIQUE(tenant_id, kind, name)
);
CREATE INDEX price_plans_idx ON price_plans(tenant_id, kind);
-- The terms a session was sold under are copied onto it, so later price edits never change an old session.
ALTER TABLE game_sessions ADD COLUMN plan_id INTEGER;
ALTER TABLE game_sessions ADD COLUMN plan_name TEXT;
ALTER TABLE game_sessions ADD COLUMN plan_minutes INTEGER;
ALTER TABLE game_sessions ADD COLUMN plan_price INTEGER;
