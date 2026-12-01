-- Venue features: wider device kinds, plans, CRM fields, kitchen status, loyalty redemption,
-- timed bookings, tournaments, cash boxes.

-- devices: allow more kinds (SQLite cannot alter a CHECK, so rebuild the table; foreign keys are off in migrate()).
CREATE TABLE devices_new(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  branch_id INTEGER REFERENCES branches(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'pc' CHECK(kind IN ('pc','ps5','console','billiard','vip','other')),
  hourly_rate INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','reserved','broken','maintenance')),
  notes TEXT,
  active INTEGER NOT NULL DEFAULT 1
);
INSERT INTO devices_new(id,tenant_id,branch_id,name,kind,hourly_rate,status,notes,active)
  SELECT id,tenant_id,branch_id,name,kind,hourly_rate,status,notes,active FROM devices;
DROP TABLE devices;
ALTER TABLE devices_new RENAME TO devices;

ALTER TABLE tenants ADD COLUMN max_devices INTEGER NOT NULL DEFAULT 0;

ALTER TABLE customers ADD COLUMN birthday TEXT;
ALTER TABLE customers ADD COLUMN marketing_opt_out INTEGER NOT NULL DEFAULT 0;
ALTER TABLE customers ADD COLUMN last_contacted TEXT;

ALTER TABLE order_items ADD COLUMN prep_status TEXT NOT NULL DEFAULT 'new';
ALTER TABLE order_items ADD COLUMN prep_at TEXT;
ALTER TABLE order_items ADD COLUMN sent_at TEXT;

ALTER TABLE orders ADD COLUMN points_used INTEGER NOT NULL DEFAULT 0;
ALTER TABLE orders ADD COLUMN points_discount INTEGER NOT NULL DEFAULT 0;

ALTER TABLE reservations ADD COLUMN starts_at TEXT;
ALTER TABLE reservations ADD COLUMN ends_at TEXT;
ALTER TABLE reservations ADD COLUMN guest_name TEXT;
ALTER TABLE reservations ADD COLUMN guest_phone TEXT;
ALTER TABLE reservations ADD COLUMN source TEXT NOT NULL DEFAULT 'staff';
CREATE INDEX reservations_time_idx ON reservations(tenant_id, device_id, starts_at);

CREATE TABLE loyalty_ledger(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  delta INTEGER NOT NULL,
  reason TEXT NOT NULL,
  order_id INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX loyalty_cust_idx ON loyalty_ledger(customer_id, id);

CREATE TABLE cashboxes(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'cash' CHECK(kind IN ('cash','bank','wallet')),
  opening INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL
);
CREATE TABLE cashbox_moves(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  cashbox_id INTEGER NOT NULL REFERENCES cashboxes(id),
  kind TEXT NOT NULL CHECK(kind IN ('deposit','withdraw','transfer_in','transfer_out')),
  amount INTEGER NOT NULL CHECK(amount > 0),
  note TEXT,
  ref TEXT,
  created_by INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX cashbox_moves_idx ON cashbox_moves(cashbox_id, id);

CREATE TABLE tournaments(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  game TEXT,
  rules TEXT,
  starts_at TEXT,
  entry_fee INTEGER NOT NULL DEFAULT 0,
  prize TEXT,
  max_players INTEGER NOT NULL DEFAULT 16,
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','running','finished','cancelled')),
  is_public INTEGER NOT NULL DEFAULT 1,
  champion_id INTEGER,
  created_by INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE tournament_players(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  tournament_id INTEGER NOT NULL REFERENCES tournaments(id),
  customer_id INTEGER REFERENCES customers(id),
  name TEXT NOT NULL,
  phone TEXT,
  seed INTEGER,
  paid INTEGER NOT NULL DEFAULT 0,
  source TEXT NOT NULL DEFAULT 'staff',
  created_at TEXT NOT NULL
);
CREATE TABLE tournament_matches(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  tournament_id INTEGER NOT NULL REFERENCES tournaments(id),
  round INTEGER NOT NULL,
  pos INTEGER NOT NULL,
  p1 INTEGER,
  p2 INTEGER,
  score1 INTEGER,
  score2 INTEGER,
  winner INTEGER,
  status TEXT NOT NULL DEFAULT 'waiting' CHECK(status IN ('waiting','ready','done','bye')),
  UNIQUE(tournament_id, round, pos)
);
