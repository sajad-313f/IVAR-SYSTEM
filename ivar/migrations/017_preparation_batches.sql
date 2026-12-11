-- In-house batch preparation: raw materials are consumed when prepared, finished units on sale.
CREATE TABLE preparation_recipes(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  product_id INTEGER NOT NULL REFERENCES products(id),
  output_item_id INTEGER NOT NULL REFERENCES inventory_items(id),
  yield_qty REAL NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(tenant_id, product_id)
);
CREATE TABLE preparation_recipe_items(
  id INTEGER PRIMARY KEY,
  recipe_id INTEGER NOT NULL REFERENCES preparation_recipes(id),
  item_id INTEGER NOT NULL REFERENCES inventory_items(id),
  qty REAL NOT NULL,
  UNIQUE(recipe_id, item_id)
);
CREATE TABLE preparation_batches(
  id INTEGER PRIMARY KEY,
  tenant_id INTEGER NOT NULL,
  product_id INTEGER NOT NULL REFERENCES products(id),
  recipe_id INTEGER NOT NULL REFERENCES preparation_recipes(id),
  output_item_id INTEGER NOT NULL REFERENCES inventory_items(id),
  warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
  batch_count INTEGER NOT NULL,
  produced_qty REAL NOT NULL,
  total_cost REAL NOT NULL DEFAULT 0,
  unit_cost REAL NOT NULL DEFAULT 0,
  user_id INTEGER,
  created_at TEXT NOT NULL
);
CREATE INDEX preparation_batches_idx ON preparation_batches(tenant_id, product_id, created_at);
