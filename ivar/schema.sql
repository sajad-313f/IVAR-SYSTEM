-- IVAR GAMING schema (SQLite). All business tables carry tenant_id for strict tenant isolation.
-- Money is stored as integer IQD. Timestamps are UTC ISO-8601 strings (…Z).

CREATE TABLE tenants(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  slug TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'active',
  plan TEXT NOT NULL DEFAULT 'owner',
  trial_ends TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE branches(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id),
  name TEXT NOT NULL,
  address TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE users(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER REFERENCES tenants(id),
  role TEXT NOT NULL CHECK(role IN ('owner','developer_super_admin','manager','employee','platform_super_admin')),
  email TEXT,
  email_verified INTEGER NOT NULL DEFAULT 0,
  full_name TEXT NOT NULL,
  name_norm TEXT NOT NULL,
  phone TEXT,
  password_hash TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','suspended','hidden','archived','terminated')),
  must_change_password INTEGER NOT NULL DEFAULT 0,
  perm_mode TEXT NOT NULL DEFAULT 'default',
  failed_logins INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  created_at TEXT NOT NULL,
  last_login TEXT
);
CREATE UNIQUE INDEX users_email_uq ON users(lower(email)) WHERE email IS NOT NULL;
CREATE INDEX users_name_idx ON users(tenant_id, name_norm);

CREATE TABLE user_permissions(
  user_id INTEGER NOT NULL REFERENCES users(id),
  module TEXT NOT NULL,
  actions TEXT NOT NULL,
  PRIMARY KEY(user_id, module)
);

CREATE TABLE sessions(
  id INTEGER PRIMARY KEY,
  token_hash TEXT NOT NULL UNIQUE,
  user_id INTEGER NOT NULL REFERENCES users(id),
  csrf TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_seen TEXT NOT NULL,
  expires_at TEXT NOT NULL,
  ip TEXT,
  user_agent TEXT,
  revoked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX sessions_user_idx ON sessions(user_id);

CREATE TABLE audit_log(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER,
  user_id INTEGER,
  action TEXT NOT NULL,
  entity TEXT,
  entity_id TEXT,
  old_json TEXT,
  new_json TEXT,
  reason TEXT,
  ip TEXT,
  user_agent TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX audit_tenant_idx ON audit_log(tenant_id, created_at);
CREATE TRIGGER audit_no_update BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;
CREATE TRIGGER audit_no_delete BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT,'audit log is append-only'); END;

CREATE TABLE email_tokens(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  kind TEXT NOT NULL CHECK(kind IN ('email_change','password_reset','email_verify')),
  new_email TEXT,
  token_hash TEXT NOT NULL UNIQUE,
  expires_at TEXT NOT NULL,
  used_at TEXT
);

CREATE TABLE email_outbox(
  id INTEGER PRIMARY KEY,
  to_addr TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'queued',
  error TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE settings(
  tenant_id INTEGER NOT NULL REFERENCES tenants(id),
  key TEXT NOT NULL,
  value TEXT,
  PRIMARY KEY(tenant_id, key)
);

-- HR ---------------------------------------------------------------------
CREATE TABLE employees(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL REFERENCES tenants(id),
  user_id INTEGER REFERENCES users(id),
  full_name TEXT NOT NULL,
  phone TEXT,
  address TEXT,
  job_title TEXT,
  department TEXT,
  base_salary INTEGER NOT NULL DEFAULT 0,
  contract_type TEXT,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','suspended','hidden','archived','terminated')),
  notes TEXT,
  photo TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE employment_periods(
  id INTEGER PRIMARY KEY,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  applied_on TEXT, interviewed_on TEXT, accepted_on TEXT,
  hired_on TEXT, started_on TEXT,
  ended_on TEXT, last_day TEXT, end_reason TEXT
);

CREATE TABLE employee_documents(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  kind TEXT NOT NULL,
  filename TEXT NOT NULL,
  stored_name TEXT NOT NULL,
  uploaded_by INTEGER,
  uploaded_at TEXT NOT NULL,
  archived INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE attendance(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  work_date TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'present' CHECK(kind IN ('present','absent','leave')),
  check_in TEXT, check_out TEXT,
  break_start TEXT,
  break_minutes INTEGER NOT NULL DEFAULT 0,
  late_minutes INTEGER NOT NULL DEFAULT 0,
  overtime_minutes INTEGER NOT NULL DEFAULT 0,
  note TEXT
);
CREATE INDEX attendance_emp_idx ON attendance(employee_id, work_date);

CREATE TABLE payroll(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  month TEXT NOT NULL,
  base INTEGER NOT NULL DEFAULT 0,
  bonus INTEGER NOT NULL DEFAULT 0,
  overtime INTEGER NOT NULL DEFAULT 0,
  deductions INTEGER NOT NULL DEFAULT 0,
  advances INTEGER NOT NULL DEFAULT 0,
  net INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','paid')),
  paid_at TEXT, paid_by INTEGER,
  UNIQUE(employee_id, month)
);

CREATE TABLE payroll_adjustments(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  month TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('bonus','deduction','advance')),
  amount INTEGER NOT NULL,
  source TEXT NOT NULL DEFAULT 'manual',
  note TEXT,
  created_by INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE employee_ratings(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  employee_id INTEGER NOT NULL REFERENCES employees(id),
  month TEXT NOT NULL,
  satisfaction INTEGER,
  quality INTEGER,
  rated_by INTEGER,
  UNIQUE(employee_id, month)
);

-- Customers / suppliers --------------------------------------------------
CREATE TABLE customers(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  phone TEXT,
  notes TEXT,
  points INTEGER NOT NULL DEFAULT 0,
  vip_tier TEXT NOT NULL DEFAULT 'عادي',
  visits INTEGER NOT NULL DEFAULT 0,
  last_visit TEXT,
  created_by INTEGER,
  created_at TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE suppliers(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  phone TEXT,
  notes TEXT,
  balance INTEGER NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1
);

-- Inventory --------------------------------------------------------------
CREATE TABLE warehouses(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  branch_id INTEGER REFERENCES branches(id),
  name TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE inventory_items(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'ingredient',
  unit TEXT NOT NULL DEFAULT 'قطعة',
  purchase_unit TEXT,
  unit_factor REAL NOT NULL DEFAULT 1,
  min_stock REAL NOT NULL DEFAULT 0,
  avg_cost REAL NOT NULL DEFAULT 0,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE stock(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
  item_id INTEGER NOT NULL REFERENCES inventory_items(id),
  qty REAL NOT NULL DEFAULT 0,
  expiry TEXT,
  UNIQUE(warehouse_id, item_id)
);

CREATE TABLE stock_moves(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  warehouse_id INTEGER NOT NULL,
  item_id INTEGER NOT NULL,
  qty_delta REAL NOT NULL,
  reason TEXT NOT NULL,
  ref_type TEXT, ref_id INTEGER,
  unit_cost REAL,
  note TEXT,
  user_id INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX stock_moves_idx ON stock_moves(tenant_id, item_id, created_at);

CREATE TABLE purchases(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
  warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
  invoice_no TEXT,
  purchase_date TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'ordered' CHECK(status IN ('ordered','partial','received','cancelled')),
  discount INTEGER NOT NULL DEFAULT 0,
  delivery_cost INTEGER NOT NULL DEFAULT 0,
  payment_method TEXT,
  paid INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL DEFAULT 0,
  note TEXT,
  user_id INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE purchase_items(
  id INTEGER PRIMARY KEY,
  purchase_id INTEGER NOT NULL REFERENCES purchases(id),
  item_id INTEGER NOT NULL REFERENCES inventory_items(id),
  qty REAL NOT NULL,
  received_qty REAL NOT NULL DEFAULT 0,
  unit_price REAL NOT NULL
);

CREATE TABLE supplier_payments(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
  purchase_id INTEGER,
  amount INTEGER NOT NULL,
  method TEXT,
  note TEXT,
  user_id INTEGER,
  created_at TEXT NOT NULL
);

-- Catalogue --------------------------------------------------------------
CREATE TABLE categories(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  department TEXT NOT NULL DEFAULT 'mini_bar',
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE products(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  category_id INTEGER REFERENCES categories(id),
  name TEXT NOT NULL,
  price INTEGER NOT NULL DEFAULT 0,
  cost INTEGER NOT NULL DEFAULT 0,
  department TEXT NOT NULL DEFAULT 'mini_bar',
  item_id INTEGER REFERENCES inventory_items(id),
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE recipes(
  id INTEGER PRIMARY KEY,
  product_id INTEGER NOT NULL REFERENCES products(id),
  item_id INTEGER NOT NULL REFERENCES inventory_items(id),
  qty REAL NOT NULL,
  UNIQUE(product_id, item_id)
);

-- Lounge -----------------------------------------------------------------
CREATE TABLE devices(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  branch_id INTEGER REFERENCES branches(id),
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'pc' CHECK(kind IN ('pc','ps5')),
  hourly_rate INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','reserved','broken','maintenance')),
  notes TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE games(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  platform TEXT NOT NULL DEFAULT 'pc',
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE reservations(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  device_id INTEGER NOT NULL REFERENCES devices(id),
  customer_id INTEGER REFERENCES customers(id),
  note TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  user_id INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE game_sessions(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  device_id INTEGER NOT NULL REFERENCES devices(id),
  customer_id INTEGER REFERENCES customers(id),
  game_id INTEGER REFERENCES games(id),
  user_id INTEGER,
  order_id INTEGER,
  started_at TEXT NOT NULL,
  ended_at TEXT,
  paused_at TEXT,
  paused_sec INTEGER NOT NULL DEFAULT 0,
  planned_minutes INTEGER,
  rate INTEGER NOT NULL,
  extensions INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','paused','ended')),
  price INTEGER NOT NULL DEFAULT 0,
  controller TEXT,
  accessories TEXT,
  note TEXT,
  transfer_from INTEGER
);
CREATE INDEX sessions_dev_idx ON game_sessions(device_id, status);

-- Sales ------------------------------------------------------------------
CREATE TABLE cash_registers(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  opened_at TEXT NOT NULL,
  opening_amount INTEGER NOT NULL DEFAULT 0,
  closed_at TEXT,
  counted_amount INTEGER,
  expected_amount INTEGER,
  diff INTEGER,
  status TEXT NOT NULL DEFAULT 'open'
);

CREATE TABLE orders(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  number TEXT NOT NULL,
  customer_id INTEGER REFERENCES customers(id),
  user_id INTEGER,
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('pending_review','open','cancel_requested','completed','cancelled','refunded')),
  source TEXT NOT NULL DEFAULT 'cashier',
  subtotal INTEGER NOT NULL DEFAULT 0,
  discount INTEGER NOT NULL DEFAULT 0,
  discount_reason TEXT,
  total INTEGER NOT NULL DEFAULT 0,
  paid INTEGER NOT NULL DEFAULT 0,
  note TEXT,
  cancel_reason TEXT,
  approved_by INTEGER,
  created_at TEXT NOT NULL,
  completed_at TEXT,
  UNIQUE(tenant_id, number)
);
CREATE INDEX orders_idx ON orders(tenant_id, status, created_at);

CREATE TABLE order_items(
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  product_id INTEGER REFERENCES products(id),
  kind TEXT NOT NULL DEFAULT 'product',
  name TEXT NOT NULL,
  qty REAL NOT NULL,
  price INTEGER NOT NULL,
  cost INTEGER NOT NULL DEFAULT 0,
  department TEXT NOT NULL DEFAULT 'mini_bar',
  note TEXT,
  sent_batch INTEGER
);

CREATE TABLE payments(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  method TEXT NOT NULL CHECK(method IN ('cash','card','zaincash','transfer','other')),
  amount INTEGER NOT NULL,
  register_id INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE returns(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  amount INTEGER NOT NULL,
  method TEXT NOT NULL DEFAULT 'cash',
  reason TEXT NOT NULL,
  approved_by INTEGER,
  register_id INTEGER,
  created_at TEXT NOT NULL
);

CREATE TABLE printers(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  manufacturer TEXT, model TEXT, serial TEXT,
  connection TEXT NOT NULL DEFAULT 'lan',
  ip TEXT, port INTEGER,
  paper TEXT NOT NULL DEFAULT '80',
  departments TEXT,
  status TEXT NOT NULL DEFAULT 'unknown',
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE print_jobs(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  department TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'ticket',
  printer_id INTEGER,
  status TEXT NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','printed','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  reprints INTEGER NOT NULL DEFAULT 0,
  batch INTEGER NOT NULL DEFAULT 0,
  payload TEXT,
  created_at TEXT NOT NULL,
  printed_at TEXT,
  UNIQUE(order_id, department, kind, batch)
);

-- Finance / assets -------------------------------------------------------
CREATE TABLE expenses(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  category TEXT NOT NULL,
  amount INTEGER NOT NULL,
  note TEXT,
  spent_on TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'operating' CHECK(kind IN ('operating','asset')),
  created_by INTEGER
);

CREATE TABLE assets(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  kind TEXT,
  purchase_cost INTEGER NOT NULL DEFAULT 0,
  warranty_until TEXT,
  device_id INTEGER REFERENCES devices(id),
  status TEXT NOT NULL DEFAULT 'working' CHECK(status IN ('working','broken','maintenance'))
);

CREATE TABLE maintenance(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  asset_id INTEGER NOT NULL REFERENCES assets(id),
  problem TEXT NOT NULL,
  cost INTEGER NOT NULL DEFAULT 0,
  done_on TEXT,
  next_on TEXT
);

CREATE TABLE offers(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  name TEXT NOT NULL,
  description TEXT,
  price INTEGER NOT NULL DEFAULT 0,
  est_cost INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','published')),
  approved_by INTEGER
);
